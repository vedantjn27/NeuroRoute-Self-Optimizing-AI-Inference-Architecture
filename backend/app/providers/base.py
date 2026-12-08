"""Provider-neutral contracts. Missing usage and pricing stay unknown."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat


class Capability(StrEnum):
    TEXT = "text"
    VISION = "vision"
    AUDIO_STT = "audio_stt"
    EMBED = "embed"
    JSON_MODE = "json_mode"
    TOOLS = "tools"
    LOGPROBS = "logprobs"


class ModelInfo(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    provider: str
    model_id: str
    capabilities: set[Capability] = Field(default_factory=set)
    context_window: int | None = None
    price_in_per_mtok: float | None = None
    price_out_per_mtok: float | None = None
    fallback_only: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)
    family: str | None = None


class GenRequest(BaseModel):
    model_id: str
    messages: list[dict[str, Any]]
    max_tokens: int = Field(gt=0)
    temperature: float | None = None
    json_mode: bool = False
    reasoning_effort: Literal["low", "medium", "high"] | None = None


class GenResult(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    text: str
    tokens_in: int | None = None
    tokens_out: int | None = None
    latency_ms: float
    rate_limit: dict[str, str] = Field(default_factory=dict)
    finish_reason: str | None = None
    logprobs: Any | None = None


class Chunk(BaseModel):
    text: str = ""
    tokens_in: int | None = None
    tokens_out: int | None = None
    finish_reason: str | None = None
    rate_limit: dict[str, str] = Field(default_factory=dict)


class EmbedResult(BaseModel):
    vectors: list[list[FiniteFloat]]
    tokens_in: int | None = None
    usage_source: str | None = None
    latency_ms: float
    rate_limit: dict[str, str] = Field(default_factory=dict)


class STTResult(BaseModel):
    text: str
    duration_seconds: float | None = None
    latency_ms: float
    rate_limit: dict[str, str] = Field(default_factory=dict)


class ProviderError(Exception):
    def __init__(
        self,
        provider: str,
        code: str,
        status: int | None = None,
        rate_limit: dict[str, str] | None = None,
    ) -> None:
        self.provider = provider
        self.code = code
        self.status = status
        self.rate_limit = rate_limit or {}
        super().__init__(f"{provider}: {code}")


class Provider(ABC):
    name: str

    @abstractmethod
    async def list_models(self) -> list[ModelInfo]: ...

    @abstractmethod
    async def generate(self, request: GenRequest) -> GenResult: ...

    @abstractmethod
    def stream(self, request: GenRequest) -> AsyncIterator[Chunk]: ...

    async def embed(self, model_id: str, texts: list[str]) -> EmbedResult:
        raise ProviderError(self.name, "embedding_not_supported")

    async def transcribe(self, model_id: str, audio: bytes, mime: str) -> STTResult:
        raise ProviderError(self.name, "transcription_not_supported")

    async def describe(
        self, model_id: str, image: bytes, mime: str, prompt: str, max_tokens: int
    ) -> GenResult:
        raise ProviderError(self.name, "vision_not_supported")
