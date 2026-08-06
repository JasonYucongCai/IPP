# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/schema.py — IPP v0.2.8 Formal Schema, Validators & Discovery

Codifies the IPP Json File structure from §2.1 / §9:

    F ::= { "$schema": S, "ipp_version": V, "node_id": N,
            "channels": [channel₁, ..., channelₙ],
            "internal_topology"?: InternalTopology }
    channel ::= { "channel_id": C, "ipp_object": ω_decl,
                  "ipp_executor": ξ_decl }

    ω_decl ::= { "input": Port, "process": ProcessSpec, "output": Port }
    ξ_decl ::= { "integrity", "policy", "provenance", "error_handling",
                 "edge_capabilities" }  ← K_τ — the space of POSSIBLE
                                            edges only (Invariant I9)

v0.2.8 topology decoupling: the Json File MUST NOT contain concrete
external wiring (no upstream[]/downstream[] lists). External topology
τ* is resolved by the Constructor Γ against the graph context and built
into Ξ (Invariants I9–I11). Internal topology IS declarative — the
file may carry ``internal_topology.edges`` (port-level DAG, Invariants
I15–I17), wired into each executor by Γ at Step 6.

Also implements the migration functions:
    μ_2.2→2.8 : constructor_declaration ↦ ipp_executor + channels wrap
                (migrate_v022)
    μ_2.3→2.8 : edge_topology ↦ edge_capabilities (migrate_v023) — the
                concrete wiring is extracted as the initial realized
                topology τ* (constructor-built state), and the file
                gains a generic capability space.
    μ_2.6→2.8 : ipp_object/ipp_executor ↦ channels[0] (migrate_v026) —
                the v0.2.8 multi-channel restructure (§2.1 Migration).

Validation is dependency-free (draft-07 subset hand-rolled in
``validate_payload``) so the protocol runs anywhere.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Optional

from ipp.datatypes import (FLOW_MODES, IPP_SCHEMA_URI, IPP_VERSION,
                           IPPDefinition, compute_checksum)


# ══════════════════════════════════════════════════════════════════════════════
# The Formal Schema (draft-07 style, dependency-free)
# ══════════════════════════════════════════════════════════════════════════════

