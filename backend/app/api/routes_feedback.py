"""Authenticated, tenant-scoped delayed feedback for completed inference traces."""

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import Field

from app.api.deps import ServicesDep, UserDep
from app.api.errors import ApiError
from app.core.policy import StrictModel

router = APIRouter(prefix="/v1/feedback", tags=["feedback"])


class FeedbackInput(StrictModel):
    trace_id: str = Field(min_length=1, max_length=100)
    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=1000)


@router.post("")
async def submit(
    body: FeedbackInput,
    services: ServicesDep,
    identity: UserDep,
) -> dict[str, Any]:
    trace = await services.traces.find_owned(body.trace_id, identity.tenant_id)
    if trace is None or trace.get("kind") != "inference" or trace.get("status") == "running":
        raise ApiError(404, "trace_not_found", "Completed inference trace not found.")
    await services.feedback.upsert(
        identity.tenant_id,
        body.trace_id,
        identity.key_id,
        1 if body.rating == "up" else -1,
        body.comment,
    )
    mean = await services.feedback.aggregate_rating(identity.tenant_id, body.trace_id)
    action = (trace.get("bandit") or {}).get("answer_action")
    applied = bool(
        action
        and mean is not None
        and await services.bandit.feedback(
            identity.tenant_id, body.trace_id, action, mean, services.orchestration
        )
    )
    return {"trace_id": body.trace_id, "rating": body.rating, "reward_applied": applied}
