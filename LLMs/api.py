"""
LLMs API — decentralized public interface for the LLM providers package.

This is the SINGLE entry point for all LLM provider modules.
Provides DeepSeek, Grok, and other providers through a unified interface.
"""

from LLMs.deepseek import DeepSeekProvider

# Grok provider (lazy to avoid import errors if xAI key not set)
_GROK_AVAILABLE = False
try:
    from LLMs.grok import GrokProvider
    _GROK_AVAILABLE = True
except ImportError:
    GrokProvider = None

__all__ = ["DeepSeekProvider", "GrokProvider"]
