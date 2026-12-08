"""Native Gemini REST adapter; credentials are sent in headers, never URLs."""

import asyncio
import base64
import time
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Any
from urllib.parse import quote

from app.providers.base import (
    Capability,
    Chunk,
    EmbedResult,
    GenRequest,
    GenResult,
    ModelInfo,
    Provider,
    ProviderError,
)
from app.providers.transport import Transport


class GeminiProvider(Transport, Provider):
    def headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self._key.get_secret_value()}

    def path(self, model_id: str, operation: str) -> str:
        return "/models/" + quote(model_id.removeprefix("models/"), safe="") + ":" + operation

    async def list_models(self) -> list[ModelInfo]:
        result = []
        token = None
        seen = set()
        for _ in range(self.policy.max_pages):
            params: dict[str, str] = {"pageToken": token} if token else {}
            data, _ = await self.json("GET", "/models", params=params)
            try:
                for item in data.get("models", []):
                    methods = item.get("supportedGenerationMethods") or []
                    model_name = item["name"].removeprefix("models/").lower()
                    capabilities: set[Capability] = set()
                    if (
                        "generateContent" in methods
                        and model_name.startswith(("gemini-", "gemma-"))
                        and any(
                            term.lower() in model_name for term in self.policy.gemini_text_terms
                        )
                        and not any(
                            term.lower() in model_name for term in self.policy.gemini_non_text_terms
                        )
                    ):
                        capabilities.add(Capability.TEXT)
                        if model_name.startswith("gemini-"):
                            capabilities.add(Capability.JSON_MODE)
                            capabilities.add(Capability.VISION)
                    if "embedContent" in methods or "batchEmbedContents" in methods:
                        capabilities.add(Capability.EMBED)
                    result.append(
                        ModelInfo(
                            provider=self.name,
                            model_id=item["name"].removeprefix("models/"),
                            capabilities=capabilities,
                            context_window=item.get("inputTokenLimit"),
                            family="Google" if "gemini" in item["name"].lower() else None,
                            metadata={
                                "capability_source": "provider_methods_and_name_rules",
                                "output_token_limit": item.get("outputTokenLimit"),
                            },
                        )
                    )
                    if len(result) > self.policy.max_models:
                        raise ProviderError(self.name, "catalog_limit_exceeded")
                token = data.get("nextPageToken")
                if not token:
                    return result
                if token in seen:
                    raise ProviderError(self.name, "catalog_pagination_cycle")
                seen.add(token)
            except (KeyError, TypeError, ValueError):
                raise ProviderError(self.name, "invalid_catalog") from None
        raise ProviderError(self.name, "catalog_page_limit_exceeded")

    def payload(self, request: GenRequest) -> dict[str, Any]:
        contents = []
        system = []
        for message in request.messages:
            role = message.get("role")
            content = message.get("content")
            if not isinstance(content, str) or role not in {"system", "user", "assistant"}:
                raise ProviderError(self.name, "unsupported_message_format")
            part = {"text": content}
            if role == "system":
                system.append(part)
            else:
                contents.append(
                    {"role": "model" if role == "assistant" else "user", "parts": [part]}
                )
        config: dict[str, Any] = {"maxOutputTokens": request.max_tokens}
        if request.temperature is not None:
            config["temperature"] = request.temperature
        if request.json_mode:
            config["responseMimeType"] = "application/json"
        body: dict[str, Any] = {"contents": contents, "generationConfig": config}
        if system:
            body["systemInstruction"] = {"parts": system}
        return body

    def parse(self, data: dict[str, Any]) -> Chunk:
        candidates = data.get("candidates") or []
        if not candidates:
            raise ProviderError(self.name, "blocked_or_empty_response")
        candidate = candidates[0]
        parts = (candidate.get("content") or {}).get("parts") or []
        usage = data.get("usageMetadata") or {}
        # Include billed reasoning tokens in output consumption when reported.
        output = usage.get("candidatesTokenCount")
        thoughts = usage.get("thoughtsTokenCount")
        if thoughts is not None:
            output = (output or 0) + thoughts
        return Chunk(
            text="".join(part.get("text", "") for part in parts if not part.get("thought")),
            tokens_in=usage.get("promptTokenCount"),
            tokens_out=output,
            finish_reason=candidate.get("finishReason"),
        )

    async def generate(self, request: GenRequest) -> GenResult:
        started = time.perf_counter()
        data, limits = await self.json(
            "POST", self.path(request.model_id, "generateContent"), json=self.payload(request)
        )
        try:
            result = self.parse(data)
            return GenResult(
                **result.model_dump(exclude={"rate_limit"}),
                latency_ms=(time.perf_counter() - started) * 1000,
                rate_limit=limits,
            )
        except (TypeError, ValueError, KeyError):
            raise ProviderError(self.name, "invalid_response") from None

    async def stream(self, request: GenRequest) -> AsyncIterator[Chunk]:
        completed = False
        async with aclosing(
            self.events(
                self.path(request.model_id, "streamGenerateContent") + "?alt=sse",
                self.payload(request),
            )
        ) as events:
            async for data, limits in events:
                try:
                    result = self.parse(data)
                    result.rate_limit = limits
                    completed = completed or result.finish_reason is not None
                    yield result
                except (TypeError, ValueError, KeyError):
                    raise ProviderError(self.name, "invalid_stream") from None
        if not completed:
            raise ProviderError(self.name, "truncated_stream")

    async def embed(self, model_id: str, texts: list[str]) -> EmbedResult:
        started = time.perf_counter()
        requests = [
            {
                "model": "models/" + model_id.removeprefix("models/"),
                "content": {"parts": [{"text": text}]},
            }
            for text in texts
        ]

        async def counted_tokens() -> int | None:
            try:
                counted, _ = await self.json(
                    "POST",
                    self.path(model_id, "countTokens"),
                    json={"contents": [{"parts": [{"text": texts[0]}]}]},
                )
            except ProviderError:
                return None
            value = counted.get("totalTokens")
            return value if isinstance(value, int) and value >= 0 else None

        call = self.json(
            "POST", self.path(model_id, "batchEmbedContents"), json={"requests": requests}
        )
        if len(texts) == 1:
            (data, limits), tokens_in = await asyncio.gather(call, counted_tokens())
        else:
            data, limits = await call
            tokens_in = None
        try:
            vectors = [item["values"] for item in data["embeddings"]]
            if len(vectors) != len(texts):
                raise ProviderError(self.name, "invalid_embeddings")
            return EmbedResult(
                vectors=vectors,
                tokens_in=tokens_in,
                usage_source="provider_count_tokens" if tokens_in is not None else None,
                latency_ms=(time.perf_counter() - started) * 1000,
                rate_limit=limits,
            )
        except (KeyError, TypeError, ValueError):
            raise ProviderError(self.name, "invalid_embeddings") from None

    async def describe(
        self, model_id: str, image: bytes, mime: str, prompt: str, max_tokens: int
    ) -> GenResult:
        started = time.perf_counter()
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": prompt},
                        {
                            "inlineData": {
                                "mimeType": mime,
                                "data": base64.b64encode(image).decode(),
                            }
                        },
                    ],
                }
            ],
            "generationConfig": {"maxOutputTokens": max_tokens},
        }
        data, limits = await self.json("POST", self.path(model_id, "generateContent"), json=payload)
        try:
            chunk = self.parse(data)
            return GenResult(
                **chunk.model_dump(exclude={"rate_limit"}),
                latency_ms=(time.perf_counter() - started) * 1000,
                rate_limit=limits,
            )
        except (KeyError, TypeError, ValueError):
            raise ProviderError(self.name, "invalid_vision_response") from None
