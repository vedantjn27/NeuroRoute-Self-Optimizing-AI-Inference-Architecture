"""Tenant scoped, restartable benchmark runs and idempotent item results."""

from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from pymongo import ReturnDocument

from app.db.client import Database
from app.utils.ids import new_id
from app.utils.time import utcnow


class BenchmarkRepository:
    def __init__(self, db: Database) -> None:
        self.runs = db["benchmarks"]
        self.items = db["benchmark_items"]

    async def create(
        self,
        tenant_id: str,
        key_id: str,
        source: dict[str, Any],
        items: list[dict[str, Any]],
        modes: Sequence[str],
        judge_strategy: str,
    ) -> dict[str, Any]:
        run_id = new_id()
        now = utcnow()
        rows = [
            {
                "run_id": run_id,
                "tenant_id": tenant_id,
                "item_id": f"{ordinal}:{mode}",
                "ordinal": ordinal,
                "mode": mode,
                "judge_strategy": judge_strategy,
                "status": "queued",
                **item,
            }
            for ordinal, item in enumerate(items)
            for mode in modes
        ]
        run = {
            "run_id": run_id,
            "tenant_id": tenant_id,
            "api_key_id": key_id,
            "source": source,
            "modes": modes,
            "judge_strategy": judge_strategy,
            "status": "queued",
            "created_at": now,
            "updated_at": now,
            "progress": 0,
            "total": len(rows),
            "attempts": 0,
        }
        try:
            await self.items.insert_many(rows)
            await self.runs.insert_one(run)
        except Exception:
            await self.items.delete_many({"run_id": run_id, "tenant_id": tenant_id})
            raise
        return self.public(run)

    @staticmethod
    def public(row: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in row.items() if k not in {"_id", "lease_id"}}

    async def list_owned(self, tenant_id: str, limit: int) -> list[dict[str, Any]]:
        cursor = (
            self.runs.find({"tenant_id": tenant_id}, {"_id": 0, "lease_id": 0})
            .sort("created_at", -1)
            .limit(limit)
        )
        return [row async for row in cursor]

    async def get(self, tenant_id: str, run_id: str) -> dict[str, Any] | None:
        row = await self.runs.find_one({"tenant_id": tenant_id, "run_id": run_id})
        return self.public(row) if row else None

    async def results(self, tenant_id: str, run_id: str) -> list[dict[str, Any]]:
        cursor = self.items.find(
            {"tenant_id": tenant_id, "run_id": run_id},
            {"_id": 0, "text": 0, "expected": 0},
        ).sort([("ordinal", 1), ("mode", 1)])
        return [row async for row in cursor]

    async def lease(self, seconds: int) -> dict[str, Any] | None:
        now = utcnow()
        return await self.runs.find_one_and_update(
            {
                "$or": [
                    {"status": "queued"},
                    {"status": "running", "locked_until": {"$lt": now}},
                ]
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

    async def next_item(self, row: dict[str, Any]) -> dict[str, Any] | None:
        owned = await self.runs.find_one(
            {
                "run_id": row["run_id"],
                "lease_id": row["lease_id"],
                "status": "running",
                "locked_until": {"$gt": utcnow()},
            },
            {"_id": 1},
        )
        if not owned:
            return None
        return await self.items.find_one(
            {"run_id": row["run_id"], "tenant_id": row["tenant_id"], "status": "queued"},
            sort=[("ordinal", 1), ("mode", 1)],
        )

    async def finish_item(
        self,
        run: dict[str, Any],
        item: dict[str, Any],
        outcome: dict[str, Any],
        lease_seconds: int,
    ) -> bool:
        now = utcnow()
        owned = await self.runs.find_one(
            {
                "run_id": run["run_id"],
                "lease_id": run["lease_id"],
                "status": "running",
                "locked_until": {"$gt": now},
            },
            {"_id": 1},
        )
        if not owned:
            return False
        result = await self.items.update_one(
            {"run_id": run["run_id"], "item_id": item["item_id"], "status": "queued"},
            {"$set": {"status": outcome["status"], "result": outcome, "completed_at": now}},
        )
        if result.modified_count:
            progress = await self.items.count_documents(
                {
                    "run_id": run["run_id"],
                    "status": {"$ne": "queued"},
                }
            )
            await self.runs.update_one(
                {"run_id": run["run_id"], "lease_id": run["lease_id"]},
                {
                    "$set": {
                        "progress": progress,
                        "updated_at": now,
                        "locked_until": now + timedelta(seconds=lease_seconds),
                    }
                },
            )
        return True

    async def finish(self, run: dict[str, Any]) -> None:
        await self.runs.update_one(
            {"run_id": run["run_id"], "lease_id": run["lease_id"], "status": "running"},
            {
                "$set": {"status": "completed", "updated_at": utcnow()},
                "$unset": {"lease_id": "", "locked_until": ""},
            },
        )

    async def change_state(self, tenant_id: str, run_id: str, action: str) -> dict[str, Any] | None:
        if action == "pause":
            status_filter: str | dict[str, list[str]] = {"$in": ["queued", "running"]}
            target_status = "paused"
        else:
            status_filter = "paused"
            target_status = "queued"
        now = utcnow()
        row = await self.runs.find_one_and_update(
            {"tenant_id": tenant_id, "run_id": run_id, "status": status_filter},
            {
                "$set": {"status": target_status, "updated_at": now},
                "$unset": {"lease_id": "", "locked_until": ""},
            },
            return_document=ReturnDocument.AFTER,
        )
        return self.public(row) if row else None
