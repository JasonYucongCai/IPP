# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
# LLMs package — IPP v0.2.3 public surface
#
# The provider classes remain in their implementation modules; the
# public surface (router facade + IPPProvider) lives in ipp_executor.py.
from LLMs.deepseek import DeepSeekProvider

# Grok provider (lazy to avoid import errors if xAI key not set)
_GROK_AVAILABLE = False
try:
    from LLMs.grok import GrokProvider
    _GROK_AVAILABLE = True
except ImportError:
    GrokProvider = None

# IPP v0.2.2 surface (LLMs/ipp.json + LLMs/ipp_executor.py)
from LLMs.ipp_executor import (IPPProvider, get_provider, list_providers,
                               create_completion, switch_model,
                               ipp_definition, ipp_executor, execute_ipp,
                               register_ipp)

__all__ = ["DeepSeekProvider", "GrokProvider",
           "IPPProvider", "get_provider", "list_providers",
           "create_completion", "switch_model",
           "ipp_definition", "ipp_executor", "execute_ipp", "register_ipp"]
