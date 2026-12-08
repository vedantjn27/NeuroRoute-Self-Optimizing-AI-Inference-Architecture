"""Groq catalog metadata plus explicitly labelled configurable capability heuristics."""

import time
from typing import Any

from app.providers.base import Capability, GenRequest, ModelInfo, ProviderError, STTResult
from app.providers.openai_compatible import OpenAICompatibleProvider


class GroqProvider(OpenAICompatibleProvider):
    def payload(self, request: GenRequest, stream: bool = False) -> dict[str, Any]:
        body = super().payload(request, stream)
        if request.reasoning_effort is not None:
            if request.model_id not in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}:
                raise ProviderError(self.name, "reasoning_effort_unsupported")
            body["reasoning_effort"] = request.reasoning_effort
        return body

    async def list_models(self) -> list[ModelInfo]:
        data, _ = await self.json("GET", "/models")
        result = []
        try:
            for item in data["data"][: self.policy.max_models]:
                if item.get("active") is False:
                    continue
                name = item["id"].lower()
                owner = str(item.get("owned_by", "")).lower()
                capabilities: set[Capability] = set()
                if any(term.lower() in name for term in self.policy.groq_stt_terms):
                    capabilities.add(Capability.AUDIO_STT)
                elif owner in {value.lower() for value in self.policy.groq_text_owners} and not any(
                    term.lower() in name for term in self.policy.groq_excluded_terms
                ):
                    capabilities.add(Capability.TEXT)
                result.append(
                    ModelInfo(
                        provider=self.name,
                        model_id=item["id"],
                        capabilities=capabilities,
                        context_window=item.get("context_window"),
                        family=item.get("owned_by") or None,
                        metadata={"capability_source": "heuristic", "owner": item.get("owned_by")},
                    )
                )
            return result
        except (KeyError, TypeError, ValueError):
            raise ProviderError(self.name, "invalid_catalog") from None

    async def transcribe(self, model_id: str, audio: bytes, mime: str) -> STTResult:
        started = time.perf_counter()
        extension = {
            "audio/wav": "wav",
            "audio/x-wav": "wav",
            "audio/mpeg": "mp3",
            "audio/flac": "flac",
            "audio/ogg": "ogg",
            "audio/webm": "webm",
            "audio/mp4": "m4a",
            "audio/x-m4a": "m4a",
        }.get(mime)
        if extension is None:
            raise ProviderError(self.name, "unsupported_audio_media")
        data, limits = await self.json(
            "POST",
            "/audio/transcriptions",
            data={"model": model_id, "response_format": "verbose_json"},
            files={"file": ("audio." + extension, audio, mime)},
        )
        try:
            return STTResult(
                text=data["text"],
                duration_seconds=data.get("duration"),
                latency_ms=(time.perf_counter() - started) * 1000,
                rate_limit=limits,
            )
        except (KeyError, TypeError, ValueError):
            raise ProviderError(self.name, "invalid_transcription") from None
