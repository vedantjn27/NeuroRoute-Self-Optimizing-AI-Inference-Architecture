"""Liveness is dependency-free; inference readiness requires a live registry."""

from fastapi import APIRouter

from app.api.deps import ServicesDep
from app.api.errors import ApiError

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(services: ServicesDep) -> dict[str, str]:
    if not services.database_ready:
        raise ApiError(503, "database_unavailable", "Database initialization is incomplete.")
    await services.db.command("ping")
    if not services.registry.live():
        raise ApiError(503, "providers_unavailable", "No provider has been verified live.")
    return {"status": "ready"}
