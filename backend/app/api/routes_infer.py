"""Authenticated JSON and bounded SSE inference with disconnect cancellation."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import suppress
from typing import Any

import anyio
from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import ValidationError
from sse_starlette.sse import EventSourceResponse
from starlette.datastructures import UploadFile

from app.api.deps import ServicesDep, UserDep
from app.api.errors import ApiError
from app.core.inference import InferenceRequest, infer
from app.core.media import MediaInput, check_audio, check_image
from app.core.orchestration import run, validate_request
from app.core.plan_preview import preview
from app.db.models import Identity
from app.services import Services

router = APIRouter(prefix="/v1", tags=["inference"])

REQUEST_BODY = {
    "requestBody": {
        "content": {
            "application/json": {"schema": InferenceRequest.model_json_schema()},
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string"},
                        "policy": {"type": "string", "description": "JSON policy object"},
                        "doc_ids": {"type": "string", "description": "JSON array of document IDs"},
                        "tool": {"type": "string", "description": "JSON tool request"},
                        "stream": {"type": "string", "enum": ["true", "false"]},
                        "image": {"type": "string", "format": "binary"},
                        "audio": {"type": "string", "format": "binary"},
                    },
                }
            },
        }
    }
}


def stream_response(
    body: InferenceRequest,
    request: Request,
    services: Services,
    identity: Identity,
    media: MediaInput | None = None,
) -> EventSourceResponse:
    validate_request(services, body)
    settings = services.orchestration
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(settings.event_queue_size)
    disconnected = asyncio.Event()

    async def produce() -> None:
        try:
            await run(services, identity, request.state.trace_id, body, queue, disconnected, media)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if isinstance(exc, ApiError) and exc.event_emitted:
                return
            # A committed SSE response cannot switch to an HTTP JSON error.
            await queue.put(
                {
                    "event": "error",
                    "data": {
                        "code": exc.code if isinstance(exc, ApiError) else "inference_unavailable",
                        "message": "Inference could not complete.",
                        "trace_id": request.state.trace_id,
                    },
                }
            )

    async def generate() -> AsyncIterator[dict[str, Any]]:
        task = asyncio.create_task(produce(), name="inference-" + request.state.trace_id)
        try:
            while not task.done() or not queue.empty():
                item = asyncio.create_task(queue.get())
                try:
                    done, _ = await asyncio.wait({item, task}, return_when=asyncio.FIRST_COMPLETED)
                    if item in done:
                        event = item.result()
                        yield {**event, "data": json.dumps(event["data"], ensure_ascii=False)}
                    elif queue.empty():
                        break
                finally:
                    if not item.done():
                        item.cancel()
                        with suppress(asyncio.CancelledError):
                            await item
            await task
        finally:
            disconnected.set()
            task.cancel()
            # SSE runs inside an AnyIO cancellation scope. Shield only bounded cleanup,
            # not generation, so trace persistence can finish after a socket disconnect.
            with anyio.CancelScope(shield=True):
                with suppress(asyncio.CancelledError):
                    await task

    return EventSourceResponse(
        generate(),
        ping=settings.stream_ping_seconds,
        send_timeout=settings.stream_send_timeout_seconds,
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
    )


async def parse_body(
    request: Request, services: Services
) -> tuple[InferenceRequest, MediaInput | None]:
    content_type = request.headers.get("content-type", "").lower()
    if content_type.startswith("application/json"):
        try:
            return InferenceRequest.model_validate(await request.json()), None
        except (ValueError, ValidationError):
            raise ApiError(
                422, "validation_error", "Request data does not match the documented schema."
            ) from None
    if not content_type.startswith("multipart/form-data"):
        raise ApiError(415, "unsupported_media_type", "Use JSON or multipart form data.")
    async with request.form(max_files=2, max_fields=10) as form:
        if set(form.keys()) - {"text", "policy", "doc_ids", "stream", "image", "audio", "tool"}:
            raise ApiError(422, "validation_error", "Unknown multipart fields.")
        image_file, audio_file = form.get("image"), form.get("audio")
        if image_file is not None and not isinstance(image_file, UploadFile):
            raise ApiError(422, "invalid_image", "Image must be a file.")
        if audio_file is not None and not isinstance(audio_file, UploadFile):
            raise ApiError(422, "invalid_audio", "Audio must be a file.")
        if image_file is None and audio_file is None:
            raise ApiError(422, "missing_media", "Provide image or audio.")
        image = await image_file.read(services.tools.image_max_bytes + 1) if image_file else None
        audio = await audio_file.read(services.tools.audio_max_bytes + 1) if audio_file else None
        try:
            if image is not None and image_file:
                check_image(image, image_file.content_type or "", services.tools)
            if audio is not None and audio_file:
                check_audio(audio, audio_file.content_type or "", services.tools)
            policy = json.loads(str(form.get("policy", "{}")))
            doc_ids = json.loads(str(form.get("doc_ids", "[]")))
            tool = json.loads(str(form.get("tool", "null")))
            stream = str(form.get("stream", "false")).lower()
            if stream not in {"true", "false"}:
                raise ValueError("invalid_stream")
            text = form.get("text")
            if not isinstance(text, str) or not text.strip():
                text = (
                    services.tools.image_default_prompt
                    if image is not None
                    else services.tools.audio_default_prompt
                )
            body = InferenceRequest.model_validate(
                {
                    "text": text,
                    "policy": policy,
                    "doc_ids": doc_ids,
                    "tool": tool,
                    "stream": stream == "true",
                }
            )
        except (ValueError, ValidationError):
            raise ApiError(
                422, "validation_error", "Request data does not match the documented schema."
            ) from None
        return body, MediaInput(
            image=image,
            image_mime=image_file.content_type if image_file else None,
            audio=audio,
            audio_mime=audio_file.content_type if audio_file else None,
        )


@router.post("/infer", response_model=None, openapi_extra=REQUEST_BODY)
async def inference(
    request: Request, services: ServicesDep, identity: UserDep
) -> dict[str, Any] | Response:
    body, media = await parse_body(request, services)
    if body.stream:
        return stream_response(body, request, services, identity, media)
    return await infer(services, identity, request.state.trace_id, body, media)


@router.post("/infer/stream", response_model=None, openapi_extra=REQUEST_BODY)
async def inference_stream(request: Request, services: ServicesDep, identity: UserDep) -> Response:
    body, media = await parse_body(request, services)
    return stream_response(body, request, services, identity, media)


@router.post("/plan", openapi_extra=REQUEST_BODY)
async def plan_preview(
    request: Request, services: ServicesDep, identity: UserDep
) -> dict[str, Any]:
    body, media = await parse_body(request, services)
    validate_request(services, body)
    return await preview(services, identity, body, media)
