"""Durable, bounded trace-mirror delivery state."""

from datetime import timedelta
from typing import Any

from pymongo import ReturnDocument

from app.db.client import Database
from app.utils.ids import new_id
from app.utils.time import utcnow


class TelemetryRepository:
    def __init__(self, db: Database) -> None:
        self.jobs = db["telemetry_jobs"]

    async def enqueue(self, trace_id: str, tenant_id: str, retention_seconds: int) -> None:
        now = utcnow()
        await self.jobs.update_one(
            {"trace_id": trace_id},
            {
                "$setOnInsert": {
                    "trace_id": trace_id,
                    "tenant_id": tenant_id,
                    "status": "queued",
                    "attempts": 0,
                    "next_attempt_at": now,
                    "created_at": now,
                    "expires_at": now + timedelta(seconds=retention_seconds),
                }
            },
            upsert=True,
        )

    async def lease(self, seconds: int, max_attempts: int) -> dict[str, Any] | None:
        now = utcnow()
        return await self.jobs.find_one_and_update(
            {
                "attempts": {"$lt": max_attempts},
                "next_attempt_at": {"$lte": now},
                "$or": [
                    {"status": "queued"},
                    {"status": "running", "locked_until": {"$lt": now}},
                ],
            },
            {
                "$set": {
                    "status": "running",
                    "lease_id": new_id(),
                    "locked_until": now + timedelta(seconds=seconds),
                },
                "$inc": {"attempts": 1},
            },
            sort=[("created_at", 1)],
            return_document=ReturnDocument.AFTER,
        )

    async def finish(self, row: dict[str, Any], status: str, reason: str | None = None) -> None:
        now = utcnow()
        retry_delay = min(300, 2 ** min(row["attempts"], 8))
        await self.jobs.update_one(
            {"trace_id": row["trace_id"], "lease_id": row["lease_id"], "status": "running"},
            {
                "$set": {
                    "status": status,
                    "reason": reason,
                    "next_attempt_at": now + timedelta(seconds=retry_delay),
                    "updated_at": now,
                },
                "$unset": {"lease_id": "", "locked_until": ""},
            },
        )

    async def counts(self) -> dict[str, int]:
        cursor = await self.jobs.aggregate([{"$group": {"_id": "$status", "count": {"$sum": 1}}}])
        return {str(row["_id"]): int(row["count"]) async for row in cursor}
