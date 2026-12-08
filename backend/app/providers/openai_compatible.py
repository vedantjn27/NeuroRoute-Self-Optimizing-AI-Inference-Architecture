"""OpenAI-compatible generation and streaming with measured usage."""

import time
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Any

from app.providers.base import (
    Chunk,
    EmbedResult,
    GenRequest,
    GenResult,
    ModelInfo,
    Provider,
    ProviderError,
)
from app.providers.transport import Transport


class OpenAICompatibleProvider(Transport, Provider):
    async def request_json(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        data, _ = await self.json(method, path, json=payload)
        return data

    def payload(self, request: GenRequest, stream: bool = False) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": request.model_id,
            "messages": request.messages,
            "max_tokens": request.max_tokens,
            "stream": stream,
        }
        if stream:
            body["stream_options"] = {"include_usage": True}
        if request.temperature is not None:
            body["temperature"] = request.temperature
        if request.json_mode:
            body["response_format"] = {"type": "json_object"}
        return body

    async def list_models(self) -> list[ModelInfo]:
        data, _ = await self.json("GET", "/models")
        try:
            return [
                ModelInfo(
                    provider=self.name,
                    model_id=item["id"],
                    context_window=item.get("context_window"),
                    metadata={"capability_source": "unknown"},
                )
                for item in data["data"][: self.policy.max_models]
            ]
        except (KeyError, TypeError, ValueError):
            raise ProviderError(self.name, "invalid_catalog") from None

    async def generate(self, request: GenRequest) -> GenResult:
        started = time.perf_counter()
        data, limits = await self.json("POST", "/chat/completions", json=self.payload(request))
        try:
            choice = data["choices"][0]
            text = choice["message"].get("content")
            if not isinstance(text, str):
                raise ProviderError(self.name, "missing_text")
            usage = data.get("usage") or {}
            return GenResult(
                text=text,
                tokens_in=usage.get("prompt_tokens"),
                tokens_out=usage.get("completion_tokens"),
                finish_reason=choice.get("finish_reason"),
                logprobs=choice.get("logprobs"),
                latency_ms=(time.perf_counter() - started) * 1000,
                rate_limit=limits,
            )
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderError(self.name, "invalid_response") from None

    async def stream(self, request: GenRequest) -> AsyncIterator[Chunk]:
        completed = False
        async with aclosing(
            self.events("/chat/completions", self.payload(request, True))
        ) as events:
            async for data, limits in events:
                try:
                    usage = data.get("usage") or {}
                    choices = data.get("choices") or []
                    choice = choices[0] if choices else {}
                    finish = choice.get("finish_reason")
                    completed = completed or finish is not None
                    yield Chunk(
                        text=choice.get("delta", {}).get("content") or "",
                        finish_reason=finish,
                        tokens_in=usage.get("prompt_tokens"),
                        tokens_out=usage.get("completion_tokens"),
                        rate_limit=limits,
                    )
                except (KeyError, IndexError, TypeError, ValueError):
                    raise ProviderError(self.name, "invalid_stream") from None
        if not completed:
            raise ProviderError(self.name, "truncated_stream")

    async def embed(self, model_id: str, texts: list[str]) -> EmbedResult:
        started = time.perf_counter()
        data, limits = await self.json(
            "POST", "/embeddings", json={"model": model_id, "input": texts}
        )
        try:
            items = sorted(data["data"], key=lambda item: item["index"])
            if [item["index"] for item in items] != list(range(len(texts))):
                raise ProviderError(self.name, "invalid_embeddings")
            return EmbedResult(
                vectors=[item["embedding"] for item in items],
                tokens_in=(data.get("usage") or {}).get("prompt_tokens"),
                latency_ms=(time.perf_counter() - started) * 1000,
                rate_limit=limits,
            )
        except (KeyError, TypeError, ValueError):
            raise ProviderError(self.name, "invalid_embeddings") from None
