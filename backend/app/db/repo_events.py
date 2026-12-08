"""Bounded execution events, separately retained and tenant scoped."""

from typing import Any

from app.db.client import Database


class EventRepository:
    def __init__(self, db: Database) -> None:
        self.collection = db["events"]

    async def append(self, event: dict[str, Any]) -> None:
        await self.collection.insert_one(dict(event))

    async def list_owned(
        self, trace_id: str, tenant_id: str, after: int, limit: int
    ) -> list[dict[str, Any]]:
        cursor = (
            self.collection.find(
                {"trace_id": trace_id, "tenant_id": tenant_id, "sequence": {"$gt": after}},
                {"_id": 0},
            )
            .sort("sequence", 1)
            .limit(limit)
        )
        return [row async for row in cursor]
