# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/copilot/__init__.py — Enhanced Copilot-Style Agent System

Provides:
  - CodexEngine with Copilot architecture patterns
  - PromptAssembler for composable system prompts
  - HookSystem for extensible lifecycle hooks
  - AutopilotController for task completion detection
  - ContextSummarizer for intelligent context management
  - create_engine() factory function

Usage:
    from agents.copilot import CodexEngine, create_engine
    engine = create_engine(mode="agent", autopilot=True)
    result = engine.chat("Build a REST API for a todo app")
"""

from .engine import (
    CodexEngine, create_engine,
    ToolCallEvent, TurnContext, ApprovalDecision, AgentMode,
)
from .prompt_assembler import PromptAssembler, PromptContext, CODEX_SYSTEM_PROMPT
from .hooks import HookSystem, HookContext, HookResult
from .autopilot import AutopilotController
from .summarizer import ContextSummarizer, SummaryResult
