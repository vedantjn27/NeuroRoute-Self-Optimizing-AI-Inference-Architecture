"""Versioned orchestration policy, separate from process runtime settings."""

from typing import Any

from pymongo import ReturnDocument

from app.core.policy import OrchestrationSettings, orchestration_defaults
from app.db.client import Database
from app.utils.time import utcnow


class OrchestrationRepository:
    def __init__(self, db: Database) -> None:
        self.collection = db["settings"]

    async def seed(self) -> None:
        await self.collection.update_one(
            {"key": "orchestration"},
            {
                "$setOnInsert": {
                    "value": orchestration_defaults().model_dump(),
                    "version": 1,
                    "updated_at": utcnow(),
                }
            },
            upsert=True,
        )

    async def read(self) -> dict[str, Any]:
        doc = await self.collection.find_one({"key": "orchestration"}, {"_id": 0})
        if doc is None:
            raise RuntimeError("Orchestration settings missing")
        doc["value"] = OrchestrationSettings.model_validate(doc["value"]).model_dump()
        return doc

    async def replace(self, value: OrchestrationSettings, version: int) -> dict[str, Any] | None:
        return await self.collection.find_one_and_update(
            {"key": "orchestration", "version": version},
            {"$set": {"value": value.model_dump(), "updated_at": utcnow()}, "$inc": {"version": 1}},
            return_document=ReturnDocument.AFTER,
            projection={"_id": 0},
        )
