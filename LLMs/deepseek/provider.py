# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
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

    def __init__(self, model: str = None, provider_id: str = "deepseek"):
        """
        Initialize the DeepSeek client.

        Args:
            model: Override the default model from Config (e.g. 'deepseek-v4-pro').
                   If None, uses Config.get_model() for runtime switching support.
        """
        settings = Config.get_provider_settings(provider_id)
        self.provider_id = provider_id
        self._client = OpenAI(api_key=settings["api_key"], base_url=settings["base_url"])
        self.model = model or (Config.get_model() if provider_id == Config.LLM_PROVIDER
                               else settings["model"])

    # ══════════════════════════════════════════════════════════════════════
    # Model switching
    # ══════════════════════════════════════════════════════════════════════

    def switch_model(self, model_id: str) -> None:
        """Switch to a different model at runtime."""
        self.model = model_id

    def create_completion(
        self,
        messages: list[dict],
        tools: Optional[list[dict]] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ):
        """
        Call the DeepSeek chat completions API (convenience, non-streaming).

        Internally uses streaming but returns accumulated result.
        For progressive display, use create_completion_stream() instead.

        Returns:
            A StreamResult object with .choices[0].message, .usage attributes.
        """
        gen = self.create_completion_stream(
            messages=messages, tools=tools,
            temperature=temperature, max_tokens=max_tokens,
        )
        # Drain the generator; capture StopIteration.value directly
        try:
            while True:
                next(gen)
        except StopIteration as e:
            return e.value

    def create_completion_stream(
        self,
        messages: list[dict],
        tools: Optional[list[dict]] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
    ):
        """
        Stream the DeepSeek chat completions API, yielding progressive deltas.

        Yields:
            ("text", str)        — content delta as it arrives
            ("thinking", str)    — reasoning_content delta (chain-of-thought) as it arrives
            ("tool_delta", ...)  — internal use (tool call accumulation)
            ("usage", int)       — total_tokens usage (on final chunk)

        After the final chunk, returns the accumulated result as the
        generator's return value (PEP 380 StopIteration.value).

        Usage:
            gen = provider.create_completion_stream(...)
            for kind, data in gen:
                if kind == "text":
                    print(data, end="", flush=True)  # progressive display
            result = gen  # x = yield from → catches return value
            # result.choices[0].message.tool_calls, result.usage, etc.
        """
        api_kwargs = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        if tools:
            api_kwargs["tools"] = tools
        if self.provider_id == "openai":
            api_kwargs["stream_options"] = {"include_usage": True}
            if self.model.startswith(("o1", "o3", "o4", "gpt-5")):
                api_kwargs.pop("temperature")
                api_kwargs["max_completion_tokens"] = api_kwargs.pop("max_tokens")

        # Thinking/reasoning mode: enabled for ANY model (flash included) when
        # DEEPSEEK_THINKING is configured. Flash is non-thinking by default;
        # setting the effort (low/medium/high) turns on chain-of-thought,
        # which arrives via delta.reasoning_content and is forwarded as
        # ("thinking", ...) events for the foldable UI.
        if self.provider_id == "deepseek" and Config.DEEPSEEK_THINKING:
            api_kwargs["extra_body"] = {
                "thinking": {"type": "enabled"},
                "reasoning_effort": Config.DEEPSEEK_THINKING,
            }

        logger.debug(f"API call (stream): model={self.model}, msgs={len(messages)}, "
                     f"tools={len(tools or [])}")
        response = self._client.chat.completions.create(**api_kwargs)

        collected_content: str = ""
        collected_reasoning: str = ""
        collected_tool_calls: list[dict] = []
        usage_total: int = 0

        for chunk in response:
            if chunk.choices and len(chunk.choices) > 0:
                delta = chunk.choices[0].delta
                if delta:
                    # Chain-of-thought (reasoning models): streamed separately
                    # from content. Forwarded as ("thinking", ...) events so
                    # the UI can render a foldable thinking section.
                    reasoning = getattr(delta, "reasoning_content", None)
                    if reasoning is None:
                        _extra = getattr(delta, "model_extra", None) or {}
                        reasoning = _extra.get("reasoning_content")
                    if reasoning:
                        collected_reasoning += reasoning
                        yield ("thinking", reasoning)
                    if delta.content:
                        collected_content += delta.content
                        yield ("text", delta.content)
                    if delta.tool_calls:
                        for tc_delta in delta.tool_calls:
                            idx = tc_delta.index
                            while len(collected_tool_calls) <= idx:
                                collected_tool_calls.append({
                                    "id": "",
                                    "function": {"name": "", "arguments": ""},
                                })
                            if tc_delta.id:
                                collected_tool_calls[idx]["id"] = tc_delta.id
                            if tc_delta.function:
                                if tc_delta.function.name:
                                    collected_tool_calls[idx]["function"]["name"] += tc_delta.function.name
                                if tc_delta.function.arguments:
                                    collected_tool_calls[idx]["function"]["arguments"] += tc_delta.function.arguments
            if hasattr(chunk, "usage") and chunk.usage:
                usage_total = chunk.usage.total_tokens
                yield ("usage", usage_total)

        result = _StreamResult(
            content=collected_content,
            tool_calls_data=collected_tool_calls,
            usage_total=usage_total,
        )
        return result

    @property
    def context_window(self) -> int:
        """Maximum context window for the current model."""
        return 1_000_000 if self.provider_id == "deepseek" else 128_000


# ══════════════════════════════════════════════════════════════════════════════
# Stream accumulator result — mimics ChatCompletion interface
# ══════════════════════════════════════════════════════════════════════════════

class _StreamResult:
    """Accumulated streaming result that quacks like an OpenAI ChatCompletion.

    Provides .choices[0].message and .usage attributes that the engines expect.
    """

    def __init__(self, content: str, tool_calls_data: list[dict], usage_total: int):
        self._content = content
        self._tool_calls_data = tool_calls_data
        self._usage_total = usage_total

    @property
    def usage(self):
        if self._usage_total > 0:
            return _Usage(self._usage_total)
        return None

    @property
    def choices(self):
        return [_Choice(self._content, self._tool_calls_data)]


class _Usage:
    def __init__(self, total_tokens: int):
        self.total_tokens = total_tokens


class _Choice:
    def __init__(self, content: str, tool_calls_data: list[dict]):
        self.message = _Message(content, tool_calls_data)


class _Message:
    def __init__(self, content: str, tool_calls_data: list[dict]):
        self.content = content
        self.tool_calls = [_ToolCall(**tc) for tc in tool_calls_data]

    def model_dump(self) -> dict:
        """Used by engines to serialize the assistant message into conversation history."""
        result: dict = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            result["tool_calls"] = [
                {"id": tc.id, "type": "function",
                 "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in self.tool_calls
            ]
        return result


class _ToolCall:
    def __init__(self, id: str, function: dict):
        self.id = id
        self.function = _Function(function["name"], function["arguments"])


class _Function:
    def __init__(self, name: str, arguments: str):
        self.name = name
        self.arguments = arguments
