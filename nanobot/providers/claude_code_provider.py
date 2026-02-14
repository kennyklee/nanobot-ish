"""Claude Code provider using claude-agent-sdk."""

from __future__ import annotations

from typing import Any

from nanobot.providers.base import LLMProvider, LLMResponse, ToolCallRequest


class ClaudeCodeProvider(LLMProvider):
    """LLM provider that talks to Claude Code via the official Agent SDK."""

    def __init__(
        self,
        default_model: str = "claude-opus-4-0-20250514",
        max_turns: int = 10,
        cwd: str | None = None,
        cli_path: str | None = None,
    ):
        super().__init__(api_key=None, api_base=None)
        self.default_model = default_model
        self.max_turns = max_turns
        self.cwd = cwd
        self.cli_path = cli_path

    def get_default_model(self) -> str:
        return self.default_model

    def _split_messages(self, messages: list[dict[str, Any]]) -> tuple[str, str | None]:
        system_parts: list[str] = []
        lines: list[str] = []
        for msg in messages:
            role = msg.get("role")
            content = msg.get("content", "")
            if isinstance(content, list):
                # Fallback for OpenAI-style content blocks
                content = " ".join(
                    block.get("text", "") if isinstance(block, dict) else str(block)
                    for block in content
                )
            text = str(content)
            if role == "system":
                system_parts.append(text)
            elif role == "user":
                lines.append(f"User: {text}")
            elif role == "assistant":
                lines.append(f"Assistant: {text}")
            else:
                lines.append(f"{role}: {text}")
        return "\n".join(lines).strip(), "\n".join(system_parts).strip() or None

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        model: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.7,
    ) -> LLMResponse:
        del tools, max_tokens, temperature  # Not used by Claude Code SDK

        try:
            from claude_agent_sdk import query, ClaudeAgentOptions
            from claude_agent_sdk.types import (
                AssistantMessage,
                ResultMessage,
                TextBlock,
                ThinkingBlock,
                ToolUseBlock,
            )
        except Exception:
            return LLMResponse(
                content=(
                    "Error: claude-agent-sdk is not installed. "
                    "Install it with `pip install claude-agent-sdk`."
                ),
                finish_reason="error",
            )

        prompt, system_prompt = self._split_messages(messages)

        options = ClaudeAgentOptions(
            system_prompt=system_prompt,
            max_turns=self.max_turns,
            model=(model if model and model != "claude-code" else self.default_model),
            cwd=self.cwd,
            cli_path=self.cli_path,
        )

        texts: list[str] = []
        reasoning: list[str] = []
        tool_calls: list[ToolCallRequest] = []
        usage: dict[str, int] = {}

        try:
            async for message in query(prompt=prompt, options=options):
                if isinstance(message, AssistantMessage):
                    if message.error:
                        return LLMResponse(
                            content=f"Claude Code error: {message.error}",
                            finish_reason="error",
                        )
                    for block in message.content:
                        if isinstance(block, TextBlock):
                            texts.append(block.text)
                        elif isinstance(block, ThinkingBlock):
                            reasoning.append(block.thinking)
                        elif isinstance(block, ToolUseBlock):
                            tool_calls.append(
                                ToolCallRequest(
                                    id=block.id,
                                    name=block.name,
                                    arguments=block.input,
                                )
                            )
                elif isinstance(message, ResultMessage) and message.usage:
                    usage = self._normalize_usage(message.usage)
        except Exception as e:
            return LLMResponse(
                content=f"Error calling Claude Code: {str(e)}",
                finish_reason="error",
            )

        return LLMResponse(
            content="".join(texts) if texts else None,
            tool_calls=tool_calls,
            usage=usage,
            reasoning_content="\n".join(reasoning) if reasoning else None,
        )

    def _normalize_usage(self, raw: dict[str, Any]) -> dict[str, int]:
        usage: dict[str, int] = {}
        if "input_tokens" in raw:
            usage["prompt_tokens"] = int(raw["input_tokens"])
        if "output_tokens" in raw:
            usage["completion_tokens"] = int(raw["output_tokens"])
        if "total_tokens" in raw:
            usage["total_tokens"] = int(raw["total_tokens"])
        if not usage and raw:
            # Best-effort fallback for other keys
            for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                if key in raw:
                    usage[key] = int(raw[key])
        return usage
