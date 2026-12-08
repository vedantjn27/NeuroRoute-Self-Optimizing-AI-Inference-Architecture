"""Tenant-filtered measured query difficulty memory on Atlas vectors."""

from datetime import timedelta
from typing import Any

from app.db.client import Database
from app.utils.time import utcnow


class QueryMemoryRepository:
    def __init__(self, db: Database) -> None:
        self.collection = db["query_memory"]

    async def neighbors(
        self,
        tenant_id: str,
        embedding_model: str,
        vector: list[float],
        index: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        cursor = await self.collection.aggregate(
            [
                {
                    "$vectorSearch": {
                        "index": index,
                        "path": "query_embedding",
                        "queryVector": vector,
                        "numCandidates": max(limit, limit * 10),
                        "limit": limit,
                        "filter": {"tenant_id": tenant_id, "embedding_model": embedding_model},
                    }
                },
                {
                    "$project": {
                        "_id": 0,
                        "query_embedding": 0,
                        "score": {"$meta": "vectorSearchScore"},
                    }
                },
            ]
        )
        return [row async for row in cursor]

    async def save(
        self,
        tenant_id: str,
        query_hash: str,
        embedding_model: str,
        vector: list[float],
        difficulty: float,
        trace_id: str,
        retention_seconds: int,
    ) -> None:
        now = utcnow()
        await self.collection.update_one(
            {"tenant_id": tenant_id, "query_hash": query_hash, "embedding_model": embedding_model},
            {
                "$set": {
                    "query_embedding": vector,
                    "observed_difficulty": difficulty,
                    "source_trace_id": trace_id,
                    "created_at": now,
                    "expires_at": now + timedelta(seconds=retention_seconds),
                }
            },
            upsert=True,
        )
