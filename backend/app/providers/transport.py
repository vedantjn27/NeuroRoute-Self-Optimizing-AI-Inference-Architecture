"""Bounded HTTP responses and SSE parsing; provider secrets never enter public errors."""

import json
from collections.abc import AsyncGenerator
from typing import Any

import httpx
from pydantic import SecretStr

from app.providers.base import ProviderError
from app.providers.config import ProviderPolicy, provider_defaults
from app.providers.quota import rate_limit_headers


class Transport:
    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: SecretStr,
        client: httpx.AsyncClient,
        policy: ProviderPolicy | None = None,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self._key = api_key
        self.client = client
        self.policy = policy or provider_defaults()

    def headers(self) -> dict[str, str]:
        return {"Authorization": "Bearer " + self._key.get_secret_value()}

    async def json(
        self, method: str, path: str, **kwargs: Any
    ) -> tuple[dict[str, Any], dict[str, str]]:
        try:
            async with self.client.stream(
                method, self.base_url + path, headers=self.headers(), **kwargs
            ) as response:
                limits = rate_limit_headers(response.headers)
                if not response.is_success:
                    raise ProviderError(self.name, "http_error", response.status_code, limits)
                content = bytearray()
                async for part in response.aiter_bytes():
                    if len(content) + len(part) > self.policy.max_response_bytes:
                        raise ProviderError(self.name, "response_too_large")
                    content.extend(part)
                data = json.loads(content)
                if not isinstance(data, dict) or "error" in data:
                    raise ProviderError(self.name, "invalid_response")
                return data, limits
        except (httpx.HTTPError, ValueError, TypeError):
            raise ProviderError(self.name, "transport_or_decode_error") from None

    async def events(
        self, path: str, payload: dict[str, Any]
    ) -> AsyncGenerator[tuple[dict[str, Any], dict[str, str]], None]:
        try:
            async with self.client.stream(
                "POST", self.base_url + path, headers=self.headers(), json=payload
            ) as response:
                limits = rate_limit_headers(response.headers)
                if not response.is_success:
                    raise ProviderError(self.name, "http_error", response.status_code, limits)
                buffer = b""
                event: list[str] = []
                total = 0
                async for part in response.aiter_bytes():
                    total += len(part)
                    if total > self.policy.max_response_bytes:
                        raise ProviderError(self.name, "response_too_large")
                    buffer += part
                    while b"\n" in buffer:
                        line, buffer = buffer.split(b"\n", 1)
                        text = line.rstrip(b"\r").decode("utf-8")
                        if text.startswith("data:"):
                            event.append(text[5:].lstrip())
                        elif text == "" and event:
                            value = "\n".join(event)
                            event = []
                            if value == "[DONE]":
                                return
                            data = json.loads(value)
                            if not isinstance(data, dict) or "error" in data:
                                raise ProviderError(self.name, "stream_error")
                            yield data, limits
                if event or buffer.strip():
                    raise ProviderError(self.name, "truncated_stream")
        except (httpx.HTTPError, ValueError, TypeError):
            raise ProviderError(self.name, "transport_or_decode_error") from None
