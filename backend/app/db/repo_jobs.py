"""Mongo leases make ingestion restartable without local files."""

from datetime import timedelta
from typing import Any

from pymongo import ReturnDocument

from app.db.client import Database
from app.utils.ids import new_id
from app.utils.time import utcnow


class JobRepository:
    def __init__(self, db: Database) -> None:
        self.collection = db["jobs"]

    async def create(self, owner: str, doc_id: str) -> dict[str, Any]:
        row = {
            "job_id": new_id(),
            "tenant_id": owner,
            "doc_id": doc_id,
            "type": "kb_ingest",
            "status": "queued",
            "attempts": 0,
            "created_at": utcnow(),
            "updated_at": utcnow(),
            "progress": 0,
            "total_chunks": None,
        }
        await self.collection.insert_one(row)
        return self.public(row)

    async def create_calibration(self, owner: str) -> dict[str, Any]:
        existing = await self.collection.find_one(
            {"type": "calibration_retrain", "status": {"$in": ["queued", "running"]}}
        )
        if existing:
            if existing["tenant_id"] != owner:
                raise RuntimeError("calibration_retrain_in_progress")
            return self.public(existing)
        row = {
            "job_id": new_id(),
            "tenant_id": owner,
            "type": "calibration_retrain",
            "status": "queued",
            "attempts": 0,
            "created_at": utcnow(),
            "updated_at": utcnow(),
        }
        await self.collection.insert_one(row)
        return self.public(row)

    async def lease_calibration(self, seconds: int) -> dict[str, Any] | None:
        now = utcnow()
        return await self.collection.find_one_and_update(
            {
                "type": "calibration_retrain",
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
                    "updated_at": now,
                },
                "$inc": {"attempts": 1},
            },
            sort=[("created_at", 1)],
            return_document=ReturnDocument.AFTER,
        )

    async def finish_calibration(self, row: dict[str, Any], outcome: dict[str, Any]) -> None:
        await self.collection.update_one(
            {"job_id": row["job_id"], "lease_id": row["lease_id"], "status": "running"},
            {
                "$set": {
                    "status": outcome["status"],
                    "result": outcome,
                    "updated_at": utcnow(),
                },
                "$unset": {"locked_until": "", "lease_id": ""},
            },
        )

    @staticmethod
    def public(row: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in row.items() if k not in {"_id", "lease_id", "error_detail"}}

    async def get(self, owner: str, job_id: str) -> dict[str, Any] | None:
        row = await self.collection.find_one({"tenant_id": owner, "job_id": job_id})
        return self.public(row) if row else None

    async def lease(self, seconds: int) -> dict[str, Any] | None:
        now = utcnow()
        row = await self.collection.find_one_and_update(
            {
                "type": "kb_ingest",
                "$or": [{"status": "queued"}, {"status": "running", "locked_until": {"$lt": now}}],
            },
            {
                "$set": {
                    "status": "running",
                    "locked_until": now + timedelta(seconds=seconds),
                    "lease_id": new_id(),
                    "updated_at": now,
                },
                "$inc": {"attempts": 1},
            },
            sort=[("created_at", 1)],
            return_document=ReturnDocument.AFTER,
        )
        return row

    async def advance(
        self,
        row: dict[str, Any],
        progress: int,
        lease_seconds: int,
        total_chunks: int | None = None,
    ) -> bool:
        fields: dict[str, Any] = {
            "progress": progress,
            "updated_at": utcnow(),
            "locked_until": utcnow() + timedelta(seconds=lease_seconds),
        }
        if total_chunks is not None:
            fields["total_chunks"] = total_chunks
        result = await self.collection.update_one(
            {"job_id": row["job_id"], "lease_id": row["lease_id"], "status": "running"},
            {"$set": fields},
        )
        return result.matched_count == 1

    async def finish(self, row: dict[str, Any], status: str, reason: str | None = None) -> bool:
        result = await self.collection.update_one(
            {"job_id": row["job_id"], "lease_id": row["lease_id"], "status": "running"},
            {
                "$set": {"status": status, "reason": reason, "updated_at": utcnow()},
                "$unset": {"locked_until": "", "lease_id": ""},
            },
        )
        return result.matched_count == 1

    async def cancel_document(self, owner: str, doc_id: str) -> None:
        await self.collection.update_many(
            {"tenant_id": owner, "doc_id": doc_id, "status": {"$in": ["queued", "running"]}},
            {
                "$set": {
                    "status": "cancelled",
                    "reason": "document_deleted",
                    "updated_at": utcnow(),
                },
                "$unset": {"locked_until": "", "lease_id": ""},
            },
        )