IPP_JSON_SCHEMA: dict[str, Any] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "$id": "https://ipp-spec.org/v0.2.8/schema.json",
    "title": "IPP Json File — v0.2.8",
    "type": "object",
    "required": ["$schema", "ipp_version", "node_id", "channels"],
    "properties": {
        "$schema": {"type": "string", "const": IPP_SCHEMA_URI},
        "ipp_version": {"type": "string", "const": IPP_VERSION},
        "node_id": {"type": "string", "minLength": 1},
        "channels": {
            "type": "array",
            "minItems": 1,
            "description": "n ≥ 1 independent channels; each a complete "
                           "(ipp_object, ipp_executor) pair (§1.2, §2.1).",
            "items": {"$ref": "#/definitions/ChannelDeclaration"},
        },
        "internal_topology": {"$ref": "#/definitions/InternalTopology"},
    },
    "definitions": {
        "ChannelDeclaration": {
            "type": "object",
            "required": ["channel_id", "ipp_object", "ipp_executor"],
            "properties": {
                "channel_id": {"type": "string", "minLength": 1},
                "ipp_object": {"$ref": "#/definitions/IPPObjectDeclaration"},
                "ipp_executor": {"$ref": "#/definitions/IPPExecutorDeclaration"},
            },
        },
        "InternalTopology": {
            "type": "object",
            "description": "E_int — the declared internal edge set "
                           "(§1.3, §2.5). Port-level DAG (I15).",
            "required": ["edges"],
            "properties": {
                "edges": {
                    "type": "array",
                    "items": {"$ref": "#/definitions/InternalEdge"},
                },
            },
        },
        "InternalEdge": {
            "type": "object",
            "description": "e_int := (s, t, μ, θ) — from output port to "
                           "input port, distinct channels (R1–R2).",
            "required": ["from", "to", "mode"],
            "properties": {
                "from": {"$ref": "#/definitions/InternalEndpoint"},
                "to": {"$ref": "#/definitions/InternalEndpoint"},
                "mode": {
                    "type": "string",
                    "enum": ["blocking", "non_blocking", "callback"],
                },
                "timeout_ms": {
                    "type": "integer", "minimum": 1,
                    "description": "θ — enforced only when mode=blocking.",
                },
                "edge_id": {"type": "string"},
            },
        },
        "InternalEndpoint": {
            "type": "object",
            "required": ["channel_id", "port"],
            "properties": {
                "channel_id": {"type": "string", "minLength": 1},
                "port": {"type": "string", "enum": ["input", "output"]},
            },
        },
        "Port": {
            "type": "object",
            "required": ["core_flow", "accommodation", "template"],
            "properties": {
                "core_flow": {
                    "type": "object",
                    "required": ["payload", "metadata", "control_status"],
                    "properties": {
                        "payload": {"type": "object"},
                        "metadata": {"type": "object"},
                        "control_status": {"type": "object"},
                    },
                },
                "accommodation": {
                    "type": "object",
                    "required": ["routing_addressing", "policies_qos"],
                    "properties": {
                        "routing_addressing": {"type": "object"},
                        "policies_qos": {"type": "object"},
                    },
                },
                "template": {
                    "type": "object",
                    "properties": {
                        "schema": {"type": "object"},
                        "example": {"type": "object"},
                    },
                },
            },
        },
        "IPPObjectDeclaration": {
            "type": "object",
            "required": ["input", "process", "output"],
            "properties": {
                "input": {"$ref": "#/definitions/Port"},
                "process": {
                    "type": "object",
                    "required": ["type", "description"],
                    "properties": {
                        "type": {"type": "string"},
                        "description": {"type": "string"},
                        "implementation": {"type": "string"},
                    },
                },
                "output": {"$ref": "#/definitions/Port"},
            },
        },
        "IPPExecutorDeclaration": {
            "type": "object",
            "required": ["integrity", "policy", "provenance",
                         "error_handling", "edge_capabilities"],
            "properties": {
                "integrity": {
                    "type": "object",
                    "required": ["checksum_algorithm", "signature_required",
                                 "verification_endpoint",
                                 "payload_validation_schema"],
                    "properties": {
                        "checksum_algorithm": {
                            "type": "string",
                            "enum": ["sha256", "sha512", "blake3"],
                        },
                        "signature_required": {"type": "boolean"},
                        "verification_endpoint": {"type": ["string", "null"]},
                        "payload_validation_schema": {"type": ["object", "null"]},
                    },
                },
                "policy": {
                    "type": "object",
                    "properties": {
                        "max_cost_per_call_usd": {"type": "number"},
                        "max_latency_ms": {"type": "integer"},
                        "rate_limit_rps": {"type": "integer"},
                        "security_clearance": {"type": "string"},
                        "retry_policy": {
                            "type": "object",
                            "required": ["max_retries", "backoff_strategy"],
                            "properties": {
                                "max_retries": {"type": "integer"},
                                "backoff_strategy": {
                                    "type": "string",
                                    "enum": ["constant", "exponential", "jitter"],
                                },
                            },
                        },
                    },
                },
                "provenance": {
                    "type": "object",
                    "properties": {
                        "audit_level": {
                            "type": "string",
                            "enum": ["none", "summary", "full"],
                        },
                        "log_endpoint": {"type": "string"},
                        "chain_of_custody": {"type": "boolean"},
                    },
                },
                "error_handling": {
                    "type": "object",
                    "properties": {
                        "fallback_nodes": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "circuit_breaker": {
                            "type": "object",
                            "required": ["failure_threshold",
                                         "recovery_timeout_ms"],
                            "properties": {
                                "failure_threshold": {"type": "integer"},
                                "recovery_timeout_ms": {"type": "integer"},
                            },
                        },
                        "escalation_policy": {
                            "type": "object",
                            "required": ["max_escalation_depth",
                                         "escalation_delay_ms"],
                            "properties": {
                                "max_escalation_depth": {"type": "integer"},
                                "escalation_delay_ms": {"type": "integer"},
                            },
                        },
                    },
                },
                "edge_capabilities": {
                    "type": "object",
                    "description": "K_τ — the space of POSSIBLE edges "
                                    "(Definition 11). Explicitly NOT a "
                                    "concrete topology: the realized wiring "
                                    "τ* is resolved by the IPP Constructor at "
                                    "construction time and built into the IPP "
                                    "Executor. This file must never contain "
                                    "concrete upstream[]/downstream[] wiring "
                                    "(Invariant I9).",
                    "required": ["upstream_compatible",
                                 "downstream_compatible",
                                 "routing_modes",
                                 "constraint_envelope"],
                    "properties": {
                        "upstream_compatible": {
                            "type": "array",
                            "description": "C_U — admissible upstream edge classes",
                            "items": {
                                "type": "object",
                                "required": ["node_class", "output_logical_type",
                                             "edge_count_range", "compatibility"],
                                "properties": {
                                    "node_class": {"type": "string"},
                                    "output_logical_type": {"type": "string"},
                                    "edge_count_range": {
                                        "type": "object",
                                        "required": ["min", "max"],
                                        "properties": {
                                            "min": {"type": "integer", "minimum": 0},
                                            "max": {"type": "integer", "minimum": 0},
                                        },
                                    },
                                    "compatibility": {
                                        "type": "string",
                                        "enum": ["exact", "convertible", "any"],
                                    },
                                },
                            },
                        },
                        "downstream_compatible": {
                            "type": "array",
                            "description": "C_D — admissible downstream edge classes",
                            "items": {
                                "type": "object",
                                "required": ["node_class", "input_logical_type",
                                             "edge_count_range", "compatibility"],
                                "properties": {
                                    "node_class": {"type": "string"},
                                    "input_logical_type": {"type": "string"},
                                    "edge_count_range": {
                                        "type": "object",
                                        "required": ["min", "max"],
                                        "properties": {
                                            "min": {"type": "integer", "minimum": 0},
                                            "max": {"type": "integer", "minimum": 0},
                                        },
                                    },
                                    "compatibility": {
                                        "type": "string",
                                        "enum": ["exact", "convertible", "any"],
                                    },
                                },
                            },
                        },
                        "routing_modes": {
                            "type": "array",
                            "items": {
                                "type": "string",
                                "enum": ["unicast", "multicast", "broadcast",
                                         "anycast", "reduce"],
                            },
                        },
                        "constraint_envelope": {
                            "type": "object",
                            "description": "C — bounds any resolved topology must respect",
                            "required": ["max_parallel_edges", "acknowledgment",
                                         "backpressure_modes", "resolution_policy"],
                            "properties": {
                                "max_parallel_edges": {"type": "integer", "minimum": 1},
                                "acknowledgment": {
                                    "type": "string",
                                    "enum": ["optional", "required", "unsupported"],
                                },
                                "backpressure_modes": {
                                    "type": "array",
                                    "items": {
                                        "type": "string",
                                        "enum": ["drop", "buffer", "block"],
                                    },
                                },
                                "resolution_policy": {
                                    "type": "string",
                                    "enum": ["constructor_resolved",
                                             "supervisor_guided", "open"],
                                },
                            },
                        },
                    },
                },
            },
        },
    },
}


