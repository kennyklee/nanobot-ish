# Task: Add Claude Code Subscription Auth to nanobot

## Background
nanobot (HKUDS/nanobot) currently only supports API key auth. We need to add support for Claude's **subscription auth** via setup-token, which lets users use their Claude Pro/Max subscription instead of paying per-token API billing.

## How it ACTUALLY works (reverse-engineered from OpenClaw source)

The setup-token (`sk-ant-oat01-...`) is an OAuth token from the Claude Code CLI. When detected, the Anthropic API call changes in 3 ways:

### 1. Auth header changes
- **API key**: `x-api-key: sk-ant-api03-...`
- **Setup-token**: `Authorization: Bearer sk-ant-oat01-...`

In the Anthropic Python SDK, this means:
```python
# API key auth (current)
client = anthropic.Anthropic(api_key="sk-ant-api03-...")

# Setup-token auth (NEW)
client = anthropic.Anthropic(
    api_key=None,
    auth_token="sk-ant-oat01-...",  # Bearer token
)
```

### 2. Required headers
```python
headers = {
    "anthropic-beta": "claude-code-20250219,oauth-2025-04-20,fine-grained-tool-streaming-2025-05-14,interleaved-thinking-2025-05-14",
    "user-agent": "claude-cli/1.0.0 (external, cli)",
    "x-app": "cli",
    "anthropic-dangerous-direct-browser-access": "true",
}
```

### 3. Required system prompt prefix
When using OAuth token, the system prompt MUST start with:
```
"You are Claude Code, Anthropic's official CLI for Claude."
```
This is required by Anthropic's backend to validate the subscription token.

### 4. Token detection
Simple prefix check:
```python
def is_oauth_token(key: str) -> bool:
    return "sk-ant-oat" in key
```

## What to build

### 1. Auto-detect token type in LiteLLMProvider
In `nanobot/providers/litellm_provider.py`, when the model is `anthropic/claude-*`:
- Check if the api_key starts with `sk-ant-oat`
- If so, switch to Bearer auth mode with required headers
- LiteLLM supports `extra_headers` parameter — use that

**Key question:** LiteLLM uses `anthropic.Anthropic(api_key=...)` under the hood. We need to figure out how to pass `auth_token` instead of `api_key`. Options:
- Use `extra_headers={"Authorization": "Bearer <token>"}` and set api_key to a dummy value
- OR use LiteLLM's `custom_llm_provider` mechanism
- OR bypass LiteLLM and call the Anthropic SDK directly for OAuth tokens

**Recommended:** Create a new `AnthropicSubscriptionProvider` that uses the `anthropic` Python SDK directly (not LiteLLM), with the correct auth. Keep it separate from the LiteLLM path.

### 2. New file: `nanobot/providers/anthropic_subscription.py`
```python
"""Anthropic subscription auth provider using Claude Code setup-token."""
import anthropic
from nanobot.providers.base import LLMProvider, LLMResponse, ToolCallRequest

OAUTH_TOKEN_PREFIX = "sk-ant-oat"
CLAUDE_CODE_VERSION = "1.0.0"
REQUIRED_SYSTEM_PREFIX = "You are Claude Code, Anthropic's official CLI for Claude."

def is_subscription_token(key: str) -> bool:
    return OAUTH_TOKEN_PREFIX in key

class AnthropicSubscriptionProvider(LLMProvider):
    def __init__(self, token: str, default_model: str = "claude-opus-4-0-20250514"):
        super().__init__()
        self.token = token
        self.default_model = default_model
        self.client = anthropic.Anthropic(
            api_key=None,
            auth_token=token,
            default_headers={
                "anthropic-beta": "claude-code-20250219,oauth-2025-04-20,fine-grained-tool-streaming-2025-05-14,interleaved-thinking-2025-05-14",
                "user-agent": f"claude-cli/{CLAUDE_CODE_VERSION} (external, cli)",
                "x-app": "cli",
                "anthropic-dangerous-direct-browser-access": "true",
            }
        )
    
    async def chat(self, messages, tools=None, model=None, max_tokens=4096, temperature=0.7):
        # Prepend required system prompt
        system = REQUIRED_SYSTEM_PREFIX
        # ... convert messages, call self.client.messages.create(...)
        # ... parse response into LLMResponse
```

### 3. Provider routing
In the config/provider resolution logic:
- If `providers.anthropic.api_key` starts with `sk-ant-oat` → use AnthropicSubscriptionProvider
- Otherwise → use existing LiteLLMProvider path
- **Auto-detection, no config change needed** — just paste the token as the api_key

### 4. Add to onboard flow
In `nanobot/cli/commands.py`, during `nanobot onboard`:
- Add auth choice: "Claude Code subscription (Pro/Max plan)"
- If selected, prompt: "Run `claude setup-token` and paste the token:"
- Validate it starts with `sk-ant-oat01-`
- Save as `providers.anthropic.api_key` in config
- Auto-detection handles the rest

### 5. Status display
In `nanobot status`, show:
- "Anthropic: subscription (setup-token)" when OAuth token detected
- "Anthropic: API key" otherwise

## Files to modify/create
- **CREATE** `nanobot/providers/anthropic_subscription.py` — new provider using anthropic SDK directly
- **MODIFY** `nanobot/providers/__init__.py` — export new provider
- **MODIFY** provider routing logic (wherever LiteLLMProvider is instantiated) — auto-detect token type
- **MODIFY** `nanobot/cli/commands.py` — add setup-token onboard option + status display
- **MODIFY** `pyproject.toml` or `setup.py` — ensure `anthropic` is a dependency

## Constraints
- Pure Python
- Keep it minimal — nanobot style
- Auto-detect token type from prefix (no explicit auth_mode config needed)
- Don't break existing API key auth
- The `anthropic` Python SDK must support `auth_token` parameter — verify this first!

## Testing
- Verify existing API key auth still works
- Verify OAuth token is auto-detected
- Verify correct headers are sent (especially anthropic-beta, user-agent, x-app)
- Verify system prompt includes required prefix
- Verify helpful error if token is expired/invalid

## Reference
- OpenClaw source: `/app/node_modules/@mariozechner/pi-ai/dist/providers/anthropic.js`
- Key function: `createClient()` — lines showing isOAuthToken path
- Key function: `isOAuthToken()` — `apiKey.includes("sk-ant-oat")`
- Key function: `buildParams()` — system prompt injection for OAuth
- nanobot source: `/home/jimmy/apps/nanobot-fork/`
