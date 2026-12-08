"""Tavily-backed bounded search with tenant-keyed MongoDB cache."""

import hashlib
import json
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx
from pydantic import SecretStr
from pymongo.asynchronous.database import AsyncDatabase

from app.tools.settings import ToolSettings
from app.utils.time import utcnow


async def search(
    client: httpx.AsyncClient,
    db: AsyncDatabase[Any],
    key: SecretStr | None,
    tenant: str,
    query: str,
    settings: ToolSettings,
    domains: list[str] | None = None,
) -> list[dict[str, Any]]:
    if not key or not key.get_secret_value().strip():
        raise ValueError("web_search_unconfigured")
    if not query.strip() or len(query) > 8000:
        raise ValueError("invalid_query")
    cache_key = hashlib.sha256(
        (tenant + "\x00" + query.casefold() + "\x00" + ",".join(domains or [])).encode()
    ).hexdigest()
    now = utcnow()
    cached = await db.tool_cache.find_one({"_id": cache_key, "expires_at": {"$gt": now}})
    if cached:
        return list(cached["results"])
    try:
        async with client.stream(
            "POST",
            settings.tavily_url,
            headers={"Authorization": "Bearer " + key.get_secret_value()},
            json={
                "query": query,
                "search_depth": "basic",
                "max_results": settings.web_results,
                "include_answer": False,
                "include_raw_content": False,
                "include_images": False,
                **({"include_domains": domains} if domains else {}),
            },
            timeout=settings.web_timeout_seconds,
        ) as response:
            response.raise_for_status()
            content = bytearray()
            async for part in response.aiter_bytes():
                if len(content) + len(part) > settings.fetch_bytes:
                    raise ValueError("web_response_too_large")
                content.extend(part)
        payload = json.loads(content)
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise ValueError("invalid_web_response")
    except (httpx.HTTPError, ValueError) as exc:
        raise ValueError("web_search_unavailable") from exc
    results: list[dict[str, Any]] = []
    for item in payload["results"][: settings.web_results]:
        if not isinstance(item, dict) or not isinstance(item.get("url"), str):
            continue
        url = item["url"]
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or len(url) > 2048
        ):
            continue
        results.append(
            {
                "chunk_id": f"web:{len(results)}",
                "doc_id": url,
                "source_url": url,
                "text": str(item.get("content") or "")[: settings.web_content_characters],
                "title": str(item.get("title") or "")[:300],
                "score": item.get("score") if isinstance(item.get("score"), (int, float)) else None,
            }
        )
    if settings.web_cache_seconds:
        await db.tool_cache.update_one(
            {"_id": cache_key},
            {
                "$set": {
                    "results": results,
                    "expires_at": now + timedelta(seconds=settings.web_cache_seconds),
                }
            },
            upsert=True,
        )
    return results
