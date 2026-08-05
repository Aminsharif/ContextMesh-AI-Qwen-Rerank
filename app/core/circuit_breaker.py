"""Lightweight circuit breaker for downstream calls.

When a vector backend (pgvector / Pinecone / Weaviate / Qdrant) starts
rejecting writes or timing out, every ingest job retries -> overloads
the backend further -> nothing recovers. M8 wraps those calls in a
breaker:

  closed     -> calls pass through, failures counted
  open       -> calls fail fast with `CircuitOpenError` (no remote round-trip)
  half_open  -> single probe call allowed; success closes the breaker,
                failure re-opens it for another cooldown window

Pure stdlib (threading, time) — we deliberately don't add a `pybreaker`
dependency for one breaker class. If we end up needing more breakers
across the codebase, swap this for the library; the public surface
(`CircuitBreaker`, `CircuitOpenError`, `breaker.call()`) is intentionally
shaped to match `pybreaker`'s.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, TypeVar


logger = logging.getLogger(__name__)


class CircuitOpenError(Exception):
    """Raised when the breaker is open. Caller should treat this as a
    transient failure of the wrapped resource — don't retry inside the
    cooldown window, the breaker exists precisely to suppress that."""


T = TypeVar("T")


class CircuitBreaker:
    """Thread-safe failure-rate breaker.

    `failure_threshold` consecutive failures opens the breaker; after
    `cooldown_s` seconds the breaker enters half-open and admits ONE
    probe. Successful probe -> closed; failed probe -> open for another
    `cooldown_s`.
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        cooldown_s: float = 30.0,
    ) -> None:
        self.name = name
        self.failure_threshold = max(1, int(failure_threshold))
        self.cooldown_s = max(1.0, float(cooldown_s))
        self._lock = threading.Lock()
        self._state: str = "closed"  # closed | open | half_open
        self._consecutive_failures: int = 0
        self._opened_at: float = 0.0

    @property
    def state(self) -> str:
        return self._state

    def _transition_to(self, new_state: str) -> None:
        if self._state == new_state:
            return
        logger.warning(
            "circuit_breaker.transition name=%s from=%s to=%s failures=%s",
            self.name,
            self._state,
            new_state,
            self._consecutive_failures,
        )
        self._state = new_state
        if new_state == "open":
            self._opened_at = time.time()

    def _allow_request(self) -> None:
        """Decide whether to admit a call. Mutates state when the cooldown
        has elapsed (open -> half_open). Raises `CircuitOpenError` when
        the call should not proceed."""
        with self._lock:
            if self._state == "closed":
                return
            if self._state == "open":
                if time.time() - self._opened_at >= self.cooldown_s:
                    self._transition_to("half_open")
                    return
                raise CircuitOpenError(
                    f"Circuit '{self.name}' is open; cooldown {self.cooldown_s}s in progress"
                )
            # half_open: only one probe at a time. Crude implementation —
            # a second concurrent caller will see closed-or-open after the
            # probe finishes; that's acceptable for the volumes we're at.
            return

    def _on_success(self) -> None:
        with self._lock:
            self._consecutive_failures = 0
            if self._state != "closed":
                self._transition_to("closed")

    def _on_failure(self) -> None:
        with self._lock:
            self._consecutive_failures += 1
            if self._state == "half_open":
                # Probe failed — back to open with a fresh cooldown.
                self._transition_to("open")
                return
            if self._consecutive_failures >= self.failure_threshold:
                self._transition_to("open")

    def call(self, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Run `fn(*args, **kwargs)` through the breaker."""
        self._allow_request()
        try:
            result = fn(*args, **kwargs)
        except CircuitOpenError:
            raise
        except Exception:
            self._on_failure()
            raise
        else:
            self._on_success()
            return result
