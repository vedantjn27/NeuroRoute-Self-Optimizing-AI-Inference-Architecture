"""Atomic fixed-window per-key limits persisted across process restarts."""

import math
import time
from datetime import UTC, datetime

from pymongo import ReturnDocument

from app.db.client import Database
from app.db.models import RuntimeSettings


class RateLimiter:
    def __init__(self, db: Database) -> None:
        self.collection = db["rate_limits"]

    async def consume(self, key_id: str, settings: RuntimeSettings) -> int | None:
        now = time.time()
        window = settings.rate_limit_window_seconds
        start = math.floor(now / window) * window
        end = start + window
        doc = await self.collection.find_one_and_update(
            {"_id": f"{key_id}:{window}:{start}"},
            {
                "$inc": {"count": 1},
                "$setOnInsert": {"expires_at": datetime.fromtimestamp(end, UTC)},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        if doc is None:
            raise RuntimeError("Rate limit counter was not persisted")
        return max(1, math.ceil(end - now)) if doc["count"] > settings.rate_limit_requests else None
