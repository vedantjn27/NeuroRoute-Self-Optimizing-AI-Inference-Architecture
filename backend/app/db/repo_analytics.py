"""Bounded tenant-scoped reads for operational analytics."""

from datetime import datetime
from typing import Any

from app.db.client import Database


class AnalyticsRepository:
    def __init__(self, db: Database) -> None:
        self.traces = db["traces"]
        self.outcomes = db["outcomes"]
        self.bandit_state = db["bandit_state"]
        self.feedback = db["feedback"]
        self.shadow_jobs = db["shadow_jobs"]

    async def traces_since(
        self, tenant_id: str, since: datetime, cap: int
    ) -> tuple[list[dict[str, Any]], bool]:
        cursor = (
            self.traces.find(
                {
                    "tenant_id": tenant_id,
                    "kind": "inference",
                    "created_at": {"$gte": since},
                    "status": {"$ne": "running"},
                    "chaos": {"$ne": True},
                },
                {
                    "_id": 0,
                    "trace_id": 1,
                    "created_at": 1,
                    "status": 1,
                    "policy.mode": 1,
                    "request_label": 1,
                    "input.text_preview": 1,
                    "input.modalities": 1,
                    "totals": 1,
                    "escalations.chosen_action": 1,
                    "confidence.score": 1,
                    "confidence.calibrated": 1,
                    "confidence.calibrator_version": 1,
                    "nodes.provider": 1,
                    "nodes.model_id": 1,
                    "nodes.status": 1,
                    "nodes.latency_ms": 1,
                    "nodes.tokens_in": 1,
                    "nodes.tokens_out": 1,
                    "plan_versions.nodes.node_id": 1,
                    "plan_versions.nodes.type": 1,
                    "plan_versions.nodes.dependencies": 1,
                    "shadow": 1,
                },
            )
            .sort("created_at", -1)
            .limit(cap + 1)
        )
        rows = [row async for row in cursor]
        return rows[:cap], len(rows) > cap

    async def bandit_since(
        self, tenant_id: str, since: datetime, cap: int
    ) -> tuple[list[dict[str, Any]], bool]:
        cursor = (
            self.outcomes.find(
                {"tenant_id": tenant_id, "kind": "bandit", "created_at": {"$gte": since}},
                {"_id": 0, "context_vector": 0},
            )
            .sort("created_at", -1)
            .limit(cap + 1)
        )
        rows = [row async for row in cursor]
        return rows[:cap], len(rows) > cap

    async def ratings(self, tenant_id: str, trace_ids: list[str]) -> dict[str, float]:
        if not trace_ids:
            return {}
        pipeline = [
            {"$match": {"tenant_id": tenant_id, "trace_id": {"$in": trace_ids}}},
            {"$group": {"_id": "$trace_id", "rating": {"$avg": "$rating"}}},
        ]
        return {
            row["_id"]: float(row["rating"])
            async for row in await self.feedback.aggregate(pipeline)
        }

    async def shadow_counts(self, tenant_id: str, since: datetime) -> dict[str, int]:
        cursor = await self.shadow_jobs.aggregate(
            [
                {"$match": {"tenant_id": tenant_id, "created_at": {"$gte": since}}},
                {"$group": {"_id": "$status", "count": {"$sum": 1}}},
            ]
        )
        return {str(row["_id"]): int(row["count"]) async for row in cursor}

    async def arm_rewards(self, tenant_id: str, arm_ids: list[str]) -> dict[str, float | None]:
        if not arm_ids:
            return {}
        cursor = self.bandit_state.find(
            {"tenant_id": tenant_id, "arm_id": {"$in": arm_ids}},
            {"_id": 0, "arm_id": 1, "mean_reward": 1},
        )
        return {row["arm_id"]: row.get("mean_reward") async for row in cursor}