# ══════════════════════════════════════════════════════════════════════════════
# Minimal draft-07 subset validator (dependency-free)
# ══════════════════════════════════════════════════════════════════════════════

def validate_payload(value: Any, schema: Optional[dict[str, Any]],
                     path: str = "$") -> list[str]:
    """Validate ``value`` against a draft-07 subset schema.

    Supports: type (incl. arrays), const, enum, required, properties,
    items, minLength, minimum, minItems. Unknown keys are ignored so
    richer schemas (descriptions etc.) pass through untouched.
    """
    errors: list[str] = []
    if not isinstance(schema, dict) or not schema:
        return errors
    _validate(value, schema, path, errors)
    return errors


def _validate(value: Any, schema: dict[str, Any], path: str,
              errors: list[str]) -> None:
    schema_type = schema.get("type")
    if isinstance(schema_type, list):
        if not any(_type_ok(value, t) for t in schema_type):
            errors.append(f"{path}: expected type {schema_type}, got "
                          f"{type(value).__name__}")
            return
    elif schema_type and not _type_ok(value, schema_type):
        errors.append(f"{path}: expected type {schema_type!r}, got "
                      f"{type(value).__name__}")
        return

    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: expected const {schema['const']!r}")

    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: value {value!r} not in enum "
                      f"{schema['enum']}")

    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: length {len(value)} < minLength "
                          f"{schema['minLength']}")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: {value} < minimum {schema['minimum']}")

    if isinstance(value, dict):
        if "required" in schema:
            for key in schema["required"]:
                if key not in value:
                    errors.append(f"{path}: missing required property "
                                  f"{key!r}")
        for key, sub in (schema.get("properties") or {}).items():
            if key in value:
                _validate(value[key], sub, f"{path}.{key}", errors)
    elif isinstance(value, list):
        items_schema = schema.get("items")
        if items_schema and "minItems" in schema and \
                len(value) < schema["minItems"]:
            errors.append(f"{path}: {len(value)} items < minItems "
                          f"{schema['minItems']}")
        if items_schema:
            for i, item in enumerate(value):
                _validate(item, items_schema, f"{path}[{i}]", errors)


