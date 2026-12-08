"""Authenticated bounded tool calls and versioned tool configuration."""

import asyncio
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from pymongo import ReturnDocument

from app.api.deps import AdminDep, ServicesDep, UserDep
from app.api.errors import ApiError
from app.tools.calculator import calculate
from app.tools.settings import ToolSettings
from app.tools.sympy_tool import symbolic
from app.tools.url_fetch import fetch
from app.tools.web_search import search
from app.tools.wikipedia import summary
from app.utils.time import utcnow

router = APIRouter(prefix="/v1/tools", tags=["tools"])


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Expression(Strict):
    expression: str = Field(min_length=1, max_length=1000)


class Symbolic(Strict):
    action: Literal["solve", "differentiate", "integrate", "simplify"]
    expression: str = Field(min_length=1, max_length=200)
    variable: str = Field(default="x", min_length=1, max_length=1)


class Query(Strict):
    query: str = Field(min_length=1, max_length=8000)


class Url(Strict):
    url: str = Field(min_length=1, max_length=2048)


class Title(Strict):
    title: str = Field(min_length=1, max_length=200)


@router.post("/calculate")
async def calculator(
    body: Expression, services: ServicesDep, identity: UserDep
) -> dict[str, float]:
    try:
        return {"result": calculate(body.expression, services.tools)}
    except (ValueError, SyntaxError):
        raise ApiError(
            422, "invalid_expression", "Expression is invalid or exceeds limits."
        ) from None


@router.post("/symbolic")
async def sympy_call(body: Symbolic, services: ServicesDep, identity: UserDep) -> dict[str, Any]:
    try:
        async with services.symbolic_semaphore:
            return await asyncio.to_thread(
                symbolic,
                body.action,
                body.expression,
                body.variable,
                services.tools.sympy_timeout_seconds,
            )
    except ValueError as exc:
        code = str(exc)
        status = (
            504 if code == "symbolic_timeout" else 503 if code == "symbolic_unavailable" else 422
        )
        raise ApiError(status, code, "Symbolic request could not be completed.") from None


@router.post("/web-search")
async def web_search(body: Query, services: ServicesDep, identity: UserDep) -> dict[str, Any]:
    try:
        results = await search(
            services.http,
            services.db,
            services.settings.tavily_api_key,
            identity.tenant_id,
            body.query,
            services.tools,
        )
    except ValueError as exc:
        raise ApiError(503, str(exc), "Web search is unavailable.") from None
    return {"results": results}


@router.post("/fetch")
async def url_fetch(body: Url, services: ServicesDep, identity: UserDep) -> dict[str, str]:
    try:
        return await fetch(services.http, body.url, services.tools)
    except ValueError as exc:
        raise ApiError(422, str(exc), "URL cannot be fetched safely.") from None


@router.post("/wikipedia")
async def wikipedia(body: Title, services: ServicesDep, identity: UserDep) -> dict[str, Any]:
    try:
        return await summary(services.http, body.title, services.tools)
    except ValueError:
        try:
            results = await search(
                services.http,
                services.db,
                services.settings.tavily_api_key,
                identity.tenant_id,
                body.title,
                services.tools,
                ["en.wikipedia.org"],
            )
        except ValueError:
            results = []
        if results:
            first = results[0]
            return {
                "title": first["title"],
                "text": first["text"],
                "source_url": first["source_url"],
                "source_method": "search_snippet",
            }
        raise ApiError(
            503, "wikipedia_unavailable", "Encyclopedia summary is unavailable."
        ) from None


@router.get("/admin/settings")
async def get_settings(services: ServicesDep, identity: AdminDep) -> dict[str, Any]:
    return await services.db.settings.find_one({"key": "tools"}, {"_id": 0}) or {}


class Update(Strict):
    version: int = Field(gt=0)
    value: ToolSettings


@router.put("/admin/settings")
async def set_settings(body: Update, services: ServicesDep, identity: AdminDep) -> dict[str, Any]:
    doc = await services.db.settings.find_one_and_update(
        {"key": "tools", "version": body.version},
        {
            "$set": {"value": body.value.model_dump(), "updated_at": utcnow()},
            "$inc": {"version": 1},
        },
        return_document=ReturnDocument.AFTER,
        projection={"_id": 0},
    )
    if not doc:
        raise ApiError(409, "settings_conflict", "Fetch current tool settings.")
    await services.reload_tools()
    return doc
