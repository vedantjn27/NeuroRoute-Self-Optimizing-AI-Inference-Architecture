"""Durable inference traces and HTTP audits with tenant-scoped reads."""

import re
from typing import Any

from app.db.client import Database

_LABEL_SKIP = {
    "a",
    "an",
    "the",
    "is",
    "are",
    "was",
    "were",
    "what",
    "which",
    "who",
    "how",
    "why",
    "when",
    "where",
    "do",
    "does",
    "did",
    "can",
    "could",
    "would",
    "should",
    "please",
    "tell",
    "me",
    "about",
    "in",
    "of",
    "to",
    "for",
    "and",
    "or",
    "between",
    "difference",
    "explain",
    "give",
    "write",
    "with",
    "from",
    "this",
    "that",
    "it",
    "its",
    "two",
    "three",
    "one",
    "concise",
    "sentences",
}


def request_label(input_data: dict[str, Any] | None) -> str:
    """Give history rows a short label derived from the recorded request."""
    input_data = input_data or {}
    words = re.findall(r"[\w'-]+", str(input_data.get("text_preview") or ""), re.UNICODE)
    meaningful = [word for word in words if word.casefold() not in _LABEL_SKIP and len(word) > 1]
    if meaningful:
        return " ".join(meaningful[:3])[:42].strip().title()
    modalities = input_data.get("modalities") or []
    if "image" in modalities:
        return "Image request"
    if "audio" in modalities:
        return "Audio request"
    return "Text request"


class TraceRepository:
    def __init__(self, db: Database) -> None:
        self.collection = db["traces"]
        self.replay_inputs = db["replay_inputs"]

    async def record_replay_input(
        self, trace_id: str, tenant_id: str, request: dict[str, Any]
    ) -> None:
        from app.utils.time import utcnow

        await self.replay_inputs.update_one(
            {"trace_id": trace_id, "tenant_id": tenant_id},
            {
                "$setOnInsert": {
                    "trace_id": trace_id,
                    "tenant_id": tenant_id,
                    "request": request,
                    "created_at": utcnow(),
                }
            },
            upsert=True,
        )

    async def replay_input(self, trace_id: str, tenant_id: str) -> dict[str, Any] | None:
        row = await self.replay_inputs.find_one(
            {"trace_id": trace_id, "tenant_id": tenant_id}, {"_id": 0, "request": 1}
        )
        return row["request"] if row else None

    async def record(self, document: dict[str, Any]) -> None:
        await self.collection.update_one(
            {"trace_id": document["trace_id"]}, {"$setOnInsert": document}, upsert=True
        )

    async def find_owned(self, trace_id: str, tenant_id: str) -> dict[str, Any] | None:
        return await self.collection.find_one(
            {"trace_id": trace_id, "tenant_id": tenant_id}, {"_id": 0}
        )

    async def complete(self, document: dict[str, Any]) -> None:
        result = await self.collection.update_one(
            {"trace_id": document["trace_id"], "tenant_id": document["tenant_id"]},
            {"$set": document},
        )
        if result.matched_count != 1:
            raise RuntimeError("inference_trace_missing")

    async def list_owned(
        self, tenant_id: str, offset: int, limit: int, status: str | None
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {"tenant_id": tenant_id, "kind": "inference"}
        if status is not None:
            query["status"] = status
        cursor = (
            self.collection.find(query, {"_id": 0, "output": 0, "nodes": 0})
            .sort([("created_at", -1), ("trace_id", -1)])
            .skip(offset)
            .limit(limit)
        )
        rows = [document async for document in cursor]
        for row in rows:
            row["request_label"] = request_label(row.pop("input", None))
        return rows
