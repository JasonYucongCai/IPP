# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/schema.py — IPP v0.2.3 Formal Schema, Validators & Discovery

Codifies the IPP Json File structure from §7.2.1 / §7.9:

    F ::= { "$schema": S, "ipp_version": V, "node_id": N, ω_decl, ξ_decl }

    ω_decl ::= { "input": Port, "process": ProcessSpec, "output": Port }
    ξ_decl ::= { "integrity", "policy", "provenance", "error_handling",
                 "edge_topology" }          ← replaces constructor_declaration

Also implements the migration function μ : F_2.2 → F_2.3 (§7.11.2):
``constructor_declaration`` ↦ ``ipp_executor``, schema/version bump, and a
vacuous ``edge_topology`` addition (Theorem 5 — behavioral equivalence for
the pure-function constructor class).

Validation is dependency-free (draft-07 subset hand-rolled in
``validate_payload``) so the protocol runs anywhere.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Optional

from ipp.datatypes import (IPP_SCHEMA_URI, IPP_VERSION, IPPDefinition,
                           compute_checksum)


# ══════════════════════════════════════════════════════════════════════════════
# The Formal Schema (draft-07 style, dependency-free)
# ══════════════════════════════════════════════════════════════════════════════

IPP_JSON_SCHEMA: dict[str, Any] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "$id": "https://ipp-spec.org/v0.2.3/schema.json",
    "title": "IPP Json File — v0.2.3",
    "type": "object",
    "required": ["$schema", "ipp_version", "node_id", "ipp_object",
                 "ipp_executor"],
    "properties": {
        "$schema": {"type": "string", "const": IPP_SCHEMA_URI},
        "ipp_version": {"type": "string", "const": IPP_VERSION},
        "node_id": {"type": "string", "minLength": 1},
        "ipp_object": {"$ref": "#/definitions/IPPObjectDeclaration"},
        "ipp_executor": {"$ref": "#/definitions/IPPExecutorDeclaration"},
    },
    "definitions": {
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
                         "error_handling", "edge_topology"],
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
                "edge_topology": {
                    "type": "object",
                    "required": ["upstream", "downstream", "routing_rules",
                                 "edge_constraints"],
                    "properties": {
                        "upstream": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Set U — predecessor nodes",
                        },
                        "downstream": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Set D — successor nodes",
                        },
                        "routing_rules": {"type": "object"},
                        "edge_constraints": {
                            "type": "object",
                            "required": ["max_parallel_edges",
                                         "require_acknowledgment",
                                         "backpressure_policy"],
                            "properties": {
                                "max_parallel_edges": {"type": "integer"},
                                "require_acknowledgment": {"type": "boolean"},
                                "backpressure_policy": {
                                    "type": "string",
                                    "enum": ["drop", "buffer", "block"],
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
    """Validate a raw IPP Json File dict against the v0.2.3 schema.

    Returns a (possibly empty) list of error strings.
    """
    errors = validate_payload(data, IPP_JSON_SCHEMA, "$")
    # Retired block guard: constructor_declaration is v0.2.2 (§7.2.2)
    if "constructor_declaration" in data:
        errors.append("$: 'constructor_declaration' is retired in v0.2.3 — "
                      "use 'ipp_executor' (§7.2.2, §7.11)")
    # Topology sanity: no node may list itself as up/downstream
    node_id = data.get("node_id", "")
    et = (data.get("ipp_executor") or {}).get("edge_topology") or {}
    if node_id and node_id in et.get("upstream", []):
        errors.append(f"edge_topology.upstream: node {node_id!r} lists itself")
    if node_id and node_id in et.get("downstream", []):
        errors.append(f"edge_topology.downstream: node {node_id!r} lists itself")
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
# Migration — μ : F_2.2 → F_2.3 (§7.11.2, Definition 11)
# ══════════════════════════════════════════════════════════════════════════════

def migrate_v022(data: dict[str, Any]) -> dict[str, Any]:
    """Migrate a v0.2.2 IPP Json File dict to v0.2.3.

    constructor_declaration ↦ ipp_executor, schema/version bump, and a
    vacuous edge_topology addition (Theorem 5 — behavioral equivalence).
    """
    migrated = copy.deepcopy(data)
    if "constructor_declaration" in migrated:
        migrated["ipp_executor"] = migrated.pop("constructor_declaration")
    migrated["$schema"] = IPP_SCHEMA_URI
    migrated["ipp_version"] = IPP_VERSION
    executor = migrated.setdefault("ipp_executor", {})
    executor.setdefault("edge_topology", {
        "upstream": [], "downstream": [], "routing_rules": {},
        "edge_constraints": {"max_parallel_edges": 1,
                             "require_acknowledgment": False,
                             "backpressure_policy": "drop"}})
    return migrated
