"""Authenticated provider discovery, health and model controls."""

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import AdminDep, ServicesDep, UserDep
from app.api.errors import ApiError
from app.providers.config import ProviderPolicy
from app.providers.state import ModelPatch

router = APIRouter(tags=["providers"])


@router.post("/v1/admin/providers/{name}/reset")
async def reset_provider(name: str, admin: AdminDep, services: ServicesDep) -> list[dict[str, Any]]:
    await services.registry.reset_provider(name)
    return services.registry.health()


@router.get("/v1/providers/health")
async def provider_health(user: UserDep, services: ServicesDep) -> list[dict[str, Any]]:
    return services.registry.health()


@router.get("/v1/models")
async def models(
    user: UserDep,
    services: ServicesDep,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    rows = sorted(
        services.registry.models.values(), key=lambda row: (row["provider"], row["model_id"])
    )
    return {
        "items": rows[offset : offset + limit],
        "total": len(rows),
        "reason": "discovery_not_completed" if not services.registry.initialized else None,
    }


@router.patch("/v1/models/{identifier}")
async def update_model(
    identifier: str, patch: ModelPatch, admin: AdminDep, services: ServicesDep
) -> dict[str, Any]:
    async with services.registry.refresh_lock:
        result = await services.registry.models_repo.patch(identifier, patch)
        if result is None:
            raise ApiError(404, "model_not_found", "Model was not found.")
        await services.registry.reload_models()
        return result


@router.get("/v1/models/{identifier}")
async def model_detail(identifier: str, user: UserDep, services: ServicesDep) -> dict[str, Any]:
    for row in services.registry.models.values():
        if row["id"] == identifier:
            return row
    raise ApiError(404, "model_not_found", "Model was not found.")


@router.post("/v1/admin/models/refresh")
async def refresh_models(admin: AdminDep, services: ServicesDep) -> list[dict[str, Any]]:
    return await services.registry.refresh()


class PolicyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(gt=0)
    value: ProviderPolicy


@router.get("/v1/admin/providers/settings")
async def provider_settings(admin: AdminDep, services: ServicesDep) -> dict[str, Any]:
    if not services.registry.initialized:
        raise ApiError(503, "registry_initializing", "Provider registry is initializing.")
    return await services.registry.read_policy()


@router.put("/v1/admin/providers/settings")
async def update_provider_settings(
    payload: PolicyUpdate, admin: AdminDep, services: ServicesDep
) -> dict[str, Any]:
    result = await services.registry.update_policy(payload.value, payload.version)
    if result is None:
        raise ApiError(409, "settings_conflict", "Fetch the current provider settings version.")
    return result
