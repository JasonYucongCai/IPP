# LLMs/deepseek/ — DeepSeek V4 LLM Provider

## Purpose

Pluggable chat-completions provider that wraps the OpenAI SDK for both DeepSeek and OpenAI-compatible endpoints. `LLM_PROVIDER` in `LLMs/.env` selects the endpoint at runtime; the web UI's API tab edits these settings. DeepSeek thinking parameters are only sent to DeepSeek.

## Architecture

```
api.py        ← PUBLIC interface (import from here)
__init__.py   ← Package init (re-exports from api)
provider.py   ← DeepSeekProvider: client init, create_completion(), thinking mode
.env          ← API keys and model configuration (loaded by config.py)
```

## Key Classes

| Class | Role |
|-------|------|
| `DeepSeekProvider` | OpenAI SDK wrapper — handles client creation, model selection, thinking mode, API calls |

## Public API

```python
from LLMs.deepseek.api import DeepSeekProvider

provider = DeepSeekProvider(model="deepseek-v4-flash")

# Core method
response = provider.create_completion(
    messages=[{"role": "user", "content": "Hello"}],
    tools=[...],           # Optional function-calling tools
    temperature=0.3,
    max_tokens=4096,
)

# Runtime model switching
provider.switch_model("deepseek-v4-pro")

# Context window info
print(provider.context_window)  # 1_000_000 (1M tokens for V4)
```

## Thinking Mode Configuration

- **Flash**: Thinking is automatically **disabled** to prevent token waste
- **Pro**: Optionally enabled via `DEEPSEEK_THINKING=medium` or `high` in `.env`
- Controlled automatically — no manual `extra_body` needed in calling code

## Dependencies

- `config.py` — API key, base URL, model selection, thinking mode settings
- `openai` package — The standard OpenAI Python SDK
- `LLMs/.env` — Credentials file (loaded by config.py)

## Adding a New Provider

To add Claude or Gemini support:
1. Create `LLMs/claude/provider.py` with the same interface
2. Change one import in `agents/codex/engine.py`:
   ```python
   # from LLMs.deepseek.api import DeepSeekProvider
   from LLMs.claude.api import ClaudeProvider
   ```
