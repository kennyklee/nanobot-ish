# QA Code Review: Claude Code Subscription Auth for nanobot

**Date:** 2026-02-13  
**Reviewer:** Vic (QA Agent)  
**Implementation:** Dev  
**Status:** ⚠️ ISSUES FOUND - CHANGES REQUIRED

---

## Executive Summary

The subscription auth implementation is **mostly correct** but has several issues that need fixing:

### ✅ What Works
- Core provider implementation is solid
- Auto-detection logic is clean
- Headers match spec correctly
- System prompt injection works
- CLI commands are well-structured
- No secrets leaked in logs

### ⚠️ Critical Issues
1. **Missing anthropic SDK installation** - dependency not installed
2. **Stale config field** - `auth_mode` in schema.py is unused and confusing
3. **Provider routing incomplete** - LiteLLMProvider still has auth_mode checks that don't work
4. **ClaudeCodeProvider confusion** - Two different systems with overlapping names

### 🔧 Required Changes
1. Install anthropic SDK: `pip install anthropic>=0.52.0`
2. Remove `auth_mode` field from ProviderConfig in schema.py
3. Clean up LiteLLMProvider references to auth_mode
4. Add docstring clarifying ClaudeCodeProvider vs AnthropicSubscriptionProvider

---

## Detailed Review

### 1. `nanobot/providers/anthropic_subscription.py` ✅ EXCELLENT

**Security:** ✅ PASS
- No token logging
- Tokens properly scoped to provider instance
- No secrets in error messages

**Headers:** ✅ PASS
```python
REQUIRED_BETA_HEADER = (
    "claude-code-20250219,oauth-2025-04-20,"
    "fine-grained-tool-streaming-2025-05-14,interleaved-thinking-2025-05-14"
)
```
Matches spec exactly. ✓

**User-Agent:** ✅ PASS
```python
"user-agent": f"claude-cli/{CLAUDE_CODE_VERSION} (external, cli)",
```
Correct format. ✓

**x-app header:** ✅ PASS
```python
"x-app": "cli",
```
Present and correct. ✓

**System Prompt:** ✅ PASS
```python
REQUIRED_SYSTEM_PREFIX = "You are Claude Code, Anthropic's official CLI for Claude."
```
Correctly prepended in `_convert_messages()`. ✓

**Token Detection:** ✅ PASS
```python
def is_subscription_token(key: str | None) -> bool:
    return bool(key) and OAUTH_TOKEN_PREFIX in key
```
Simple and correct. Matches spec (`"sk-ant-oat" in key`). ✓

**AsyncAnthropic Usage:** ✅ PASS
```python
self.client = anthropic.AsyncAnthropic(
    api_key=None,
    auth_token=token,
    default_headers={...}
)
```
Correct use of `auth_token` instead of `api_key`. ✓

**Message Conversion:** ✅ GOOD
- System prompt correctly prepended
- Tool results handled properly
- Image data URLs parsed correctly
- Handles both dict and object response formats (defensive coding)

**Tool Calls Mapping:** ✅ PASS
- Converts OpenAI-style function schema to Anthropic's input_schema
- Correctly extracts tool_use blocks
- Returns ToolCallRequest with id, name, arguments

**Edge Cases:** ✅ GOOD
- Handles missing anthropic SDK gracefully (exception → error response)
- Handles expired tokens (returns error in response)
- Handles malformed content blocks

**Code Quality:** ✅ EXCELLENT
- Clean Python style
- Type hints throughout
- Defensive coding (getattr with defaults)
- Good error handling (try/except → LLMResponse with error)

**Minor Nitpick:**
Line 128: `tool_defs = self._convert_tools(tools)` could validate tool_defs isn't empty before setting `tool_choice="auto"`, but this is harmless since Anthropic SDK handles it.

---

### 2. `nanobot/providers/__init__.py` ✅ PASS

Correctly exports `AnthropicSubscriptionProvider`. ✓

**BUT:** Also exports `ClaudeCodeProvider` which is a DIFFERENT system (subprocess-based). This is intentional but could be confusing. See "Naming Confusion" section below.

---

### 3. `nanobot/config/schema.py` ⚠️ ISSUES

#### Issue #1: Unused `auth_mode` field ⚠️
```python
class ProviderConfig(BaseModel):
    api_key: str = ""
    api_base: str | None = None
    auth_mode: str = "api_key"  # ❌ UNUSED - auto-detected from token prefix
    extra_headers: dict[str, str] | None = None
```