def _type_ok(value: Any, type_name: str) -> bool:
    if type_name == "object":
        return isinstance(value, dict)
    if type_name == "array":
        return isinstance(value, list)
    if type_name == "string":
        return isinstance(value, str)
    if type_name == "boolean":
        return isinstance(value, bool)
    if type_name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if type_name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_name == "null":
        return value is None
    return True


# ══════════════════════════════════════════════════════════════════════════════
# Definition validation
# ══════════════════════════════════════════════════════════════════════════════

def validate_definition(data: dict[str, Any]) -> list[str]:
    """Validate a raw IPP Json File dict against the v0.2.8 schema.

    Returns a (possibly empty) list of error strings. Includes the
    internal-topology validity rules R1–R4 (§2.1, Invariants I15–I16).
    """
    errors = validate_payload(data, IPP_JSON_SCHEMA, "$")
    # Retired block guards
    if "constructor_declaration" in data:
        errors.append("$: 'constructor_declaration' is retired in v0.2.8 — "
                      "use 'ipp_executor' (§2.1, §9)")
    if "ipp_object" in data or "ipp_executor" in data:
        errors.append("$: top-level 'ipp_object'/'ipp_executor' are "
                      "retired in v0.2.8 — declare 'channels' array with "
                      "per-channel pairs (§2.1). Run migrate_v026().")
    for ch in data.get("channels", []) or []:
        executor = ch.get("ipp_executor") or {}
        if "edge_topology" in executor:
            errors.append("$: 'edge_topology' (concrete wiring) is retired "
                          "in v0.2.8 — Invariant I9: F must declare only "
                          "'edge_capabilities' (the space of possible "
                          "edges). Run migrate_v023().")
        # Invariant I9 — no concrete topology may appear in F: the file
        # must not carry upstream[]/downstream[] wiring lists anywhere.
        ec = executor.get("edge_capabilities") or {}
        for forbidden in ("upstream", "downstream", "routing_rules",
                          "edge_constraints"):
            if forbidden in ec:
                errors.append(f"edge_capabilities.{forbidden}: concrete "
                              f"wiring is forbidden in v0.2.8 (Invariant "
                              f"I9) — declare capability classes instead")
    errors.extend(validate_internal_topology(data))
    return errors


def validate_internal_topology(data: dict[str, Any]) -> list[str]:
    """Internal edge validity rules R1–R4 (§2.1, I15/I16/I17).

      R1 — from.port = "output" ∧ to.port = "input" (I16)
      R2 — from.channel_id ≠ to.channel_id
      R3 — every channel_id references a declared channel
      R4 — G_int = (V_int, E_int) is a port-level DAG (I15)

    Returns a (possibly empty) list of error strings.
    """
    errors: list[str] = []
    topo = data.get("internal_topology")
    if not topo:
        return errors
    raw_edges = topo.get("edges") or []
    if not isinstance(raw_edges, list):
        return errors
    channels = [c.get("channel_id", "")
                for c in (data.get("channels") or [])]
    channel_set = set(channels)

    for i, e in enumerate(raw_edges):
        if not isinstance(e, dict):
            errors.append(f"internal_topology.edges[{i}]: malformed edge")
            continue
        frm = e.get("from") or {}
        to = e.get("to") or {}
        src_ch, dst_ch = frm.get("channel_id", ""), to.get("channel_id", "")
        src_port, dst_port = frm.get("port", ""), to.get("port", "")
        mode = e.get("mode", "blocking")
        # R1 — direction (I16)
        if src_port != "output":
            errors.append(f"internal_topology.edges[{i}]: R1 — from.port "
                          f"must be \"output\" (got {src_port!r})")
        if dst_port != "input":
            errors.append(f"internal_topology.edges[{i}]: R1 — to.port "
                          f"must be \"input\" (got {dst_port!r})")
        # R2 — distinct channels
        if src_ch and src_ch == dst_ch:
            errors.append(f"internal_topology.edges[{i}]: R2 — internal "
                          f"edge must connect two distinct channels "
                          f"({src_ch!r} → {src_ch!r})")
        # R3 — valid references
        if src_ch and src_ch not in channel_set:
            errors.append(f"internal_topology.edges[{i}]: R3 — from "
                          f"channel {src_ch!r} not declared in channels")
        if dst_ch and dst_ch not in channel_set:
            errors.append(f"internal_topology.edges[{i}]: R3 — to "
                          f"channel {dst_ch!r} not declared in channels")
        # Flow mode well-formedness
        if mode not in FLOW_MODES:
            errors.append(f"internal_topology.edges[{i}]: mode {mode!r} "
                          f"not in {FLOW_MODES}")
        timeout = e.get("timeout_ms")
        if mode == "blocking" and timeout is not None and \
                (not isinstance(timeout, int) or timeout < 1):
            errors.append(f"internal_topology.edges[{i}]: blocking "
                          f"timeout_ms must be a positive integer")

    # R4 — port-level DAG (Invariant I15): DFS cycle detection over
    # vertices (channel_id, port); edges output → input only.
    adj: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for e in raw_edges:
        if not isinstance(e, dict):
            continue
        frm = e.get("from") or {}
        to = e.get("to") or {}
        src = (frm.get("channel_id", ""), frm.get("port", ""))
        dst = (to.get("channel_id", ""), to.get("port", ""))
        if src[0] and dst[0] and src != dst:
            adj.setdefault(src, []).append(dst)

    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[tuple[str, str], int] = {}

    def dfs(v: tuple[str, str]) -> bool:
        """Returns True if a cycle is found from v."""
        color[v] = GRAY
        for w in adj.get(v, []):
            if color.get(w, WHITE) == GRAY:
                return True
            if color.get(w, WHITE) == WHITE and dfs(w):
                return True
        color[v] = BLACK
        return False

    for v in adj:
        if color.get(v, WHITE) == WHITE and dfs(v):
            errors.append("internal_topology: R4 — port-level cycle "
                          "detected (Invariant I15: G_int must be a DAG)")
            break
    return errors


