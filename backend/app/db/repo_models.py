"""Discovered metadata refreshes independently of explicit administrator overrides."""

from typing import Any

from pymongo import ReturnDocument, UpdateOne

from app.db.client import Database
from app.providers.base import ModelInfo
from app.providers.state import ModelPatch
from app.utils.ids import new_id
from app.utils.time import utcnow


class ModelRepository:
    def __init__(self, db: Database) -> None:
        self.collection = db["models"]

    async def discover(self, provider: str, models: list[ModelInfo], refresh_id: str) -> None:
        operations = []
        for model in models:
            operations.append(
                UpdateOne(
                    {"provider": provider, "model_id": model.model_id},
                    {
                        "$set": {
                            "discovered": model.model_dump(mode="json"),
                            "available": True,
                            "discovered_at": utcnow(),
                            "refresh_id": refresh_id,
                        },
                        "$setOnInsert": {"id": new_id(), "overrides": {}, "created_at": utcnow()},
                    },
                    upsert=True,
                )
            )
        if operations:
            await self.collection.bulk_write(operations, ordered=False)
        # Only a fully successful catalog replaces availability. Failures never erase models.
        await self.collection.update_many(
            {"provider": provider, "refresh_id": {"$ne": refresh_id}},
            {"$set": {"available": False}},
        )

    @staticmethod
    def public(document: dict[str, Any]) -> dict[str, Any]:
        discovered = document.get("discovered", {})
        result = {**discovered, **document.get("overrides", {})}
        result["id"] = document["id"]
        result["available"] = document.get("available", False) and not document.get(
            "retired", False
        )
        result["discovered_at"] = document.get("discovered_at")
        result.setdefault("enabled", bool(discovered.get("capabilities")))
        result.setdefault("tier", None)
        result.setdefault("limits", {})
        result.setdefault("price_source", discovered.get("metadata", {}).get("price_source"))
        result["admin_overrides"] = sorted(document.get("overrides", {}))
        # Fallback classification cannot be changed through model metadata edits.
        result["fallback_only"] = discovered.get("fallback_only", False)
        return result

    async def list(self, limit: int) -> list[dict[str, Any]]:
        return [
            self.public(doc) async for doc in self.collection.find({}).sort("id", 1).limit(limit)
        ]

    async def patch(self, identifier: str, patch: ModelPatch) -> dict[str, Any] | None:
        changes = patch.model_dump(mode="json", exclude_unset=True)
        if not changes:
            doc = await self.collection.find_one({"id": identifier})
        else:
            doc = await self.collection.find_one_and_update(
                {"id": identifier},
                {
                    "$set": {
                        **{f"overrides.{key}": value for key, value in changes.items()},
                        "updated_at": utcnow(),
                        **({"retired": False} if patch.enabled is True else {}),
                    }
                },
                return_document=ReturnDocument.AFTER,
            )
        return self.public(doc) if doc else None

    async def unavailable(self, provider: str, model_id: str) -> None:
        await self.collection.update_one(
            {"provider": provider, "model_id": model_id},
            {"$set": {"available": False, "retired": True}},
        )