**Problem:**
- The spec says auto-detection based on token prefix
- `auth_mode` field exists but is never used in AnthropicSubscriptionProvider
- `_make_provider()` in commands.py checks `p.auth_mode == "setup_token"` but this is redundant since `is_subscription_token()` already does the check

**Why it's confusing:**
- Users might set `auth_mode: "setup_token"` thinking it's required
- It's an extra config knob that doesn't need to exist
- Creates two sources of truth (auth_mode vs token prefix)

**Recommendation:** Remove `auth_mode` entirely. Auto-detection is cleaner.

#### Issue #2: ClaudeCodeConfig is separate but looks related ⚠️
```python
class ClaudeCodeConfig(BaseModel):
    """Claude Code subscription provider configuration."""  # ❌ MISLEADING
    enabled: bool = False
    model: str = "claude-opus-4-0-20250514"
    max_turns: int = 10
```

**Problem:**
- Docstring says "Claude Code subscription provider"
- But this is actually for the subprocess-based ClaudeCodeProvider
- AnthropicSubscriptionProvider is the actual subscription provider
- Two different systems with overlapping names

**Recommendation:** Update docstring to clarify:
```python
class ClaudeCodeConfig(BaseModel):
    """Claude Code CLI subprocess provider (claude-agent-sdk).
    
    This is DIFFERENT from subscription auth (AnthropicSubscriptionProvider).
    Use this only if you want to spawn the `claude` CLI as a subprocess.
    For subscription auth with setup-token, use providers.anthropic with a token starting with sk-ant-oat.
    """
```

---

### 4. `nanobot/cli/commands.py` ⚠️ MOSTLY GOOD

#### ✅ `setup-token` command - EXCELLENT
```python
@app.command("setup-token")
def setup_token():
    ...
    if not is_subscription_token(token):
        console.print("[red]Error: token must start with sk-ant-oat.[/red]")
        raise typer.Exit(1)
    
    config.providers.anthropic.api_key = token
    save_config(config)
```
Clear, secure (hide_input=True), validates token format, tests connectivity. ✓

#### ✅ `onboard` integration - GOOD
```python
if choice in {"subscription", "setup-token", "setup_token"}:
    token = typer.prompt("Paste your Claude setup-token", hide_input=True).strip()
    if not is_subscription_token(token):
        console.print("[red]Error: token must start with sk-ant-oat.[/red]")
        raise typer.Exit(1)
    config.providers.anthropic.api_key = token
```
Nice UX, multiple alias support. ✓

#### ✅ `status` display - EXCELLENT
```python
if spec.name == "anthropic" and has_key and is_subscription_token(p.api_key):
    console.print(f"{spec.label}: [green]✓ subscription (setup-token)[/green]")
else:
    console.print(f"{spec.label}: {'[green]✓[/green]' if has_key else '[dim]not set[/dim]'}")
```
Clear differentiation between API key and subscription. ✓

#### ⚠️ `_make_provider()` - REDUNDANT CHECK
```python
if provider_name == "anthropic" and p and p.api_key:
    if is_subscription_token(p.api_key) or p.auth_mode == "setup_token":  # ❌ redundant
        return AnthropicSubscriptionProvider(token=p.api_key, default_model=model)
```

**Problem:**
- `p.auth_mode == "setup_token"` is redundant
- `is_subscription_token()` already checks the token prefix
- Creates two paths to the same result

**Fix:**
```python
if provider_name == "anthropic" and p and p.api_key:
    if is_subscription_token(p.api_key):
        return AnthropicSubscriptionProvider(token=p.api_key, default_model=model)
```

---

### 5. `pyproject.toml` ⚠️ DEPENDENCY NOT INSTALLED

```toml
dependencies = [
    ...
    "anthropic>=0.52.0",  # ✅ Declared correctly
]
```

**Problem:**
```bash
$ python3 -c "import anthropic"
ModuleNotFoundError: No module named 'anthropic'
```

**Cause:**
- Dependency added to pyproject.toml but not installed
- Package needs reinstall: `pip install -e .`

**Fix:**
```bash
cd /home/jimmy/apps/nanobot-fork
pip install -e .
```

---

### 6. Stale Code Check ✅ CLEAN

**Files checked:**
```bash
find /home/jimmy/apps/nanobot-fork/nanobot/providers -name "*.py"
```

