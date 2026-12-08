"""Versioned operational settings; defaults never overwrite admin changes."""

from typing import Any

import yaml
from pymongo import ReturnDocument

from app.config import BACKEND_ROOT
from app.db.client import Database
from app.db.models import RuntimeSettings
from app.utils.time import utcnow


def load_defaults() -> RuntimeSettings:
    content = yaml.safe_load((BACKEND_ROOT / "config/defaults.yaml").read_text(encoding="utf-8"))
    if content["schema_version"] != 1:
        raise ValueError("Unsupported default settings schema")
    return RuntimeSettings.model_validate(content["settings"]["runtime"])


class SettingsRepository:
    def __init__(self, db: Database) -> None:
        self.collection = db["settings"]

    async def seed(self, defaults: RuntimeSettings) -> None:
        await self.collection.update_one(
            {"key": "runtime"},
            {
                "$setOnInsert": {
                    "value": defaults.model_dump(),
                    "version": 1,
                    "updated_at": utcnow(),
                }
            },
            upsert=True,
        )

    async def read(self) -> tuple[RuntimeSettings, int]:
        doc = await self.collection.find_one({"key": "runtime"})
        if doc is None:
            raise RuntimeError("Runtime settings missing")
        return RuntimeSettings.model_validate(doc["value"]), int(doc["version"])

    async def replace(self, value: RuntimeSettings, version: int) -> dict[str, Any] | None:
        return await self.collection.find_one_and_update(
            {"key": "runtime", "version": version},
            {"$set": {"value": value.model_dump(), "updated_at": utcnow()}, "$inc": {"version": 1}},
            return_document=ReturnDocument.AFTER,
            projection={"_id": 0},
        )
