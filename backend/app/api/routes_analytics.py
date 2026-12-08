"""Tenant-scoped measured analytics over bounded recent trace windows."""

from datetime import timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query

from app.api.deps import ServicesDep, UserDep
from app.core import analytics
from app.utils.time import utcnow

router = APIRouter(prefix="/v1/analytics", tags=["analytics"])


async def trace_window(
    services: ServicesDep, tenant_id: str, days: int
) -> tuple[list[dict[str, Any]], bool]:
    return await services.analytics.traces_since(
        tenant_id, utcnow() - timedelta(days=days), services.orchestration.analytics_sample_cap
    )


@router.get("/overview")
async def overview(
    services: ServicesDep, identity: UserDep, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> dict[str, Any]:
    rows, truncated = await trace_window(services, identity.tenant_id, days)
    return analytics.overview(rows, truncated)


@router.get("/savings")
async def savings(
    services: ServicesDep, identity: UserDep, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> dict[str, Any]:
    rows, truncated = await trace_window(services, identity.tenant_id, days)
    result = analytics.savings(rows, services.orchestration.shadow_min_pairs, truncated)
    result["job_status_counts"] = await services.analytics.shadow_counts(
        identity.tenant_id, utcnow() - timedelta(days=days)
    )
    return result


@router.get("/models")
async def models(
    services: ServicesDep, identity: UserDep, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> dict[str, Any]:
    rows, truncated = await trace_window(services, identity.tenant_id, days)
    return analytics.models(rows, truncated)


@router.get("/bandit")
async def bandit(
    services: ServicesDep, identity: UserDep, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> dict[str, Any]:
    rows, truncated = await services.analytics.bandit_since(
        identity.tenant_id,
        utcnow() - timedelta(days=days),
        services.orchestration.analytics_sample_cap,
    )
    result = analytics.bandit(rows, truncated)
    rewards = await services.analytics.arm_rewards(
        identity.tenant_id, [item["arm_id"] for item in result["items"]]
    )
    for item in result["items"]:
        item["estimated_reward"] = rewards.get(item["arm_id"])
        item["estimated_reward_basis"] = "persisted_discounted_arm_window"
    return result


@router.get("/calibration")
async def calibration(
    services: ServicesDep, identity: UserDep, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> dict[str, Any]:
    rows, truncated = await trace_window(services, identity.tenant_id, days)
    ratings = await services.analytics.ratings(identity.tenant_id, [r["trace_id"] for r in rows])
    return analytics.calibration(rows, ratings, truncated)


@router.get("/pathways")
async def pathways(
    services: ServicesDep, identity: UserDep, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> dict[str, Any]:
    rows, truncated = await trace_window(services, identity.tenant_id, days)
    return analytics.pathways(rows, truncated)


@router.get("/timeseries")
async def timeseries(
    services: ServicesDep,
    identity: UserDep,
    metric: Literal[
        "requests", "cache_hits", "latency_ms", "cost_usd_eq", "tokens_in", "tokens_out"
    ] = "requests",
    interval: Literal["hour", "day"] = "day",
    days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> dict[str, Any]:
    rows, truncated = await trace_window(services, identity.tenant_id, days)
    return analytics.timeseries(rows, metric, interval, truncated)