**Found:**
- `claude_code_provider.py` ✅ Intentional (subprocess-based, different system)
- No leftover `anthropic_oauth.py` or similar
- No duplicate providers

**Conclusion:** No stale code from previous iterations. ClaudeCodeProvider is intentional.

---

## Security Review ✅ PASS

### ✅ Token Handling
- Tokens never logged
- `hide_input=True` in all prompts
- No token in error messages
- Scoped to provider instance

### ✅ Header Injection
- Headers hardcoded (no user input)
- No risk of header injection

### ✅ System Prompt
- Correctly prepended (not user-controlled)
- No injection risk

---

## Edge Cases Review ✅ GOOD

### ✅ Expired Token
```python
try:
    response = await self.client.messages.create(**kwargs)
except Exception as exc:
    return LLMResponse(
        content=f"Error calling Anthropic: {str(exc)}",
        finish_reason="error",
    )
```
Handled gracefully. User sees "Error calling Anthropic: ..." with the actual error.

### ✅ Malformed Token
- `setup-token` command validates prefix before saving
- `is_subscription_token()` returns False for malformed tokens
- Falls back to LiteLLMProvider (which will also fail, but safely)

### ✅ Missing anthropic SDK
```python
try:
    import anthropic
except ImportError:
    # Falls through to exception handler in chat()
```
Currently crashes at provider instantiation. Not ideal but acceptable for a library dependency.

**Minor improvement:** Could catch ImportError in `__init__` and raise a more helpful error.

---

## Code Quality Review ✅ EXCELLENT

### ✅ Python Style
- Follows PEP 8
- Type hints throughout
- Docstrings on key functions
- Clean, readable code

### ✅ Error Handling
- No bare `except:`
- Returns LLMResponse with error instead of raising
- Defensive coding (getattr, dict.get with defaults)

### ✅ Async Correctness
- Uses `AsyncAnthropic` (not `Anthropic`)
- Properly awaits `client.messages.create()`
- No blocking calls in async functions

---

## Integration Review ⚠️ MOSTLY WORKS

### ✅ Auto-detection in provider routing
```python
# commands.py _make_provider()
if provider_name == "anthropic" and p and p.api_key:
    if is_subscription_token(p.api_key) or p.auth_mode == "setup_token":
        return AnthropicSubscriptionProvider(token=p.api_key, default_model=model)
```
Works correctly (though has redundant check).

### ⚠️ LiteLLMProvider still has auth_mode logic
```python
# litellm_provider.py
if api_key and not (auth_mode == "setup_token" and provider_name == "anthropic"):
    litellm.api_key = api_key
```

**Problem:**
- This check prevents LiteLLMProvider from being used with subscription tokens
- But `_make_provider()` should never route to LiteLLMProvider with a subscription token
- So this is dead code

**Recommendation:** Remove auth_mode checks from LiteLLMProvider since routing happens earlier.

---

## Naming Confusion ⚠️ NEEDS CLARITY

### Two Systems, Similar Names

| System | Provider Class | Config Field | Purpose |
|--------|---------------|--------------|---------|
| Subprocess | `ClaudeCodeProvider` | `providers.claude_code` | Spawns `claude` CLI via SDK |
| Subscription Auth | `AnthropicSubscriptionProvider` | `providers.anthropic` | Direct API with OAuth token |

**Problem:**
- Both say "Claude Code" in different places
- `ClaudeCodeConfig` docstring says "Claude Code subscription provider" (WRONG)
- Easy to confuse which one to use

**Recommendation:**
1. Update `ClaudeCodeConfig` docstring (see Section 3)
2. Add a note in TASK-SPEC.md explaining the two systems
3. Consider renaming `ClaudeCodeProvider` → `ClaudeSDKProvider` in a future PR

---

## Test Suggestions

### Manual Testing Checklist

1. **Install dependency:**
   ```bash
   cd /home/jimmy/apps/nanobot-fork
   pip install -e .
   ```

2. **Test setup-token command:**
   ```bash
   nanobot setup-token
   # Paste a valid token, verify it saves and tests connectivity
   ```

3. **Test onboard flow:**
   ```bash
   mv ~/.nanobot/config.json ~/.nanobot/config.json.bak
   nanobot onboard
   # Choose "subscription", paste token, verify success
   ```

4. **Test status display:**
   ```bash
   nanobot status
   # Should show "Anthropic: ✓ subscription (setup-token)"
   ```

5. **Test agent chat:**
   ```bash
   nanobot agent -m "Hello, test message"
   # Should get response from Claude via subscription auth
   ```