def load_definition_file(path: Path | str) -> IPPDefinition:
    """Load and validate an IPP Json File, returning an IPPDefinition."""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    errors = validate_definition(data)
    if errors:
        raise ValueError(f"IPP Json File invalid ({path}): "
                         + "; ".join(errors))
    return IPPDefinition.from_dict(data)


def discover_ipp_files(root: Path | str) -> list[Path]:
    """Discover every ``ipp.json`` under ``root`` (recursive)."""
    root = Path(root)
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("ipp.json") if p.is_file())


# ══════════════════════════════════════════════════════════════════════════════
# Migration — μ : F_2.2 → F_2.6 and μ : F_2.3 → F_2.6
# ══════════════════════════════════════════════════════════════════════════════

def _default_capability_space() -> dict[str, Any]:
    """A generic open capability space (any node may connect)."""
    return {
        "upstream_compatible": [
            {"node_class": "any", "output_logical_type": "any",
             "edge_count_range": {"min": 0, "max": 16},
             "compatibility": "any"}],
        "downstream_compatible": [
            {"node_class": "any", "input_logical_type": "any",
             "edge_count_range": {"min": 0, "max": 16},
             "compatibility": "any"}],
        "routing_modes": ["unicast", "multicast"],
        "constraint_envelope": {
            "max_parallel_edges": 8,
            "acknowledgment": "optional",
            "backpressure_modes": ["buffer", "block"],
            "resolution_policy": "constructor_resolved"},
    }


def migrate_v022(data: dict[str, Any]) -> dict[str, Any]:
    """Migrate a v0.2.2 IPP Json File dict to v0.2.8.

    constructor_declaration ↦ ipp_executor, single pair wrapped into
    the ``channels`` array (channel_id "default"), schema/version bump,
    and a vacuous edge_capabilities addition.
    """
    migrated = copy.deepcopy(data)
    if "constructor_declaration" in migrated:
        migrated["ipp_executor"] = migrated.pop("constructor_declaration")
    migrated["$schema"] = IPP_SCHEMA_URI
    migrated["ipp_version"] = IPP_VERSION
    executor = migrated.setdefault("ipp_executor", {})
    executor.setdefault("edge_capabilities", _default_capability_space())
    migrated["channels"] = [
        {"channel_id": "default",
         "ipp_object": migrated.pop("ipp_object", {}),
         "ipp_executor": migrated.pop("ipp_executor", {})}]
    return migrated


