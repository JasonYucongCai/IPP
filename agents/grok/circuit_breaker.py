# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""
agents/grok/circuit_breaker.py — Circuit breaker (Rust port)

Port of grok-build-main/crates/common/xai-circuit-breaker/:

  Sliding-window-with-min-samples breaker:
    trip condition = error_rate >= threshold AND sample_count >= min_samples
  Protocol-agnostic outcomes; per-registry sharing.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class Outcome(Enum):
    Success = "success"
    Error = "error"
    RateLimited = "rate_limited"


class CircuitState(Enum):
    Closed = "closed"
    Open = "open"
    HalfOpen = "half_open"


class CircuitBreaker:
    """Sliding-window breaker with minimum sample counts."""

    def __init__(self, *,
                 threshold: float = 0.5,        # error rate to trip
                 min_samples: int = 10,         # min observations to trip
                 window_seconds: float = 60.0,
                 recovery_seconds: float = 30.0,
                 name: str = ""):
        self.name = name
        self.threshold = threshold
        self.min_samples = min_samples
        self.window_seconds = window_seconds
        self.recovery_seconds = recovery_seconds
        self._lock = threading.Lock()
        self._samples: list = []                # (ts, is_error)
        self._state = CircuitState.Closed
        self._opened_at: Optional[float] = None
        self._half_open_trials = 0

    # ── state ──────────────────────────────────────────────────────────

    @property
    def state(self) -> CircuitState:
        with self._lock:
            return self._resolve_state_locked()

    def _resolve_state_locked(self) -> CircuitState:
        now = time.time()
        if self._state == CircuitState.Open and self._opened_at is not None:
            if now - self._opened_at >= self.recovery_seconds:
                self._state = CircuitState.HalfOpen
                self._half_open_trials = 0
        return self._state

    def allow_request(self) -> bool:
        """True when a request may pass (closed or half-open trial)."""
        with self._lock:
            state = self._resolve_state_locked()
            if state == CircuitState.Open:
                return False
            if state == CircuitState.HalfOpen:
                if self._half_open_trials >= 2:
                    return False
                self._half_open_trials += 1
            return True

    # ── outcomes ───────────────────────────────────────────────────────

    def record(self, outcome: Outcome) -> None:
        """Record one request outcome (Outcome::Success/Error)."""
        with self._lock:
            now = time.time()
            self._samples.append((now, outcome != Outcome.Success))
            cutoff = now - self.window_seconds
            self._samples = [s for s in self._samples if s[0] >= cutoff]
            state = self._resolve_state_locked()
            if state == CircuitState.Open:
                return
            if len(self._samples) < self.min_samples:
                return
            error_rate = sum(1 for _, err in self._samples if err) \
                / len(self._samples)
            if error_rate >= self.threshold:
                self._state = CircuitState.Open
                self._opened_at = now
            elif state == CircuitState.HalfOpen and error_rate < self.threshold:
                self._state = CircuitState.Closed
                self._samples.clear()

    def reset(self) -> None:
        with self._lock:
            self._samples.clear()
            self._state = CircuitState.Closed
            self._opened_at = None
            self._half_open_trials = 0

    def stats(self) -> dict:
        with self._lock:
            errors = sum(1 for _, err in self._samples if err)
            return {
                "name": self.name,
                "state": self._state.value,
                "samples": len(self._samples),
                "error_rate": (errors / len(self._samples)
                               if self._samples else 0.0),
            }


class CircuitBreakerRegistry:
    """Named breakers shared across subsystems."""

    def __init__(self):
        self._breakers: dict = {}
        self._lock = threading.Lock()

    def get(self, name: str, **kwargs) -> CircuitBreaker:
        with self._lock:
            breaker = self._breakers.get(name)
            if breaker is None:
                breaker = CircuitBreaker(name=name, **kwargs)
                self._breakers[name] = breaker
            return breaker

    def stats(self) -> dict:
        with self._lock:
            return {name: b.stats() for name, b in self._breakers.items()}


_registry: Optional[CircuitBreakerRegistry] = None
_registry_lock = threading.Lock()


def get_breaker_registry() -> CircuitBreakerRegistry:
    global _registry
    with _registry_lock:
        if _registry is None:
            _registry = CircuitBreakerRegistry()
        return _registry
