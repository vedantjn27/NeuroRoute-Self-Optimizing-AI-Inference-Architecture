"""Short-lived shadow input leases and idempotent paired trace outcomes."""

from datetime import timedelta
from typing import Any

from pymongo import ReturnDocument

from app.db.client import Database
from app.utils.ids import new_id
from app.utils.time import utcnow


class ShadowRepository:
    def __init__(self, db: Database) -> None:
        self.jobs = db["shadow_jobs"]
        self.traces = db["traces"]

    async def record_interactive(self, tenant_id: str, trace_id: str, outcome: dict[str, Any]) -> None:
        """Attach a completed user-requested pair without retaining duplicate answers."""
        recorded = {
            **outcome,
            "adaptive": {key: value for key, value in (outcome.get("adaptive") or {}).items() if key != "answer"},
            "baseline": {key: value for key, value in (outcome.get("baseline") or {}).items() if key != "answer"},
            "completed_at": utcnow(),
            "source": "interactive_comparison",
        }
        await self.traces.update_one(
            {"tenant_id": tenant_id, "trace_id": trace_id, "kind": "inference"},
            {"$set": {"shadow": recorded}},
        )

    async def enqueue(
        self,
        trace: dict[str, Any],
        text: str,
        max_tokens: int,
        temperature: float | None,
        answer_node: dict[str, Any],
        retention_seconds: int,
    ) -> None:
        now = utcnow()
        await self.jobs.update_one(
            {"tenant_id": trace["tenant_id"], "trace_id": trace["trace_id"]},
            {
                "$setOnInsert": {
                    "tenant_id": trace["tenant_id"],
                    "trace_id": trace["trace_id"],
                    "status": "queued",
                    "attempts": 0,
                    "created_at": now,
                    "expires_at": now + timedelta(seconds=retention_seconds),
                    "text": text,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                    "adaptive_answer": trace["output"]["text"],
                    "adaptive_provider": answer_node["provider"],
                    "adaptive_model": answer_node["model_id"],
                    "adaptive_latency_ms": trace["totals"]["latency_ms"],
                    "adaptive_tokens_in": trace["totals"]["tokens_in"],
                    "adaptive_tokens_out": trace["totals"]["tokens_out"],
                    "adaptive_cost_usd_eq": trace["totals"]["cost_usd_eq"],
                }
            },
            upsert=True,
        )

    async def lease(self, seconds: int, max_attempts: int) -> dict[str, Any] | None:
        now = utcnow()
        return await self.jobs.find_one_and_update(
            {
                "expires_at": {"$gt": now},
                "$or": [
                    {
                        "status": "queued",
                        "attempts": {"$lt": max_attempts},
                        "$or": [
                            {"next_attempt_at": {"$exists": False}},
                            {"next_attempt_at": {"$lte": now}},
                        ],
                    },
                    {
                        "status": "running",
                        "attempts": {"$lt": max_attempts},
                        "locked_until": {"$lt": now},
                    },
                    {"status": "persisting", "locked_until": {"$lt": now}},
                ],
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

    async def lease_trace(
        self, tenant_id: str, trace_id: str, seconds: int
    ) -> dict[str, Any] | None:
        """Claim exactly one queued diagnostic pair without touching other tenants' jobs."""
        now = utcnow()
        return await self.jobs.find_one_and_update(
            {
                "tenant_id": tenant_id,
                "trace_id": trace_id,
                "status": "queued",
                "expires_at": {"$gt": now},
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
            return_document=ReturnDocument.AFTER,
        )

    async def finish(self, row: dict[str, Any], outcome: dict[str, Any]) -> bool:
        status = outcome["status"]
        now = utcnow()
        if status == "paused":
            result = await self.jobs.update_one(
                {"_id": row["_id"], "lease_id": row["lease_id"], "status": "running"},
                {
                    "$set": {
                        "status": "queued",
                        "reason": outcome["reason"],
                        "next_attempt_at": now + timedelta(minutes=5),
                        "updated_at": now,
                    },
                    "$inc": {"attempts": -1},
                    "$unset": {"lease_id": "", "locked_until": ""},
                },
            )
            return result.matched_count == 1
        result = await self.jobs.update_one(
            {"_id": row["_id"], "lease_id": row["lease_id"], "status": "running"},
            {"$set": {"status": "persisting", "outcome": outcome, "updated_at": now}},
        )
        if result.matched_count != 1:
            return False
        await self.traces.update_one(
            {
                "tenant_id": row["tenant_id"],
                "trace_id": row["trace_id"],
                "kind": "inference",
                "shadow": {"$exists": False},
            },
            {"$set": {"shadow": {**outcome, "job_id": str(row["_id"]), "completed_at": now}}},
        )
        await self.jobs.update_one(
            {"_id": row["_id"], "lease_id": row["lease_id"], "status": "persisting"},
            {
                "$set": {
                    "status": "done" if status == "judged" else status,
                    "reason": outcome.get("reason"),
                    "updated_at": now,
                },
                "$unset": {
                    "text": "",
                    "adaptive_answer": "",
                    "outcome": "",
                    "lease_id": "",
                    "locked_until": "",
                },
            },
        )
        return True
