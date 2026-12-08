"""Bounded quota observations and conservative reservations; unknown quota stays unknown."""

import math
import re
import time
from collections.abc import Mapping
from datetime import UTC
from email.utils import parsedate_to_datetime
from typing import Any

from app.providers.state import ModelLimits


def rate_limit_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {
        key.lower(): value
        for key, value in headers.items()
        if key.lower().startswith(("x-ratelimit-", "ratelimit-")) or key.lower() == "retry-after"
    }


def reset_seconds(value: str, now: float) -> float | None:
    try:
        number = float(value)
        if not math.isfinite(number) or number < 0:
            return None
        return max(0, number - now) if number > 1_000_000_000 else number
    except ValueError:
        pass
    pieces = re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h|d)", value)
    if pieces and "".join(number + unit for number, unit in pieces) == value:
        units = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400}
        return sum(float(number) * units[unit] for number, unit in pieces)
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return max(0, parsed.timestamp() - now)
    except (ValueError, TypeError, OverflowError):
        return None


class QuotaTracker:
    def __init__(self, max_samples: int) -> None:
        self.max_samples = max_samples
        self.events: list[dict[str, Any]] = []
        self.day_buckets: dict[str, int] = {}
        self.observed: dict[str, dict[str, float | None]] = {}
        self.retry_until = 0.0

    def prune(self, now: float) -> None:
        self.events = [item for item in self.events if now - item["ts"] < 60]
        # Retain 25 hours of hourly buckets: conservatively cover any trailing 24-hour period.
        self.day_buckets = {
            key: count for key, count in self.day_buckets.items() if int(key) * 3600 >= now - 90000
        }
        self.observed = {
            key: value
            for key, value in self.observed.items()
            if value["expires_at"] is not None and value["expires_at"] > now
        }

    def reason(
        self, limits: ModelLimits, estimated_tokens: int, now: float | None = None
    ) -> str | None:
        now = time.time() if now is None else now
        self.prune(now)
        if self.retry_until > now:
            return "retry_after"
        if len(self.events) >= self.max_samples:
            return "observation_capacity"
        if limits.rpm and len(self.events) >= limits.rpm:
            return "requests_per_minute"
        if (
            limits.tpm
            and sum(item["reserved_tokens"] for item in self.events) + estimated_tokens > limits.tpm
        ):
            return "tokens_per_minute"
        if limits.rpd and sum(self.day_buckets.values()) >= limits.rpd:
            return "requests_per_day"
        pending = [item for item in self.events if item["pending"]]
        for resource, observation in self.observed.items():
            remaining = observation.get("remaining")
            required = (
                1 + len(pending)
                if resource == "requests"
                else estimated_tokens + sum(item["reserved_tokens"] for item in pending)
            )
            if remaining is not None and remaining < required:
                return "provider_reported_" + resource
        return None

    def reserve(self, identifier: str, estimated_tokens: int) -> None:
        now = time.time()
        self.prune(now)
        self.events.append(
            {
                "id": identifier,
                "ts": now,
                "reserved_tokens": estimated_tokens,
                "tokens": None,
                "pending": True,
            }
        )
        bucket = str(int(now // 3600))
        self.day_buckets[bucket] = self.day_buckets.get(bucket, 0) + 1
        # Consume the latest server observation locally as well, avoiding sequential reuse.
        for resource, observation in self.observed.items():
            if observation["remaining"] is not None:
                observation["remaining"] = max(
                    0,
                    observation["remaining"] - (1 if resource == "requests" else estimated_tokens),
                )

    def complete(self, identifier: str, tokens: int | None, headers: dict[str, str]) -> None:
        for item in self.events:
            if item["id"] == identifier:
                item["pending"] = False
                item["tokens"] = tokens
                if tokens is not None:
                    item["reserved_tokens"] = tokens
        self.observe(headers)

    def observe(self, headers: dict[str, str]) -> None:
        now = time.time()
        normalized = {key.lower(): value for key, value in headers.items()}
        if "retry-after" in normalized:
            duration = reset_seconds(normalized["retry-after"], now)
            if duration is not None:
                self.retry_until = max(self.retry_until, now + duration)
        for resource in ("requests", "tokens"):
            prefix = "x-ratelimit-"
            try:
                remaining = float(normalized[prefix + "remaining-" + resource])
                limit_value = normalized.get(prefix + "limit-" + resource)
                limit = float(limit_value) if limit_value is not None else None
                reset = normalized.get(prefix + "reset-" + resource)
                duration = reset_seconds(reset, now) if reset else None
                if (
                    remaining < 0
                    or not math.isfinite(remaining)
                    or (limit is not None and (limit <= 0 or not math.isfinite(limit)))
                ):
                    continue
                # Without a reset horizon there is no safe basis to keep a quota gauge live.
                if duration is not None:
                    self.observed[resource] = {
                        "remaining": remaining,
                        "limit": limit,
                        "expires_at": now + duration,
                    }
            except (KeyError, ValueError):
                continue

    def snapshot(self) -> dict[str, Any]:
        now = time.time()
        self.prune(now)
        fractions = [
            value["remaining"] / value["limit"]
            for value in self.observed.values()
            if value["remaining"] is not None and value["limit"]
        ]
        fraction = min(fractions) if fractions else None
        forecasts = []
        if len(self.events) >= 2:
            elapsed = self.events[-1]["ts"] - self.events[0]["ts"]
            if elapsed > 0:
                observation = self.observed.get("requests", {})
                remaining = observation.get("remaining")
                if remaining is not None:
                    forecasts.append(remaining / ((len(self.events) - 1) / elapsed))
        return {
            "remaining_fraction": min(1, fraction) if fraction is not None else None,
            "reason": None if fraction is not None else "provider_quota_not_reported_or_expired",
            "observed": self.observed,
            "requests_last_minute": len(self.events),
            "forecast_exhaustion_s": min(forecasts) if forecasts else None,
            "forecast_reason": None if forecasts else "insufficient_quota_or_request_history",
            "measured_tokens_last_minute": sum(
                item["tokens"] for item in self.events if item["tokens"] is not None
            ),
            "unknown_usage_requests": sum(item["tokens"] is None for item in self.events),
            "retry_after_seconds": max(0, self.retry_until - now),
        }

    def dump(self) -> dict[str, Any]:
        self.prune(time.time())
        return {
            "events": self.events,
            "day_buckets": self.day_buckets,
            "observed": self.observed,
            "retry_until": self.retry_until,
        }

    def restore(self, state: dict[str, Any]) -> None:
        self.events = state.get("events", [])[-self.max_samples :]
        self.day_buckets = state.get("day_buckets", {})
        self.observed = state.get("observed", {})
        self.retry_until = state.get("retry_until", 0)
        # Interrupted requests remain conservatively reserved until the window expires.
        for item in self.events:
            item["pending"] = False
        self.prune(time.time())
