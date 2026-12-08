"""Quota windows and persistence must never invent a remaining allowance."""

from app.providers.circuit_breaker import CircuitBreaker
from app.providers.quota import QuotaTracker, reset_seconds
from app.providers.state import ModelLimits


def test_quota_unknown_and_persisted_reservations(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.providers.quota.time.time", lambda: now[0])
    tracker = QuotaTracker(10)
    assert tracker.snapshot()["remaining_fraction"] is None
    tracker.reserve("one", 8)
    assert tracker.reason(ModelLimits(tpm=10), 3) == "tokens_per_minute"
    restored = QuotaTracker(10)
    restored.restore(tracker.dump())
    assert restored.reason(ModelLimits(rpm=1), 1) == "requests_per_minute"
    restored.complete("one", 2, {})
    assert restored.reason(ModelLimits(tpm=10), 3) is None
    now[0] += 61
    assert restored.reason(ModelLimits(rpm=1), 1) is None
    assert restored.reason(ModelLimits(rpd=1), 1) == "requests_per_day"


def test_quota_header_expiry_and_retry_after(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.providers.quota.time.time", lambda: now[0])
    tracker = QuotaTracker(10)
    tracker.observe(
        {
            "x-ratelimit-limit-tokens": "100",
            "x-ratelimit-remaining-tokens": "20",
            "x-ratelimit-reset-tokens": "2m",
            "retry-after": "10",
        }
    )
    assert tracker.snapshot()["remaining_fraction"] == 0.2
    assert tracker.reason(ModelLimits(), 1) == "retry_after"
    now[0] += 11
    assert tracker.reason(ModelLimits(), 30) == "provider_reported_tokens"
    now[0] += 120
    assert tracker.snapshot()["remaining_fraction"] is None


def test_unknown_reset_and_invalid_header_do_not_create_metrics():
    tracker = QuotaTracker(10)
    tracker.observe({"x-ratelimit-remaining-tokens": "10", "x-ratelimit-limit-tokens": "100"})
    assert tracker.snapshot()["remaining_fraction"] is None
    tracker.observe(
        {
            "x-ratelimit-remaining-tokens": "NaN",
            "x-ratelimit-limit-tokens": "100",
            "x-ratelimit-reset-tokens": "10s",
        }
    )
    assert tracker.snapshot()["remaining_fraction"] is None
    assert reset_seconds("1m2.5s", 1000) == 62.5


def test_restart_preserves_circuit_cooldown(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("app.providers.circuit_breaker.time.monotonic", lambda: now[0])
    monkeypatch.setattr("app.providers.circuit_breaker.time.time", lambda: now[0] + 1000)
    breaker = CircuitBreaker(1, 10)
    breaker.fail()
    restored = CircuitBreaker(1, 10)
    restored.restore(breaker.dump())
    assert not restored.acquire()
    now[0] += 11
    assert restored.acquire()
    assert not restored.acquire()
