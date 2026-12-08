"""One latest rating per tenant, trace, and API key; comments stay tenant scoped."""

from typing import Any

from app.db.client import Database
from app.utils.time import utcnow


class FeedbackRepository:
    def __init__(self, db: Database) -> None:
        self.collection = db["feedback"]

    async def upsert(
        self,
        tenant_id: str,
        trace_id: str,
        api_key_id: str,
        rating: int,
        comment: str | None,
    ) -> None:
        await self.collection.update_one(
            {"tenant_id": tenant_id, "trace_id": trace_id, "api_key_id": api_key_id},
            {
                "$set": {"rating": rating, "comment": comment, "updated_at": utcnow()},
                "$setOnInsert": {"created_at": utcnow()},
            },
            upsert=True,
        )

    async def aggregate_rating(self, tenant_id: str, trace_id: str) -> float | None:
        cursor = await self.collection.aggregate(
            [
                {"$match": {"tenant_id": tenant_id, "trace_id": trace_id}},
                {"$group": {"_id": None, "rating": {"$avg": "$rating"}}},
            ]
        )
        rows: list[dict[str, Any]] = [row async for row in cursor]
        return float(rows[0]["rating"]) if rows else None
