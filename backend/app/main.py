"""FastAPI factory with nonblocking initialization and managed shutdown."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pymongo.errors import PyMongoError
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware

from app.api.errors import ApiError, error_response
from app.api.middleware import RequestMiddleware
from app.api.routes_admin import router as admin_router
from app.api.routes_analytics import router as analytics_router
from app.api.routes_auth import router as auth_router
from app.api.routes_benchmark import router as benchmark_router
from app.api.routes_compat import router as compat_router
from app.api.routes_feedback import router as feedback_router
from app.api.routes_health import router as health_router
from app.api.routes_infer import router as inference_router
from app.api.routes_jobs import router as jobs_router
from app.api.routes_kb import router as kb_router
from app.api.routes_orchestration import router as orchestration_router
from app.api.routes_providers import router as provider_router
from app.api.routes_reports import router as reports_router
from app.api.routes_tools import router as tools_router
from app.api.routes_traces import router as trace_router
from app.config import Settings
from app.core.shadow import run as run_shadow_jobs
from app.core.telemetry import worker as run_telemetry
from app.eval.benchmark import worker as run_benchmarks
from app.eval.calibration import worker as run_calibration
from app.jobs.runner import run as run_kb_jobs
from app.providers.base import ProviderError
from app.services import Services
from app.utils.logging import configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    configuration = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        configure_logging(configuration.log_level)
        services = Services(configuration)
        application.state.services = services
        tasks = [
            asyncio.create_task(services.maintain_database(), name="database-maintenance"),
            asyncio.create_task(services.runtime.monitor(), name="runtime-monitor"),
            asyncio.create_task(services.maintain_providers(), name="provider-discovery"),
            asyncio.create_task(run_kb_jobs(services), name="kb-ingestion"),
            asyncio.create_task(run_shadow_jobs(services), name="shadow-evaluation"),
            asyncio.create_task(run_benchmarks(services), name="benchmark-evaluation"),
            asyncio.create_task(run_calibration(services), name="calibration-retraining"),
            asyncio.create_task(run_telemetry(services), name="langfuse-mirror"),
        ]
        structlog.get_logger().info(
            "application_started", rss_bytes=services.runtime.snapshot()["rss_bytes"]
        )
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with suppress(asyncio.CancelledError):
                    await task
            await services.close()
            structlog.get_logger().info(
                "application_stopped", rss_bytes=services.runtime.snapshot()["rss_bytes"]
            )

    application = FastAPI(
        title="NeuroRoute",
        version="0.1.0",
        lifespan=lifespan,
        description="Traceable text inference, adaptive graphs, streaming and provider management.",
        redirect_slashes=False,
    )

    @application.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError) -> Any:
        return error_response(request, exc.status, exc.code, exc.message, exc.headers)

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> Any:
        return error_response(
            request, 422, "validation_error", "Request data does not match the documented schema."
        )

    @application.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> Any:
        if getattr(request.state, "body_limit_exceeded", False):
            return error_response(
                request, 413, "payload_too_large", "Request exceeds the configured limit."
            )
        return error_response(
            request,
            exc.status_code,
            f"http_{exc.status_code}",
            "The HTTP request could not be processed.",
            exc.headers,
        )

    @application.exception_handler(PyMongoError)
    async def database_error(request: Request, exc: PyMongoError) -> Any:
        structlog.get_logger().warning("database_request_failed", error_type=type(exc).__name__)
        return error_response(
            request,
            503,
            "database_unavailable",
            "Database is temporarily unavailable.",
            {"Retry-After": str(request.app.state.services.runtime.settings.retry_after_seconds)},
        )

    application.include_router(health_router)
    application.include_router(admin_router)
    application.include_router(auth_router)
    application.include_router(reports_router)
    application.include_router(provider_router)
    application.include_router(inference_router)
    application.include_router(compat_router)
    application.include_router(feedback_router)
    application.include_router(trace_router)
    application.include_router(analytics_router)
    application.include_router(benchmark_router)
    application.include_router(orchestration_router)
    application.include_router(kb_router)
    application.include_router(jobs_router)
    application.include_router(tools_router)

    @application.exception_handler(ProviderError)
    async def provider_error(request: Request, exc: ProviderError) -> Any:
        return error_response(request, 503, exc.code, "Provider service is unavailable.")

    application.add_middleware(RequestMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=configuration.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Trace-ID", "Retry-After"],
    )
    return application


app = create_app()
