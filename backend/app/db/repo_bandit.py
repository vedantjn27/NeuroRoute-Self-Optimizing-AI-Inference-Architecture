"""Durable LinUCB observations and derived state, scoped by tenant and arm."""

from typing import Any

from app.db.client import Database
from app.utils.time import utcnow


class BanditRepository:
    def __init__(self, db: Database) -> None:
        self.state = db["bandit_state"]
        self.outcomes = db["outcomes"]

    async def load(self, limit: int) -> list[dict[str, Any]]:
        return [
            row async for row in self.state.find({}, {"_id": 0}).sort("updated_at", -1).limit(limit)
        ]

    async def record_pull(self, document: dict[str, Any]) -> None:
        await self.outcomes.update_one(
            {
                "tenant_id": document["tenant_id"],
                "trace_id": document["trace_id"],
                "kind": "bandit",
                "action": document["action"],
            },
            {"$setOnInsert": {**document, "kind": "bandit", "created_at": utcnow()}},
            upsert=True,
        )

    async def update_feedback(
        self, tenant_id: str, trace_id: str, action: str, rating: float
    ) -> str | None:
        row = await self.outcomes.find_one_and_update(
            {"tenant_id": tenant_id, "trace_id": trace_id, "kind": "bandit", "action": action},
            {"$set": {"feedback_rating": rating, "feedback_at": utcnow()}},
            projection={"_id": 0, "arm_id": 1},
        )
        return row.get("arm_id") if row else None

    async def observations(self, tenant_id: str, arm_id: str, window: int) -> list[dict[str, Any]]:
        return [
            row
            async for row in self.outcomes.find(
                {"tenant_id": tenant_id, "kind": "bandit", "arm_id": arm_id},
                {"_id": 0},
            )
            .sort("created_at", -1)
            .limit(window)
        ]

    async def save(self, document: dict[str, Any]) -> None:
        await self.state.replace_one(
            {"arm_id": document["arm_id"], "tenant_id": document["tenant_id"]},
            {**document, "updated_at": utcnow()},
            upsert=True,
        )