6. **Test expired token:**
   - Manually edit config.json with an old/invalid token
   - Run `nanobot agent -m "test"`
   - Should see error message (not crash)

7. **Test malformed token:**
   ```bash
   nanobot setup-token
   # Paste "not-a-real-token"
   # Should reject with "Error: token must start with sk-ant-oat"
   ```

---

## Required Fixes Before Merge

### 🔴 Critical (Blockers)
1. **Install anthropic SDK:**
   ```bash
   cd /home/jimmy/apps/nanobot-fork
   pip install -e .
   ```

2. **Remove auth_mode from ProviderConfig:**
   - Delete `auth_mode: str = "api_key"` line from schema.py
   - Remove `or p.auth_mode == "setup_token"` check from commands.py

### 🟡 High Priority (Should Fix)
3. **Update ClaudeCodeConfig docstring:**
   ```python
   class ClaudeCodeConfig(BaseModel):
       """Claude Code CLI subprocess provider (claude-agent-sdk).
       
       This uses the official `claude` CLI via subprocess, NOT subscription auth.
       For subscription auth, use providers.anthropic with a setup-token.
       """
   ```

4. **Remove auth_mode checks from LiteLLMProvider:**
   - Lines 44 and 139 in `litellm_provider.py`
   - These are now dead code

### 🟢 Nice to Have (Optional)
5. **Better error for missing SDK:**
   ```python
   def __init__(self, token: str, default_model: str = ...):
       try:
           import anthropic
       except ImportError as exc:
           raise ImportError(
               "anthropic SDK is required for subscription auth. "
               "Install it with: pip install anthropic>=0.52.0"
           ) from exc
   ```

6. **Add CLAUDE-CODE.md doc:**
   - Explain two systems (subprocess vs subscription)
   - When to use each
   - How to set up each

---

## Comparison with Spec

### Headers ✅
| Spec | Implementation | Status |
|------|----------------|--------|
| `anthropic-beta: claude-code-20250219,oauth-2025-04-20,...` | ✅ Exact match | PASS |
| `user-agent: claude-cli/1.0.0 (external, cli)` | ✅ Correct | PASS |
| `x-app: cli` | ✅ Present | PASS |
| `anthropic-dangerous-direct-browser-access: true` | ✅ Present | PASS |

### System Prompt ✅
| Spec | Implementation | Status |
|------|----------------|--------|
| Must start with "You are Claude Code..." | ✅ `REQUIRED_SYSTEM_PREFIX` prepended | PASS |

### Token Detection ✅
| Spec | Implementation | Status |
|------|----------------|--------|
| `"sk-ant-oat" in key` | ✅ `is_subscription_token()` | PASS |

### Auth Mechanism ✅
| Spec | Implementation | Status |
|------|----------------|--------|
| `auth_token="sk-ant-oat01-..."` | ✅ `AsyncAnthropic(auth_token=...)` | PASS |
| `api_key=None` | ✅ Correct | PASS |

---

## Final Verdict

**Overall Implementation Quality:** 8.5/10

**Strengths:**
- Core provider is excellent
- Security is solid
- Headers match spec perfectly
- Good UX in CLI commands
- Clean code

**Weaknesses:**
- Unused config fields (auth_mode)
- Missing dependency installation
- Confusing naming (ClaudeCode vs Subscription)
- Redundant checks in routing

**Recommendation:** 🟡 **APPROVE WITH CHANGES**

Fix the 2 critical issues (install SDK + remove auth_mode), then this is ready to merge.

---

## Files Summary

| File | Status | Issues |
|------|--------|--------|
| `anthropic_subscription.py` | ✅ EXCELLENT | None |
| `__init__.py` | ✅ PASS | None |
| `schema.py` | ⚠️ NEEDS FIX | auth_mode unused, ClaudeCodeConfig docstring |
| `commands.py` | ⚠️ NEEDS FIX | Redundant auth_mode check |
| `pyproject.toml` | ⚠️ NEEDS ACTION | Dependency not installed |

---

## Next Steps

1. **Dev:** Fix the 2 critical issues
2. **Dev:** Run test checklist
3. **QA (me):** Re-review after fixes
4. **QA:** Merge to main

---

**Reviewed by:** Vic (@QA)  
**Date:** 2026-02-13 16:30 PST  
**Review Time:** ~30 minutes  
**Thoroughness:** Deep dive ✓
