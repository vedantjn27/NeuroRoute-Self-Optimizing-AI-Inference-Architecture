"""Tenant-isolated, idempotent document and chunk persistence."""

from __future__ import annotations

import re
from typing import Any

from bson.binary import Binary
from pymongo import ReturnDocument, UpdateOne

from app.db.client import Database
from app.utils.ids import new_id
from app.utils.time import utcnow


class KnowledgeRepository:
    def __init__(self, db: Database) -> None:
        self.documents = db["kb_documents"]
        self.chunks = db["kb_chunks"]

    async def create(self, owner: str, name: str, media_type: str, data: bytes) -> dict[str, Any]:
        doc = {
            "owner": owner,
            "doc_id": new_id(),
            "name": name,
            "media_type": media_type,
            "source": Binary(data),
            "source_bytes": len(data),
            "status": "queued",
            "created_at": utcnow(),
            "updated_at": utcnow(),
            "chunk_count": 0,
        }
        await self.documents.insert_one(doc)
        return self.public(doc)

    @staticmethod
    def public(doc: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in doc.items() if k not in {"_id", "source", "error_detail"}}

    async def get(self, owner: str, doc_id: str) -> dict[str, Any] | None:
        return await self.documents.find_one({"owner": owner, "doc_id": doc_id})

    async def list_documents(self, owner: str, offset: int, limit: int) -> list[dict[str, Any]]:
        cursor = (
            self.documents.find({"owner": owner, "status": {"$ne": "deleted"}}, {"source": 0})
            .sort("created_at", -1)
            .skip(offset)
            .limit(limit)
        )
        return [self.public(doc) async for doc in cursor]

    async def has_matching_source(self, owner: str, query: str, max_query_characters: int) -> bool:
        """Cheap tenant-scoped lexical probe before deciding whether RAG is useful."""
        ignored = {
            "a",
            "an",
            "and",
            "are",
            "can",
            "could",
            "do",
            "does",
            "for",
            "from",
            "how",
            "in",
            "is",
            "it",
            "me",
            "of",
            "on",
            "or",
            "the",
            "to",
            "was",
            "were",
            "what",
            "when",
            "where",
            "which",
            "who",
            "why",
            "with",
            "you",
        }
        terms = {
            term.casefold()
            for term in re.findall(r"[\w-]{3,}", query[:max_query_characters], flags=re.UNICODE)
            if term.casefold() not in ignored
        }
        if not terms:
            return False
        cursor = await self.chunks.aggregate(
            [
                {
                    "$match": {
                        "owner": owner,
                        "ready": True,
                        "$text": {"$search": " ".join(sorted(terms))},
                    }
                },
                {"$sort": {"score": {"$meta": "textScore"}}},
                {"$limit": 6},
                {"$project": {"_id": 0, "doc_id": 1, "text": 1}},
            ]
        )
        required = min(2, len(terms))
        async for row in cursor:
            words = {
                word.casefold()
                for word in re.findall(r"[\w-]{3,}", row.get("text", ""), flags=re.UNICODE)
            }
            if len(terms & words) < required:
                continue
            doc = await self.get(owner, row["doc_id"])
            if doc and doc.get("status") == "ready":
                return True
        return False

    async def status(self, owner: str, doc_id: str, status: str, **fields: Any) -> bool:
        result = await self.documents.update_one(
            {"owner": owner, "doc_id": doc_id, "status": {"$nin": ["deleting", "deleted"]}},
            {"$set": {"status": status, "updated_at": utcnow(), **fields}},
        )
        return result.matched_count == 1

    async def put_chunks(self, owner: str, doc_id: str, rows: list[dict[str, Any]]) -> None:
        operations = [
            UpdateOne(
                {"owner": owner, "doc_id": doc_id, "ordinal": row["ordinal"]},
                {"$set": row},
                upsert=True,
            )
            for row in rows
        ]
        if operations:
            await self.chunks.bulk_write(operations, ordered=False)

    async def delete(self, owner: str, doc_id: str) -> bool:
        # Keep a tombstone so an in-flight worker cannot republish a deleted document.
        doc = await self.documents.find_one_and_update(
            {"owner": owner, "doc_id": doc_id, "status": {"$ne": "deleted"}},
            {"$set": {"status": "deleted", "source": None, "updated_at": utcnow()}},
            return_document=ReturnDocument.AFTER,
        )
        if doc is None:
            return False
        await self.chunks.delete_many({"owner": owner, "doc_id": doc_id})
        return True