def _derive_classes(peers: list[str]) -> list[dict[str, Any]]:
    """Derive capability classes from concrete peer node_ids.

    Each peer's top-level folder becomes a node_class compatibility
    class. Empty peer sets yield a generic open class (hub routers).
    """
    if not peers:
        return [{"node_class": "any", "output_logical_type": "any",
                 "edge_count_range": {"min": 0, "max": 16},
                 "compatibility": "any"}]
    classes: list[dict[str, Any]] = []
    seen: set[str] = set()
    for peer in peers:
        cls = peer.split(".")[0] if "." in peer else peer
        if cls in seen:
            continue
        seen.add(cls)
        count = sum(1 for p in peers
                    if (p.split(".")[0] if "." in p else p) == cls)
        classes.append({
            "node_class": cls,
            "output_logical_type": "any",
            "edge_count_range": {"min": 0, "max": max(count * 4, 1)},
            "compatibility": "exact",
        })
    return classes


def migrate_v023(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Migrate a v0.2.3 IPP Json File dict to v0.2.8.

    μ : F_2.3 → F_2.8 — ``edge_topology`` (concrete wiring) is replaced
    by ``edge_capabilities`` (K_τ — the space of possible edges only):

      1. The concrete wiring is extracted from the file and returned as
         the *initial realized topology* τ* — a constructed runtime
         artifact of Ξ (Invariants I9–I11). The file never keeps it.
      2. The capability space is derived from the old concrete peers:
         each peer's top-level folder becomes a node_class compatibility
         class (exact wiring preserved in τ*; the space stays bounded
         for re-resolution by Γ against the live graph context).
      3. The single (ipp_object, ipp_executor) pair is wrapped into the
         ``channels`` array (channel_id "default", §2.1 Migration).

    Returns ``(migrated_file, realized_topology)``.
    """
    migrated = copy.deepcopy(data)
    migrated["$schema"] = IPP_SCHEMA_URI
    migrated["ipp_version"] = IPP_VERSION

    executor = migrated.setdefault("ipp_executor", {})
    old = executor.pop("edge_topology", {}) or {}
    old_up = list(old.get("upstream", []))
    old_down = list(old.get("downstream", []))
    old_rules = copy.deepcopy(old.get("routing_rules", {}))
    old_c = old.get("edge_constraints") or {}

    # τ* — the realized topology preserved from the v0.2.3 declaration.
    realized: dict[str, Any] = {
        "upstream": old_up,
        "downstream": old_down,
        "routing_rules": old_rules,
        "edge_constraints": {
            "max_parallel_edges": int(old_c.get("max_parallel_edges", 1)),
            "acknowledgment": ("required" if old_c.get("require_acknowledgment")
                               else "optional"),
            "backpressure_modes": [old_c.get("backpressure_policy", "buffer")],
            "resolution_policy": "constructor_resolved",
        },
    }

    # K_τ — the derived capability space (class-bounded, exact compat).
    # The constraint envelope must admit the preserved τ* (Theorem 7).
    max_parallel = max(1, len(old_down),
                       int(old_c.get("max_parallel_edges", 1)))
    cap = {
        "upstream_compatible": _derive_classes(old_up),
        "downstream_compatible": _derive_classes(old_down),
        "routing_modes": ["unicast", "multicast", "broadcast", "anycast"],
        "constraint_envelope": {
            "max_parallel_edges": max_parallel,
            "acknowledgment": ("required" if old_c.get("require_acknowledgment")
                               else "optional"),
            "backpressure_modes":
                [old_c.get("backpressure_policy", "buffer")],
            "resolution_policy": "constructor_resolved",
        },
    }
    executor["edge_capabilities"] = cap
    migrated["channels"] = [
        {"channel_id": "default",
         "ipp_object": migrated.pop("ipp_object", {}),
         "ipp_executor": migrated.pop("ipp_executor", {})}]
    return migrated, realized


def migrate_v026(data: dict[str, Any]) -> dict[str, Any]:
    """Migrate a v0.2.8 IPP Json File dict to v0.2.8.

    μ : F_2.6 → F_2.8 — the multi-channel restructure (§2.1 Migration):
    the top-level single ``ipp_object``/``ipp_executor`` pair is wrapped
    into a single-element ``channels`` array with channel_id "default".
    An existing ``internal_topology`` (v0.2.8 files may carry one) is
    preserved untouched. Schema/version bumped to 0.2.8.
    """
    migrated = copy.deepcopy(data)
    migrated["$schema"] = IPP_SCHEMA_URI
    migrated["ipp_version"] = IPP_VERSION
    migrated["channels"] = [
        {"channel_id": "default",
         "ipp_object": migrated.pop("ipp_object", {}),
         "ipp_executor": migrated.pop("ipp_executor", {})}]
    return migrated
