"""
DeepSeek LLM Provider — wraps the OpenAI SDK for DeepSeek V4 API.

Handles:
  • Client initialization (API key, base URL)
  • Model selection / runtime switching
  • Thinking mode (disabled for Flash, enabled for Pro)
  • API call with retry-ready error handling
"""

import logging
from typing import Optional
from openai import OpenAI

from config import Config

logger = logging.getLogger("llms.deepseek")


class DeepSeekProvider:
    """
    LLM provider for the DeepSeek V4 API.

    Provides chat completion against DeepSeek's OpenAI-compatible endpoint.
    Separates LLM-specific configuration from agent logic.

    Usage:
        provider = DeepSeekProvider()
        response = provider.create_completion(
            messages=[...],
            tools=[...],
            temperature=0.3,
            max_tokens=4096,
        )
    """

    def __init__(self, model: str = None):
        """
        Initialize the DeepSeek client.

        Args:
            model: Override the default model from Config (e.g. 'deepseek-v4-pro').
                   If None, uses Config.get_model() for runtime switching support.
        """
        self._client = OpenAI(
            api_key=Config.DEEPSEEK_API_KEY,
            base_url=Config.DEEPSEEK_BASE_URL,
        )
        self.model = model or Config.get_model()

    # ══════════════════════════════════════════════════════════════════════
    # Model switching
    # ══════════════════════════════════════════════════════════════════════

    def switch_model(self, model_id: str) -> None:
        """Switch to a different model at runtime."""
        self.model = model_id

    # ══════════════════════════════════════════════════════════════════════
    # Chat completion
    # ══════════════════════════════════════════════════════════════════════

    def create_completion(
        self,
        messages: list[dict],
        tools: Optional[list[dict]] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ):
        """
        Call the DeepSeek chat completions API.

        Args:
            messages: Conversation messages in OpenAI format.
            tools: Optional function-calling tool definitions.
            temperature: Sampling temperature (0.0–2.0).
            max_tokens: Maximum tokens in the response.

        Returns:
            OpenAI ChatCompletion response object.

        Raises:
            Exception on API failure (propagated to engine for handling).
        """
        api_kwargs = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        if tools:
            api_kwargs["tools"] = tools

        # ── Thinking mode configuration ──────────────────────────────────
        # Flash: disable thinking to prevent token waste
        # Pro: optionally enable with reasoning_effort from Config
        if "flash" in self.model:
            api_kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
        elif "v4-pro" in self.model and Config.DEEPSEEK_THINKING:
            api_kwargs["extra_body"] = {
                "thinking": {"type": "enabled"},
                "reasoning_effort": Config.DEEPSEEK_THINKING,
            }

        logger.debug(f"API call: model={self.model}, msgs={len(messages)}, "
                     f"tools={len(tools or [])}")
        return self._client.chat.completions.create(**api_kwargs)

    @property
    def context_window(self) -> int:
        """Maximum context window for the current model."""
        return 1_000_000  # DeepSeek V4: 1M tokens
