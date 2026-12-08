"""Tenant-scoped, idempotent observations of measured escalation gains."""

from typing import Any

from app.db.client import Database
from app.utils.time import utcnow


class OutcomeRepository:
    def __init__(self, db: Database) -> None:
        self.collection = db["outcomes"]

    async def expected(
        self, tenant_id: str, action: str, bucket: str, window: int
    ) -> dict[str, Any]:
        cursor = (
            self.collection.find(
                {
                    "tenant_id": tenant_id,
                    "kind": "escalation",
                    "action": action,
                    "context_bucket": bucket,
                },
                {"_id": 0, "realized_gain": 1, "cost_usd_eq": 1},
            )
            .sort("created_at", -1)
            .limit(window)
        )
        rows = [row async for row in cursor]
        gains = [
            row["realized_gain"]
            for row in rows
            if isinstance(row.get("realized_gain"), (int, float))
        ]
        costs = [
            row["cost_usd_eq"] for row in rows if isinstance(row.get("cost_usd_eq"), (int, float))
        ]
        return {
            "gain": sum(gains) / len(gains) if gains else None,
            "cost_usd_eq": sum(costs) / len(costs) if costs else None,
            "sample_size": len(gains),
        }

    async def record_escalation(
        self,
        tenant_id: str,
        trace_id: str,
        action: str,
        bucket: str,
        realized_gain: float | None,
        cost_usd_eq: float | None,
    ) -> None:
        await self.collection.update_one(
            {"tenant_id": tenant_id, "trace_id": trace_id, "kind": "escalation", "action": action},
            {
                "$setOnInsert": {
                    "tenant_id": tenant_id,
                    "trace_id": trace_id,
                    "kind": "escalation",
                    "action": action,
                    "context_bucket": bucket,
                    "realized_gain": realized_gain,
                    "cost_usd_eq": cost_usd_eq,
                    "created_at": utcnow(),
                }
            },
            upsert=True,
        )
