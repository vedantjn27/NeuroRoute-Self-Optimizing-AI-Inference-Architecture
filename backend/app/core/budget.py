"""Atomic request-local reservations across parallel nodes; estimates stay labelled."""

import asyncio
import math
import time
from typing import Any

from app.core.policy import OrchestrationSettings, ResolvedPolicy


class BudgetExceeded(Exception):
    pass


class Budget:
    def __init__(self, policy: ResolvedPolicy, settings: OrchestrationSettings) -> None:
        self.policy = policy
        self.settings = settings
        self.started = time.perf_counter()
        self.tokens_reserved = 0
        self.cost_reserved = 0.0
        self.unknown_cost_attempts = 0
        self.lock = asyncio.Lock()

    def remaining_ms(self) -> float:
        return max(0.0, self.policy.max_latency_ms - (time.perf_counter() - self.started) * 1000)

    def estimate(
        self, messages: list[dict[str, Any]], output_tokens: int, model: dict[str, Any]
    ) -> tuple[int, float | None]:
        import json

        input_tokens = math.ceil(
            len(json.dumps(messages)) / self.settings.cold_input_characters_per_token
        )
        pin, pout = model.get("price_in_per_mtok"), model.get("price_out_per_mtok")
        cost = None
        if pin is not None and pout is not None and model.get("price_source"):
            cost = (input_tokens * pin + output_tokens * pout) / 1_000_000
        return input_tokens + output_tokens, cost

    async def reserve(self, tokens: int, cost: float | None, latency_ms: float) -> None:
        async with self.lock:
            if (
                self.remaining_ms() < latency_ms
                or self.tokens_reserved + tokens > self.policy.max_total_tokens
                or (
                    self.policy.max_cost_usd_eq is not None
                    and (cost is None or self.cost_reserved + cost > self.policy.max_cost_usd_eq)
                )
            ):
                raise BudgetExceeded("insufficient_budget_or_unknown_reference_price")
            self.tokens_reserved += tokens
            if cost is None:
                self.unknown_cost_attempts += 1
            else:
                self.cost_reserved += cost

    async def settle(
        self,
        reserved_tokens: int,
        reserved_cost: float | None,
        actual_tokens: int | None,
        actual_cost: float | None,
    ) -> None:
        async with self.lock:
            # Unknown usage keeps the reservation, never refunds an unobserved request.
            if actual_tokens is not None:
                self.tokens_reserved += actual_tokens - reserved_tokens
            if actual_cost is not None and reserved_cost is not None:
                self.cost_reserved += actual_cost - reserved_cost

    def snapshot(self) -> dict[str, Any]:
        return {
            "allotted": {
                "latency_ms": self.policy.max_latency_ms,
                "tokens": self.policy.max_total_tokens,
                "cost_usd_eq": self.policy.max_cost_usd_eq,
            },
            "reserved_or_measured": {
                "tokens": self.tokens_reserved,
                "cost_usd_eq": None if self.unknown_cost_attempts else self.cost_reserved,
                "known_cost_usd_eq": self.cost_reserved,
                "unknown_cost_attempts": self.unknown_cost_attempts,
            },
            "reservation_basis": "character_token_prior_replaced_by_reported_usage",
            "remaining_latency_ms": self.remaining_ms(),
        }
