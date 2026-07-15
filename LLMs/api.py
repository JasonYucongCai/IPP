"""
LLMs API — decentralized public interface for the LLM providers package.

This is the SINGLE entry point for all LLM provider modules.
Currently provides the DeepSeek provider; additional providers (Claude, Gemini, etc.)
can be added as subfolders and re-exported here.
"""

from LLMs.deepseek import DeepSeekProvider

__all__ = ["DeepSeekProvider"]
