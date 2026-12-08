"""Tenant-scoped inference history and trace detail."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict

from app.api.deps import ServicesDep, UserDep
from app.api.errors import ApiError
from app.core.inference import InferenceRequest
from app.core.orchestration import run
from app.core.policy import RequestPolicy

router = APIRouter(prefix="/v1/traces", tags=["traces"])


class ReplayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy: RequestPolicy | None = None


@router.post("/{trace_id}/replay")
async def replay_trace(
    trace_id: str,
    body: ReplayRequest,
    request: Request,
    services: ServicesDep,
    identity: UserDep,
) -> dict[str, Any]:
    source = await services.traces.find_owned(trace_id, identity.tenant_id)
    if source is None:
        raise ApiError(404, "trace_not_found", "Trace not found.")
    original = await services.traces.replay_input(trace_id, identity.tenant_id)
    if original is None:
        raise ApiError(409, "replay_unavailable", "Full text input is unavailable for this trace.")
    replay_body = InferenceRequest.model_validate(original)
    replay_body.stream = False
    if body.policy is not None:
        replay_body.policy = body.policy
    return await run(
        services,
        identity,
        request.state.trace_id,
        replay_body,
        request_origin={"type": "replay", "source_trace_id": trace_id},
    )


@router.get("/{trace_id}/events")
async def trace_events(
    trace_id: str,
    services: ServicesDep,
    identity: UserDep,
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    if await services.traces.find_owned(trace_id, identity.tenant_id) is None:
        raise ApiError(404, "trace_not_found", "Trace not found.")
    rows = await services.events.list_owned(trace_id, identity.tenant_id, after, limit)
    return {"items": rows, "last_sequence": rows[-1]["sequence"] if rows else after}


@router.get("")
async def list_traces(
    services: ServicesDep,
    identity: UserDep,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    status: Literal["running", "ok", "cached", "degraded", "failed"] | None = None,
) -> dict[str, Any]:
    rows = await services.traces.list_owned(identity.tenant_id, offset, limit + 1, status)
    return {
        "items": rows[:limit],
        "offset": offset,
        "next_offset": offset + limit if len(rows) > limit else None,
    }


@router.get("/{trace_id}")
async def get_trace(trace_id: str, services: ServicesDep, identity: UserDep) -> dict[str, Any]:
    document = await services.traces.find_owned(trace_id, identity.tenant_id)
    if document is None:
        raise ApiError(404, "trace_not_found", "Trace not found.")
    output = document.get("output") or {}
    citations = output.get("citations") or []
    missing = {
        item.get("doc_id")
        for item in citations
        if item.get("doc_id") and not item.get("source_name") and not item.get("source_url")
    }
    if missing:
        names = {}
        for doc_id in missing:
            source = await services.kb.get(identity.tenant_id, doc_id)
            if source and source.get("name"):
                names[doc_id] = source["name"]
        document = {
            **document,
            "output": {
                **output,
                "citations": [
                    {
                        **item,
                        **(
                            {"source_name": names[item["doc_id"]]}
                            if item.get("doc_id") in names
                            else {}
                        ),
                    }
                    for item in citations
                ],
            },
        }
    return document
