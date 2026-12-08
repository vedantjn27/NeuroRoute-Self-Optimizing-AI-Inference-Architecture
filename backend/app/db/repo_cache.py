"""Tenant and policy filtered answer cache with optional Atlas vector lookup."""

from datetime import timedelta
from typing import Any

from app.db.client import Database
from app.utils.time import utcnow


class CacheRepository:
    def __init__(self, db: Database) -> None:
        self.collection = db["semantic_cache"]

    async def exact(
        self,
        tenant_id: str,
        policy_hash: str,
        query_hash: str,
        embedding_model: str,
    ) -> dict[str, Any] | None:
        return await self.collection.find_one(
            {
                "tenant_id": tenant_id,
                "policy_hash": policy_hash,
                "query_hash": query_hash,
                "embedding_model": embedding_model,
                "expires_at": {"$gt": utcnow()},
            }
        )

    async def semantic(
        self,
        tenant_id: str,
        policy_hash: str,
        embedding_model: str,
        vector: list[float],
        index: str,
        candidates: int,
    ) -> list[dict[str, Any]]:
        cursor = await self.collection.aggregate(
            [
                {
                    "$vectorSearch": {
                        "index": index,
                        "path": "query_embedding",
                        "queryVector": vector,
                        "numCandidates": candidates,
                        "limit": min(candidates, 10),
                        "filter": {
                            "tenant_id": tenant_id,
                            "policy_hash": policy_hash,
                            "embedding_model": embedding_model,
                        },
                    }
                },
                {"$project": {"query_embedding": 0, "score": {"$meta": "vectorSearchScore"}}},
            ]
        )
        return [row async for row in cursor]

    async def save(
        self,
        tenant_id: str,
        policy_hash: str,
        query_hash: str,
        embedding_model: str,
        vector: list[float],
        answer: str,
        confidence: dict[str, Any],
        trace_id: str,
        numeric_tokens: list[str],
        retention_seconds: int,
    ) -> None:
        now = utcnow()
        await self.collection.update_one(
            {
                "tenant_id": tenant_id,
                "policy_hash": policy_hash,
                "query_hash": query_hash,
                "embedding_model": embedding_model,
            },
            {
                "$set": {
                    "query_embedding": vector,
                    "answer": answer,
                    "confidence": confidence,
                    "source_trace_id": trace_id,
                    "numeric_tokens": numeric_tokens,
                    "created_at": now,
                    "expires_at": now + timedelta(seconds=retention_seconds),
                },
                "$setOnInsert": {"hits": 0},
            },
            upsert=True,
        )

    async def hit(self, tenant_id: str, identifier: Any) -> None:
        await self.collection.update_one(
            {"_id": identifier, "tenant_id": tenant_id}, {"$inc": {"hits": 1}}
        )
