"""Authenticated foundation administration."""

from datetime import timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import AdminDep, ServicesDep
from app.api.errors import ApiError
from app.db.models import KeyCreate, KeyCreated, RuntimeSettings
from app.utils.time import utcnow

router = APIRouter(prefix="/v1/admin", tags=["administration"])


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(gt=0)
    value: RuntimeSettings


@router.get("/runtime")
async def runtime(admin: AdminDep, services: ServicesDep) -> dict[str, Any]:
    return services.runtime.snapshot()


@router.get("/settings")
async def read_settings(admin: AdminDep, services: ServicesDep) -> dict[str, Any]:
    value, version = await services.settings_repo.read()
    return {"key": "runtime", "version": version, "value": value.model_dump()}


@router.put("/settings")
async def update_settings(
    update: SettingsUpdate,
    admin: AdminDep,
    services: ServicesDep,
) -> dict[str, Any]:
    async with services.settings_lock:
        result = await services.settings_repo.replace(update.value, update.version)
        if result is None:
            raise ApiError(409, "settings_conflict", "Settings changed; fetch the current version.")
        services.runtime.settings = update.value
        services.runtime.sample()
    # TTL index changes reconcile on the next maintenance tick.
    return result


@router.post("/api-keys", status_code=201, response_model=KeyCreated)
async def create_key(
    payload: KeyCreate,
    admin: AdminDep,
    services: ServicesDep,
    response: Response,
) -> KeyCreated:
    response.headers["Cache-Control"] = "no-store"
    return await services.keys.create(payload)


@router.delete("/api-keys/{key_id}", status_code=204)
async def revoke_key(key_id: str, admin: AdminDep, services: ServicesDep) -> Response:
    if key_id == admin.key_id or key_id == "bootstrap":
        raise ApiError(
            409, "protected_key", "Self-revocation and bootstrap revocation are disabled."
        )
    if not await services.keys.revoke(key_id):
        raise ApiError(404, "key_not_found", "API key was not found.")
    return Response(status_code=204)


@router.get("/api-keys/{key_id}/usage")
async def key_usage(
    key_id: str,
    admin: AdminDep,
    services: ServicesDep,
    days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> dict[str, Any]:
    key = await services.keys.collection.find_one({"key_id": key_id}, {"_id": 0, "key_id": 1})
    if key is None:
        raise ApiError(404, "key_not_found", "API key was not found.")
    cursor = await services.db["traces"].aggregate(
        [
            {
                "$match": {
                    "api_key_id": key_id,
                    "kind": "inference",
                    "created_at": {"$gte": utcnow() - timedelta(days=days)},
                    "status": {"$ne": "running"},
                    "chaos": {"$ne": True},
                }
            },
            {
                "$group": {
                    "_id": None,
                    "requests": {"$sum": 1},
                    "tokens_in": {"$sum": {"$ifNull": ["$totals.tokens_in", 0]}},
                    "tokens_out": {"$sum": {"$ifNull": ["$totals.tokens_out", 0]}},
                    "usage_complete": {
                        "$sum": {
                            "$cond": [
                                {
                                    "$and": [
                                        {"$ne": ["$totals.tokens_in", None]},
                                        {"$ne": ["$totals.tokens_out", None]},
                                    ]
                                },
                                1,
                                0,
                            ]
                        }
                    },
                    "cost_usd_eq": {"$sum": {"$ifNull": ["$totals.cost_usd_eq", 0]}},
                    "cost_samples": {
                        "$sum": {"$cond": [{"$ne": ["$totals.cost_usd_eq", None]}, 1, 0]}
                    },
                }
            },
        ]
    )
    rows = [row async for row in cursor]
    row = rows[0] if rows else {}
    return {
        "key_id": key_id,
        "days": days,
        "requests": row.get("requests", 0),
        "tokens_in": row.get("tokens_in", 0),
        "tokens_out": row.get("tokens_out", 0),
        "usage_complete_requests": row.get("usage_complete", 0),
        "cost_usd_eq": row.get("cost_usd_eq", 0),
        "cost_sample_count": row.get("cost_samples", 0),
        "cost_label": "Equivalent cost (reference pricing), not billed spend",
        "retention_limited": True,
    }


@router.post("/calibration/retrain", status_code=202)
async def retrain_calibration(admin: AdminDep, services: ServicesDep) -> dict[str, Any]:
    if services.runtime.memory_pressure:
        raise ApiError(
            503,
            "memory_pressure",
            "Calibration training is paused.",
            {"Retry-After": str(services.runtime.settings.retry_after_seconds)},
        )
    try:
        return await services.jobs.create_calibration(admin.tenant_id)
    except RuntimeError as exc:
        if str(exc) == "calibration_retrain_in_progress":
            raise ApiError(
                409, "calibration_retrain_in_progress", "A retraining job is active."
            ) from exc
        raise


class ChaosUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(min_length=1, max_length=100)
    mode: Literal["open", "latency", "off"]
    duration_minutes: int = Field(default=5, ge=1, le=30)
    latency_ms: int = Field(default=0, ge=0, le=30000)


@router.post("/chaos")
async def update_chaos(
    update: ChaosUpdate,
    admin: AdminDep,
    services: ServicesDep,
) -> dict[str, Any]:
    if update.provider not in services.registry.providers:
        raise ApiError(404, "provider_not_found", "Configured provider was not found.")
    if update.mode == "latency" and update.latency_ms == 0:
        raise ApiError(422, "invalid_chaos", "Latency simulation requires latency_ms.")
    return {
        "simulation": True,
        **await services.registry.set_chaos(
            update.provider, update.mode, update.duration_minutes, update.latency_ms
        ),
    }


@router.get("/chaos")
async def read_chaos(admin: AdminDep, services: ServicesDep) -> dict[str, Any]:
    await services.registry.reload_chaos()
    return {"simulation": True, "items": list(services.registry.chaos.values())}


class CacheClear(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: Literal["semantic", "query_memory", "tool", "all"] = "semantic"


@router.post("/cache/clear")
async def clear_cache(
    body: CacheClear,
    admin: AdminDep,
    services: ServicesDep,
) -> dict[str, Any]:
    collections = {
        "semantic": ["semantic_cache"],
        "query_memory": ["query_memory"],
        "tool": ["tool_cache"],
        "all": ["semantic_cache", "query_memory", "tool_cache"],
    }[body.scope]
    counts = {}
    for name in collections:
        result = await services.db[name].delete_many({})
        counts[name] = result.deleted_count
    return {"scope": body.scope, "deleted": counts}


@router.get("/storage")
async def storage(admin: AdminDep, services: ServicesDep) -> dict[str, Any]:
    stats = await services.db.command({"dbStats": 1, "scale": 1})
    return {
        "collections": stats.get("collections"),
        "objects": stats.get("objects"),
        "data_bytes": stats.get("dataSize"),
        "storage_bytes": stats.get("storageSize"),
        "index_bytes": stats.get("indexSize"),
    }


@router.get("/telemetry")
async def telemetry(admin: AdminDep, services: ServicesDep) -> dict[str, Any]:
    return {
        "service": "langfuse",
        "configured": bool(
            services.settings.langfuse_public_key and services.settings.langfuse_secret_key
        ),
        "delivery_counts": await services.telemetry.counts(),
        "source_of_truth": "mongodb_traces",
    }
