"""Streaming-safe request accounting, correlation and bounded admission."""

import time
from typing import cast

import structlog
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.errors import ApiError, error_response
from app.services import Services
from app.utils.ids import new_id
from app.utils.time import utcnow

log = structlog.get_logger()


class RequestMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        trace_id = new_id()
        request.state.trace_id = trace_id
        services = cast(Services, request.app.state.services)
        runtime = services.runtime
        created_at = utcnow()
        started = time.perf_counter()
        response_started = False
        status = 500
        counted = False
        protected = request.url.path.startswith("/v1/")
        # Keep diagnostics and remediation usable during memory pressure.
        work = protected and not request.url.path.startswith(("/v1/admin/", "/v1/analytics/"))
        runtime.inflight += 1
        tokens = structlog.contextvars.bind_contextvars(trace_id=trace_id)
        body_bytes = 0

        async def bounded_receive() -> Message:
            nonlocal body_bytes
            message = await receive()
            if message["type"] == "http.request":
                body_bytes += len(message.get("body", b""))
                if body_bytes > runtime.settings.max_request_bytes:
                    request.state.body_limit_exceeded = True
                    raise ApiError(
                        413, "payload_too_large", "Request exceeds the configured limit."
                    )
            return message

        async def observed_send(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                status = message["status"]
                response_started = True
                message["headers"] = [
                    *message.get("headers", []),
                    (b"x-trace-id", trace_id.encode()),
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                ]
            await send(message)

        try:
            limit = request.headers.get("content-length")
            if limit is not None:
                try:
                    length = int(limit)
                except ValueError as exc:
                    raise ApiError(
                        400, "invalid_content_length", "Invalid Content-Length."
                    ) from exc
                if length < 0:
                    raise ApiError(400, "invalid_content_length", "Invalid Content-Length.")
                if length > runtime.settings.max_request_bytes:
                    raise ApiError(
                        413, "payload_too_large", "Request exceeds the configured limit."
                    )
            if work:
                runtime.sample()
                if (
                    runtime.memory_pressure
                    or runtime.active_requests >= runtime.settings.max_inflight_requests
                ):
                    raise ApiError(
                        503,
                        "capacity_exceeded",
                        "Service capacity is temporarily limited.",
                        {"Retry-After": str(runtime.settings.retry_after_seconds)},
                    )
                runtime.active_requests += 1
                counted = True
            await self.app(scope, bounded_receive, observed_send)
        except Exception as exc:
            if not response_started:
                if isinstance(exc, ApiError):
                    response = error_response(
                        request, exc.status, exc.code, exc.message, exc.headers
                    )
                else:
                    log.error("request_failed", error_type=type(exc).__name__)
                    response = error_response(
                        request, 500, "internal_error", "The request could not be completed."
                    )
                await response(scope, receive, observed_send)
            else:
                # A committed stream cannot be replaced by a JSON response.
                log.error("stream_interrupted", error_type=type(exc).__name__)
                raise
        finally:
            if counted:
                runtime.active_requests -= 1
            runtime.inflight -= 1
            latency_ms = (time.perf_counter() - started) * 1000
            route = getattr(scope.get("route"), "path", "unmatched")
            log.info(
                "request_completed",
                method=request.method,
                route=route,
                status_code=status,
                latency_ms=latency_ms,
            )
            if protected:
                identity = getattr(request.state, "identity", None)
                await services.audit(
                    {
                        "trace_id": trace_id,
                        "kind": "http",
                        "created_at": created_at,
                        "tenant_id": identity.tenant_id if identity else None,
                        "api_key_id": identity.key_id if identity else None,
                        "status": "ok" if status < 400 else "failed",
                        "http": {"method": request.method, "route": route, "status_code": status},
                        "totals": {"latency_ms": latency_ms},
                        # No request bodies, auth headers, raw paths or query strings persisted.
                    }
                )
            structlog.contextvars.reset_contextvars(**tokens)
