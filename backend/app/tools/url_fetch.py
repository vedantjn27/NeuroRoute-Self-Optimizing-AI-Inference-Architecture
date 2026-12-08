"""HTTPS fetch pinned to a validated public IP to prevent DNS rebinding."""

import asyncio
import ipaddress
import socket
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx

from app.tools.settings import ToolSettings


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self.hidden += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data: str) -> None:
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


async def fetch(client: httpx.AsyncClient, url: str, settings: ToolSettings) -> dict[str, str]:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.port not in {None, 443}
        or len(url) > 2048
    ):
        raise ValueError("invalid_fetch_url")
    host = parsed.hostname
    if host.endswith(".") or "." not in host:
        raise ValueError("invalid_fetch_host")
    try:
        addresses = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        resolved = {ipaddress.ip_address(row[4][0]) for row in addresses}
    except (OSError, ValueError) as exc:
        raise ValueError("fetch_dns_unavailable") from exc
    if not resolved or any(not address.is_global for address in resolved):
        raise ValueError("fetch_private_address_blocked")
    address = sorted(resolved, key=str)[0]
    target_host = f"[{address}]" if address.version == 6 else str(address)
    target = parsed._replace(netloc=target_host).geturl()
    try:
        async with client.stream(
            "GET",
            target,
            headers={"Host": host, "Accept": "text/html, text/plain"},
            extensions={"sni_hostname": host},
            timeout=settings.fetch_timeout_seconds,
            follow_redirects=False,
        ) as response:
            if response.is_redirect or not response.is_success:
                raise ValueError("fetch_http_unavailable")
            media = response.headers.get("content-type", "").split(";", 1)[0].lower()
            if media not in {"text/html", "text/plain"}:
                raise ValueError("fetch_media_unsupported")
            content = bytearray()
            async for part in response.aiter_bytes():
                if len(content) + len(part) > settings.fetch_bytes:
                    raise ValueError("fetch_too_large")
                content.extend(part)
    except httpx.HTTPError as exc:
        raise ValueError("fetch_transport_unavailable") from exc
    body = bytes(content).decode("utf-8", errors="replace")
    if media == "text/html":
        parser = TextExtractor()
        parser.feed(body)
        body = "\n".join(parser.parts)
    return {"url": url, "text": body[: settings.web_content_characters]}
