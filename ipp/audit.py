# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
ipp/audit.py — IPP v0.2.8 Provenance / Audit Log (Λ8 → Ξ_k.ρ)

Implements the ``provenance`` section of ξ_decl (§7.5.2):
  • audit_level        — none | summary | full
  • log_endpoint       — where records are persisted (URI or file path)
  • chain_of_custody   — hash-chained, tamper-evident append-only log

Invariant I6 (Audit Completeness): when audit_level is 'full', every
invocation, policy check, and fallback event is recorded immutably.
Axiom X3: hash(Record_n) = H(Record_n.data ∥ hash(Record_{n-1})).
Axiom X9: internal-edge traversals are recorded in both the source and
target executors' logs (edge id, timestamp, payload hash, flow-control
mode, completion status) — v0.2.8 internal topology provenance.

Immutability is achieved by:
  1. Append-only JSONL file (never rewritten).
  2. Hash chaining — each record embeds the previous record's hash.
  3. Single-writer discipline via an in-process lock; cross-process
     writers heal their chain by re-syncing the file tail.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any, Optional

from ipp.datatypes import ExecutionRecord, chain_hash, new_id, utcnow

logger = logging.getLogger("ipp.audit")


class AuditLog:
    """Append-only, hash-chained provenance log for IPP executions."""

    def __init__(self, log_endpoint: str = "", level: str = "full",
                 chain_of_custody: bool = True):
        self.level = level                    # none | summary | full
        self.chain_of_custody = chain_of_custody
        self._lock = threading.Lock()
        self._path: Optional[Path] = None
        self._last_hash = ""
        if log_endpoint:
            ep = log_endpoint
            if ep.startswith("file://"):
                ep = ep[len("file://"):]
            if ep:
                self._path = Path(ep)
                try:
                    self._path.parent.mkdir(parents=True, exist_ok=True)
                    self._recover_last_hash()
                except OSError as e:  # pragma: no cover
                    logger.warning("AuditLog: endpoint unusable: %s", e)
                    self._path = None

    # ── Setup ────────────────────────────────────────────────────────────

    def _recover_last_hash(self) -> None:
        """Restore the chain tail from the log file on startup."""
        if not self._path or not self._path.exists():
            return
        self._last_hash = self._read_tail_hash()

    def _read_tail_hash(self) -> str:
        """The record_hash of the last valid record in the file."""
        if not self._path or not self._path.exists():
            return ""
        last_hash = ""
        try:
            with self._path.open("r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        last_hash = json.loads(line).get("record_hash", "")
                    except json.JSONDecodeError:
                        continue
        except OSError:
            pass
        return last_hash

    # ── Recording ─────────────────────────────────────────────────────────

    def append(self, record: ExecutionRecord) -> None:
        """Append one execution record to the audit log (immutably).

        The file tail is the single source of truth for the previous
        link — re-syncing heals divergence between in-memory chains of
        concurrent writers.
        """
        if self.level == "none":
            return
        with self._lock:
            self._last_hash = self._read_tail_hash()
            if self.chain_of_custody:
                record.previous_record_hash = self._last_hash
            # Re-seal so the record hash covers the chained predecessor
            record.finalize(record.input_hash, record.output_checksum,
                            algorithm=record.checksum_algorithm)
            self._last_hash = record.record_hash
            if self._path:
                try:
                    with self._path.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(record.to_dict(), default=str) + "\n")
                        f.flush()
                except OSError as e:
                    logger.error("AuditLog: append failed: %s", e)

    def append_event(self, node_id: str, event_type: str,
                     detail: Optional[dict[str, Any]] = None) -> None:
        """Record a non-execution event (policy check, route, fallback).

        Only persisted when audit_level is 'full' (Invariant I6).
        """
        if self.level != "full":
            return
        record = ExecutionRecord(
            record_id=new_id("evt"), node_id=node_id,
            invocation_ts=utcnow(), operation=event_type,
            status="event", context=detail or {},
            checksum_algorithm="sha256")
        record.input_hash = ""
        record.output_checksum = ""
        self.append(record)

    # ── Reading / verification ───────────────────────────────────────────

    def read(self, limit: int = 50, node_id: str = "") -> list[dict]:
        """Read records (most recent first), optionally filtered by node."""
        if not self._path or not self._path.exists():
            return []
        records: list[dict] = []
        try:
            with self._path.open("r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if node_id and rec.get("node_id") != node_id:
                        continue
                    records.append(rec)
        except OSError:
            return []
        return records[-limit:][::-1]

    def verify(self) -> tuple[bool, str]:
        """Validate the hash chain (Axiom X3 / I6). Returns (ok, detail)."""
        if not self._path or not self._path.exists():
            return True, "empty"
        prev = ""
        count = 0
        try:
            with self._path.open("r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError as e:
                        return False, f"corrupt line: {e}"
                    rec_hash = rec.get("record_hash", "")
                    chain = rec.get("previous_record_hash", "")
                    if chain != prev:
                        return False, (f"chain break at record "
                                       f"{rec.get('record_id', '?')}: "
                                       f"prev={chain!r} expected={prev!r}")
                    data = {k: v for k, v in rec.items()
                            if k not in ("previous_record_hash", "record_hash")}
                    expected = chain_hash(
                        json.dumps(data, sort_keys=True, default=str),
                        prev, rec.get("checksum_algorithm", "sha256"))
                    if expected != rec_hash:
                        return False, (f"hash mismatch at record "
                                       f"{rec.get('record_id', '?')}")
                    prev = rec_hash
                    count += 1
        except OSError as e:
            return False, str(e)
        return True, f"{count} records verified"


class AuditCursor:
    """Ξ.ρ state — per-executor audit cursor (Σ_Ξ = {..., audit_cursor}).

    Tracks the last hash this executor observed so that a node can
    assert its own view of the chain (§7.3.1, Theorem 1 — this state is
    disjoint from Σ_Ω).
    """

    def __init__(self) -> None:
        self.last_hash = ""

    def observe(self, record_hash: str) -> None:
        self.last_hash = record_hash
