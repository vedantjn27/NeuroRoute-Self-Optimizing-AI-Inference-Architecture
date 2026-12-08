"""Tenant-scoped durable job status."""

from typing import Any

from fastapi import APIRouter

from app.api.deps import ServicesDep, UserDep
from app.api.errors import ApiError

router = APIRouter(prefix="/v1/jobs", tags=["jobs"])


@router.get("/{job_id}")
async def job_status(job_id: str, services: ServicesDep, identity: UserDep) -> dict[str, Any]:
    job = await services.jobs.get(identity.tenant_id, job_id)
    if job is None:
        raise ApiError(404, "job_not_found", "Job not found.")
    return job
