"""Administrator-controlled, versioned routing policy."""

from typing import Any

from fastapi import APIRouter
from pydantic import Field

from app.api.deps import AdminDep, ServicesDep
from app.api.errors import ApiError
from app.core.policy import OrchestrationSettings, StrictModel

router = APIRouter(prefix="/v1/admin/orchestration", tags=["orchestration"])


class Update(StrictModel):
    version: int = Field(gt=0)
    value: OrchestrationSettings


@router.get("/settings")
async def read_settings(services: ServicesDep, admin: AdminDep) -> dict[str, Any]:
    return await services.orchestration_repo.read()


@router.put("/settings")
async def update_settings(body: Update, services: ServicesDep, admin: AdminDep) -> dict[str, Any]:
    async with services.settings_lock:
        result = await services.orchestration_repo.replace(body.value, body.version)
        if result is None:
            raise ApiError(409, "settings_conflict", "Fetch current orchestration settings.")
        await services.reload_orchestration()
        await services.ensure_learning_indexes()
        return result
