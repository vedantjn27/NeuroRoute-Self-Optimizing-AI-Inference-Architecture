"""Single-process circuit breaker with a single half-open probe."""

import time
from dataclasses import dataclass
from typing import Any


@dataclass
class CircuitBreaker:
    failure_threshold: int
    cooldown_seconds: float
    failures: int = 0
    opened_at: float | None = None
    probe_inflight: bool = False

    def __post_init__(self) -> None:
        if self.failure_threshold < 1 or self.cooldown_seconds <= 0:
            raise ValueError("Circuit breaker parameters must be positive")

    def acquire(self) -> bool:
        if self.opened_at is None:
            return True
        if time.monotonic() - self.opened_at < self.cooldown_seconds or self.probe_inflight:
            return False
        self.probe_inflight = True
        return True

    def succeed(self) -> None:
        self.failures = 0
        self.opened_at = None
        self.probe_inflight = False

    def fail(self) -> None:
        self.failures += 1
        if self.probe_inflight or self.failures >= self.failure_threshold:
            self.opened_at = time.monotonic()
        self.probe_inflight = False

    def cancel_probe(self) -> None:
        self.probe_inflight = False

    def dump(self) -> dict[str, Any]:
        remaining = (
            max(0, self.cooldown_seconds - (time.monotonic() - self.opened_at))
            if self.opened_at is not None
            else None
        )
        return {
            "failures": self.failures,
            "retry_at": time.time() + remaining if remaining is not None else None,
        }

    def restore(self, state: dict[str, Any]) -> None:
        self.failures = int(state.get("failures", 0))
        retry_at = state.get("retry_at")
        if retry_at is not None:
            self.opened_at = (
                time.monotonic() - self.cooldown_seconds + max(0, retry_at - time.time())
            )
        self.probe_inflight = False

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        if time.monotonic() - self.opened_at >= self.cooldown_seconds:
            return "half_open"
        return "open"
