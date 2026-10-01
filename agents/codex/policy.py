# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/codex/policy.py — Approval + sandbox policy (Python port of Rust)

Faithful port of the approval-policy decision logic:

  codex-rs/protocol/src/protocol.rs   →  AskForApproval, GranularApprovalConfig
  codex-rs/core/src/tools/sandboxing.rs
      default_exec_approval_requirement()   →  EXACT port below
      sandbox_override_for_first_attempt()  →  port (no exec-policy in Python)
  codex_sandboxing::compatibility_sandbox_policy_for_permission_profile

Semantics (from the Rust doc comments):
  • Never          — do not ask; failures are returned to the model
  • OnRequest      — ask unless filesystem access is unrestricted
  • Granular(...)  — ask unless unrestricted, but auto-reject when
                     sandbox approval is disabled in the granular config
  • UnlessTrusted  — always ask
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Optional


# ══════════════════════════════════════════════════════════════════════════════
# AskForApproval — port of codex_protocol::protocol::AskForApproval
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class GranularApprovalConfig:
    """Fine-grained approval controls (Rust GranularApprovalConfig).

    True  = commands in that category are ALLOWED to prompt.
    False = requests are automatically REJECTED instead of shown.
    """
    sandbox_approval: bool = True
    rules: bool = True
    skill_approval: bool = True
    request_permissions: bool = True
    mcp_elicitations: bool = True

    def allows_sandbox_approval(self) -> bool:
        return self.sandbox_approval

    def allows_rules_approval(self) -> bool:
        return self.rules

    def allows_skill_approval(self) -> bool:
        return self.skill_approval

    def allows_request_permissions(self) -> bool:
        return self.request_permissions

    def allows_mcp_elicitations(self) -> bool:
        return self.mcp_elicitations


class AskForApproval(enum.Enum):
    """Approval policy for tool calls (Rust AskForApproval).

    Member values ARE the wire labels — the Rust `.value()` call maps
    to plain `.value` attribute access in Python.
    """
    UnlessTrusted = "untrusted"
    OnRequest = "on_request"          # Rust default (alias on-failure)
    Granular = "granular"
    Never = "never"


# ══════════════════════════════════════════════════════════════════════════════
# Filesystem sandbox policy — port of codex_protocol::permissions
# ══════════════════════════════════════════════════════════════════════════════

class FileSystemSandboxKind(enum.Enum):
    Unrestricted = "unrestricted"
    Restricted = "restricted"


@dataclass
class FileSystemSandboxPolicy:
    kind: FileSystemSandboxKind = FileSystemSandboxKind.Unrestricted
    read_only_roots: list = field(default_factory=list)


class PermissionProfile(enum.Enum):
    """Simplified permission profile (Rust PermissionProfile).

    ReadOnly → restricted FS; Edit/FullTrust → unrestricted (local trust).
    """
    ReadOnly = "read_only"
    Edit = "edit"
    FullTrust = "full_trust"


def compatibility_sandbox_policy_for_permission_profile(
        profile: PermissionProfile, cwd: str = "") -> FileSystemSandboxPolicy:
    """Port of codex_sandboxing::compatibility_sandbox_policy_for_permission_profile."""
    if profile == PermissionProfile.ReadOnly:
        return FileSystemSandboxPolicy(
            kind=FileSystemSandboxKind.Restricted,
            read_only_roots=[cwd] if cwd else [])
    return FileSystemSandboxPolicy(kind=FileSystemSandboxKind.Unrestricted)


def parse_approval_policy(value) -> AskForApproval:
    """Parse an approval policy from string/enum/None → AskForApproval."""
    if isinstance(value, AskForApproval):
        return value
    if value is None:
        return AskForApproval.OnRequest
    if isinstance(value, tuple) and len(value) == 2:
        # (AskForApproval.Granular, GranularApprovalConfig) pair
        return value
    if isinstance(value, str):
        key = value.strip().lower().replace("-", "_")
        for policy in AskForApproval:
            if policy.value == key or policy.name.lower() == key:
                return policy
        if key in ("on_failure", "default"):
            return AskForApproval.OnRequest
    return AskForApproval.OnRequest


# ══════════════════════════════════════════════════════════════════════════════
# Exec approval requirement — port of sandboxing.rs
# ══════════════════════════════════════════════════════════════════════════════

@dataclass
class ExecApprovalRequirement:
    """What the tool orchestrator should do with a given tool call."""
    kind: str = "skip"                    # skip | needs_approval | forbidden
    reason: Optional[str] = None
    bypass_sandbox: bool = False
    proposed_execpolicy_amendment: Optional[str] = None

    @property
    def is_skip(self) -> bool:
        return self.kind == "skip"

    @property
    def needs_approval(self) -> bool:
        return self.kind == "needs_approval"

    @property
    def is_forbidden(self) -> bool:
        return self.kind == "forbidden"


def default_exec_approval_requirement(
        policy: AskForApproval,
        file_system_sandbox_policy: FileSystemSandboxPolicy,
) -> ExecApprovalRequirement:
    """EXACT port of sandboxing.rs default_exec_approval_requirement.

    Rust doc:
      - Never: do not ask
      - OnRequest: ask unless filesystem access is unrestricted
      - Granular: ask unless filesystem access is unrestricted, but
        auto-reject when granular sandbox approval is disabled.
      - UnlessTrusted: always ask
    """
    if isinstance(policy, tuple):
        policy, granular_config = policy
    else:
        granular_config = None

    if policy == AskForApproval.Never:
        needs_approval = False
    elif policy in (AskForApproval.OnRequest, AskForApproval.Granular):
        needs_approval = (
            file_system_sandbox_policy.kind == FileSystemSandboxKind.Restricted)
    elif policy == AskForApproval.UnlessTrusted:
        needs_approval = True
    else:  # pragma: no cover — defensive
        needs_approval = True

    if (needs_approval and policy == AskForApproval.Granular
            and granular_config is not None
            and not granular_config.allows_sandbox_approval()):
        return ExecApprovalRequirement(
            kind="forbidden",
            reason="approval policy disallowed sandbox approval prompt")
    if needs_approval:
        return ExecApprovalRequirement(kind="needs_approval")
    return ExecApprovalRequirement(kind="skip", bypass_sandbox=False)


# ══════════════════════════════════════════════════════════════════════════════
# Sandbox override — port of sandboxing.rs sandbox_override_for_first_attempt
# ══════════════════════════════════════════════════════════════════════════════

class SandboxOverride(enum.Enum):
    NoOverride = "no_override"
    BypassSandboxFirstAttempt = "bypass_sandbox_first_attempt"


def unsandboxed_execution_allowed(
        file_system_sandbox_policy: FileSystemSandboxPolicy) -> bool:
    """Port-lite: unsandboxed runs discard read-only roots."""
    return file_system_sandbox_policy.kind == FileSystemSandboxKind.Unrestricted


def sandbox_override_for_first_attempt(
        exec_approval_requirement: ExecApprovalRequirement,
        file_system_sandbox_policy: FileSystemSandboxPolicy,
) -> SandboxOverride:
    """Port of sandboxing.rs sandbox_override_for_first_attempt.

    (Python tools run natively — there is no real sandbox; the override
    decides whether the first attempt may bypass the read-only policy.)
    """
    if not unsandboxed_execution_allowed(file_system_sandbox_policy):
        return SandboxOverride.NoOverride
    if exec_approval_requirement.kind == "skip" and \
            exec_approval_requirement.bypass_sandbox:
        return SandboxOverride.BypassSandboxFirstAttempt
    return SandboxOverride.NoOverride
