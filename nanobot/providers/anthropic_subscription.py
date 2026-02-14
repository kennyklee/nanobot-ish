"""Anthropic subscription auth provider using Claude Code setup-token."""

from __future__ import annotations

import re
from typing import Any

from nanobot.providers.base import LLMProvider, LLMResponse, ToolCallRequest


OAUTH_TOKEN_PREFIX = "sk-ant-oat"
CLAUDE_CODE_VERSION = "1.0.0"
REQUIRED_SYSTEM_PREFIX = "You are Claude Code, Anthropic's official CLI for Claude."
REQUIRED_BETA_HEADER = (
    "claude-code-20250219,oauth-2025-04-20,"
    "fine-grained-tool-streaming-2025-05-14,interleaved-thinking-2025-05-14"
)
_DATA_URL_RE = re.compile(r"^data:(?P<mime>[^;]+);base64,(?P<data>.+)$", re.DOTALL)


def is_subscription_token(key: str | None) -> bool:
    return bool(key) and OAUTH_TOKEN_PREFIX in key


class AnthropicSubscriptionProvider(LLMProvider):
    """LLM provider for Claude subscription tokens (Claude Code OAuth)."""

    def __init__(self, token: str, default_model: str = "claude-opus-4-0-20250514"):
        super().__init__(api_key=None, api_base=None)
        try:
            import anthropic
        except ImportError:
            raise ImportError(
                "The 'anthropic' package is required for subscription auth. "
                "Install it with: pip install anthropic>=0.52.0"
            )
        self.token = token
        self.default_model = default_model
        self.client = anthropic.AsyncAnthropic(
            api_key=None,
            auth_token=token,
            default_headers={
                "anthropic-beta": REQUIRED_BETA_HEADER,
                "user-agent": f"claude-cli/{CLAUDE_CODE_VERSION} (external, cli)",
                "x-app": "cli",
                "anthropic-dangerous-direct-browser-access": "true",
            },
        )

    def get_default_model(self) -> str:
        return self.default_model

    def _normalize_model(self, model: str) -> str:
        if model.startswith("anthropic/"):
            return model.split("/", 1)[1]
        return model

    def _convert_tools(self, tools: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
        if not tools:
            return None
        out: list[dict[str, Any]] = []
        for tool in tools:
            if tool.get("type") != "function":
                continue
            fn = tool.get("function", {})
            out.append(
                {
                    "name": fn.get("name"),
                    "description": fn.get("description", ""),
                    "input_schema": fn.get("parameters", {}) or {},
                }
            )
        return out or None

    def _convert_content(self, content: Any) -> Any:
        if isinstance(content, list):
            blocks: list[dict[str, Any]] = []
            for block in content:
                if isinstance(block, dict):
                    btype = block.get("type")
                    if btype == "text":
                        text = block.get("text", "")
                        if text:
                            blocks.append({"type": "text", "text": str(text)})
                    elif btype == "image_url":
                        url = (block.get("image_url") or {}).get("url", "")
                        img = self._image_block_from_url(url)
                        if img:
                            blocks.append(img)
                        elif url:
                            blocks.append({"type": "text", "text": url})
                    else:
                        blocks.append({"type": "text", "text": str(block)})
                else:
                    blocks.append({"type": "text", "text": str(block)})
            return blocks
        return str(content)

    def _image_block_from_url(self, url: str) -> dict[str, Any] | None:
        match = _DATA_URL_RE.match(url or "")
        if not match:
            return None
        return {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": match.group("mime"),
                "data": match.group("data"),
            },
        }

    def _convert_messages(self, messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
        system_parts: list[str] = [REQUIRED_SYSTEM_PREFIX]
        out: list[dict[str, Any]] = []

        for msg in messages:
            role = msg.get("role")
            content = msg.get("content", "")

            if role == "system":
                system_parts.append(str(content))
                continue

            if role == "tool":
                tool_call_id = msg.get("tool_call_id") or msg.get("id")
                tool_name = msg.get("name", "tool")
                if tool_call_id:
                    out.append(
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "tool_result",
                                    "tool_use_id": tool_call_id,
                                    "content": str(content),
                                }
                            ],
                        }
                    )
                else:
                    out.append(
                        {
                            "role": "user",
                            "content": f"[Tool {tool_name} result] {content}",
                        }
                    )
                continue

            role = role if role in ("user", "assistant") else "user"
            out.append({"role": role, "content": self._convert_content(content)})

        system = "\n\n".join(part for part in system_parts if part)
        return system, out

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.7,
    ) -> LLMResponse:
        system, converted = self._convert_messages(messages)
        model_name = self._normalize_model(model or self.default_model)
        tool_defs = self._convert_tools(tools)

        kwargs: dict[str, Any] = {
            "model": model_name,
            "messages": converted,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "system": system,
        }
        if tool_defs:
            kwargs["tools"] = tool_defs
            kwargs["tool_choice"] = "auto"

        try:
            response = await self.client.messages.create(**kwargs)
        except Exception as exc:
            return LLMResponse(
                content=f"Error calling Anthropic: {str(exc)}",
                finish_reason="error",
            )

        texts: list[str] = []
        reasoning: list[str] = []
        tool_calls: list[ToolCallRequest] = []

        for block in response.content:
            block_type = getattr(block, "type", None)
            if block_type is None and isinstance(block, dict):
                block_type = block.get("type")

            if block_type == "text":
                if isinstance(block, dict):
                    texts.append(block.get("text", ""))
                else:
                    texts.append(getattr(block, "text", ""))
            elif block_type == "tool_use":
                if isinstance(block, dict):
                    tool_calls.append(
                        ToolCallRequest(
                            id=block.get("id", ""),
                            name=block.get("name", ""),
                            arguments=block.get("input", {}) or {},
                        )
                    )
                else:
                    tool_calls.append(
                        ToolCallRequest(
                            id=getattr(block, "id", ""),
                            name=getattr(block, "name", ""),
                            arguments=getattr(block, "input", {}) or {},
                        )
                    )
            elif block_type in ("thinking", "redacted_thinking"):
                if isinstance(block, dict):
                    thinking = block.get("thinking", "")
                else:
                    thinking = getattr(block, "thinking", "")
                if thinking:
                    reasoning.append(thinking)

        usage: dict[str, int] = {}
        if response.usage:
            usage = {
                "prompt_tokens": int(getattr(response.usage, "input_tokens", 0)),
                "completion_tokens": int(getattr(response.usage, "output_tokens", 0)),
                "total_tokens": int(
                    getattr(response.usage, "input_tokens", 0)
                    + getattr(response.usage, "output_tokens", 0)
                ),
            }

        finish_reason = response.stop_reason or "stop"

        return LLMResponse(
            content="".join(texts) if texts else None,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            usage=usage,
            reasoning_content="\n".join(reasoning) if reasoning else None,
        )
