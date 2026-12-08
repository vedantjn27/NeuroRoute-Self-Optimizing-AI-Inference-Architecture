"""Bounded encyclopedia summary from a fixed public API host."""

import json
from typing import Any
from urllib.parse import quote

import httpx

from app.tools.settings import ToolSettings


async def summary(client: httpx.AsyncClient, title: str, settings: ToolSettings) -> dict[str, Any]:
    if not title.strip() or len(title) > 200 or "/" in title or "\\" in title:
        raise ValueError("invalid_wikipedia_title")
    url = "https://en.wikipedia.org/api/rest_v1/page/summary/" + quote(
        title.replace(" ", "_"), safe=""
    )
    try:
        async with client.stream("GET", url, timeout=settings.fetch_timeout_seconds) as response:
            if not response.is_success:
                raise ValueError("wikipedia_unavailable")
            content = bytearray()
            async for part in response.aiter_bytes():
                if len(content) + len(part) > settings.fetch_bytes:
                    raise ValueError("wikipedia_response_too_large")
                content.extend(part)
        payload = json.loads(content)
        if not isinstance(payload, dict) or not isinstance(payload.get("extract"), str):
            raise ValueError("invalid_wikipedia_response")
    except (httpx.HTTPError, UnicodeError) as exc:
        raise ValueError("wikipedia_unavailable") from exc
    return {
        "title": str(payload.get("title") or title)[:200],
        "text": payload["extract"][: settings.web_content_characters],
        "source_url": url,
        "source_method": "page_summary",
    }
