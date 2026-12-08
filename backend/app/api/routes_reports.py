"""Readable review snapshot and downloadable PDF / Excel reports."""

import asyncio
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response

from app.api.deps import ServicesDep, UserDep
from app.reports.export import excel_report, pdf_report
from app.reports.snapshot import build_snapshot

router = APIRouter(prefix="/v1/reports", tags=["reports"])


@router.get("/review")
async def review(
    services: ServicesDep, identity: UserDep, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> dict[str, Any]:
    return await build_snapshot(services, identity.tenant_id, days)


@router.get("/review.{format}")
async def export_review(
    format: Literal["pdf", "xlsx"],
    services: ServicesDep,
    identity: UserDep,
    days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> Response:
    snapshot = await build_snapshot(services, identity.tenant_id, days)
    content = await asyncio.to_thread(pdf_report if format == "pdf" else excel_report, snapshot)
    media_type = (
        "application/pdf"
        if format == "pdf"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="neuroroute-review-{days}d.{format}"',
            "Cache-Control": "no-store",
        },
    )
