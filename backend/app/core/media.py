"""Bounded, sniffed media inputs; no user file path or persistent media bytes."""

import asyncio
import io
import time
import wave
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.core.budget import Budget
from app.core.events import EventSink
from app.core.policy import ResolvedPolicy
from app.providers.base import Capability, GenResult, ProviderError, STTResult
from app.services import Services
from app.tools.settings import ToolSettings


@dataclass(frozen=True)
class MediaInput:
    image: bytes | None = None
    image_mime: str | None = None
    audio: bytes | None = None
    audio_mime: str | None = None


def check_image(data: bytes, mime: str, settings: ToolSettings) -> None:
    if not data or len(data) > settings.image_max_bytes:
        raise ValueError("invalid_image_size")
    signatures = {
        "image/png": data.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/jpeg": data.startswith(b"\xff\xd8\xff"),
        "image/webp": data.startswith(b"RIFF") and data[8:12] == b"WEBP",
    }
    if not signatures.get(mime):
        raise ValueError("invalid_image_signature")
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > 20_000_000:
                raise ValueError("image_pixels_exceeded")
            image.verify()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("invalid_image") from exc


def check_audio(data: bytes, mime: str, settings: ToolSettings) -> None:
    if not data or len(data) > settings.audio_max_bytes:
        raise ValueError("invalid_audio_size")
    signatures = {
        "audio/wav": data.startswith(b"RIFF") and data[8:12] == b"WAVE",
        "audio/x-wav": data.startswith(b"RIFF") and data[8:12] == b"WAVE",
        "audio/mpeg": data.startswith(b"ID3")
        or data[:2] in {b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"},
        "audio/flac": data.startswith(b"fLaC"),
        "audio/ogg": data.startswith(b"OggS"),
        "audio/webm": data.startswith(b"\x1a\x45\xdf\xa3"),
        "audio/mp4": data[4:8] == b"ftyp",
        "audio/x-m4a": data[4:8] == b"ftyp",
    }
    if not signatures.get(mime):
        raise ValueError("invalid_audio_signature")
    if mime in {"audio/wav", "audio/x-wav"}:
        try:
            with wave.open(io.BytesIO(data), "rb") as source:
                if (
                    source.getnchannels() not in {1, 2}
                    or source.getframerate() < 8000
                    or source.getframerate() > 192000
                    or source.getnframes() <= 0
                    or source.getnframes() / source.getframerate() > 600
                ):
                    raise ValueError("invalid_audio_format")
        except (wave.Error, EOFError) as exc:
            raise ValueError("invalid_audio_format") from exc


async def prepare(
    services: Services,
    media: MediaInput,
    question: str,
    policy: ResolvedPolicy,
    budget: Budget,
    events: EventSink,
    records: list[dict[str, Any]],
    price_cost: Callable[[dict[str, Any], int | None, int | None], dict[str, Any]],
) -> list[dict[str, str]]:
    config = services.tools
    context = []
    for kind, data, mime, provider, model, capability in [
        (
            "stt",
            media.audio,
            media.audio_mime,
            config.stt_provider,
            config.stt_model,
            Capability.AUDIO_STT,
        ),
        (
            "vision_describe",
            media.image,
            media.image_mime,
            config.vision_provider,
            config.vision_model,
            Capability.VISION,
        ),
    ]:
        if data is None:
            continue
        if (
            not provider
            or not model
            or not policy.permits(provider)
            or not services.registry.eligible(provider, model, capability)
        ):
            raise ProviderError(provider or kind, "media_model_unavailable")
        model_info = dict(services.registry.models[(provider, model)])
        tokens = config.media_input_token_prior + (
            policy.max_tokens if kind == "vision_describe" else 0
        )
        cost = None
        if kind == "vision_describe" and (
            model_info.get("price_source")
            and model_info.get("price_in_per_mtok") is not None
            and model_info.get("price_out_per_mtok") is not None
        ):
            cost = (
                config.media_input_token_prior * model_info["price_in_per_mtok"]
                + (policy.max_tokens if kind == "vision_describe" else 0)
                * model_info["price_out_per_mtok"]
            ) / 1_000_000
        await budget.reserve(tokens, cost, budget.settings.cold_latency_ms)
        record: dict[str, Any] = {
            "node_id": kind,
            "type": kind,
            "provider": provider,
            "model_id": model,
            "status": "running",
            "tokens_in": None,
            "tokens_out": None,
            "estimate": {"tokens": tokens, "cost_usd_eq": cost, "tokens_source": "media_prior"},
        }
        records.append(record)
        await events.emit(
            "node_started", {"node_id": kind, "type": kind, "provider": provider, "model_id": model}
        )
        started = time.perf_counter()
        try:
            async with asyncio.timeout(
                min(config.media_timeout_seconds, budget.remaining_ms() / 1000)
            ):
                if kind == "stt":
                    result: GenResult | STTResult = await services.registry.transcribe(
                        provider, model, data, mime or ""
                    )
                    value = result.text
                else:
                    result = await services.registry.describe(
                        provider,
                        model,
                        data,
                        mime or "",
                        config.vision_prompt + " " + question,
                        policy.max_tokens,
                    )
                    value = result.text
            if not value.strip():
                raise ProviderError(provider, "empty_media_result")
            if len(value) > config.media_context_characters:
                value = value[: config.media_context_characters]
            record.update(
                status="ok",
                tokens_in=getattr(result, "tokens_in", None),
                tokens_out=getattr(result, "tokens_out", None),
                output_length=len(result.text),
            )
            context.append({"type": kind, "text": value})
        except ProviderError as exc:
            record["status"] = "failed"
            record["error"] = {"code": exc.code, "http_status": exc.status}
            raise
        except TimeoutError:
            record["status"] = "failed"
            record["error"] = {"code": "media_timeout"}
            raise
        except BaseException:
            record["status"] = "failed"
            record["error"] = {"code": "media_interrupted"}
            raise
        finally:
            record["latency_ms"] = (time.perf_counter() - started) * 1000
            record.update(price_cost(model_info, record["tokens_in"], record["tokens_out"]))
            usage = (
                record["tokens_in"] + record["tokens_out"]
                if record["tokens_in"] is not None and record["tokens_out"] is not None
                else None
            )
            await budget.settle(tokens, cost, usage, record["cost_usd_eq"])
            await events.emit(
                "node_finished",
                {
                    "node_id": kind,
                    "status": record["status"],
                    "tokens_in": record["tokens_in"],
                    "tokens_out": record["tokens_out"],
                    "cost_usd_eq": record["cost_usd_eq"],
                },
            )
    return context
