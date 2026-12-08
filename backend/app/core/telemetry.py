"""Optional Langfuse OTLP/HTTP JSON mirror of completed MongoDB traces."""

import asyncio
import hashlib
import json
from datetime import datetime, timedelta
from typing import Any

import httpx
import structlog

from app.services import Services

log = structlog.get_logger()


def attribute(key: str, value: str) -> dict[str, Any]:
    return {"key": key, "value": {"stringValue": value}}


def span_id(trace_id: str, name: str) -> str:
    return hashlib.sha256((trace_id + ":" + name).encode()).hexdigest()[:16]


def nanoseconds(timestamp: datetime) -> str:
    return str(int(timestamp.timestamp() * 1_000_000_000))


def payload(trace: dict[str, Any], preview: int) -> dict[str, Any]:
    trace_id = trace["trace_id"]
    created = trace["created_at"]
    completed = trace.get("completed_at") or created
    root = span_id(trace_id, "root")
    input_preview = (trace.get("input") or {}).get("text_preview") or ""
    output_preview = ((trace.get("output") or {}).get("text") or "")[:preview]
    root_attributes = [
        attribute("langfuse.trace.name", "inference"),
        attribute("langfuse.observation.type", "chain"),
        attribute("langfuse.observation.input", input_preview[:preview]),
        attribute("langfuse.observation.output", output_preview),
        attribute("langfuse.user.id", trace["tenant_id"]),
        attribute("langfuse.trace.metadata.status", trace["status"]),
        attribute(
            "langfuse.trace.metadata.policy_mode", (trace.get("policy") or {}).get("mode") or ""
        ),
        attribute("langfuse.trace.metadata.chaos", str(bool(trace.get("chaos"))).lower()),
    ]
    spans = [
        {
            "traceId": trace_id,
            "spanId": root,
            "name": "inference",
            "startTimeUnixNano": nanoseconds(created),
            "endTimeUnixNano": nanoseconds(completed),
            "attributes": root_attributes,
        }
    ]
    for index, node in enumerate(trace.get("nodes") or []):
        start = min(completed, created + timedelta(milliseconds=max(0, node.get("start_ms") or 0)))
        end = created + timedelta(
            milliseconds=max(
                node.get("start_ms") or 0, node.get("end_ms") or node.get("start_ms") or 0
            )
        )
        kind = node.get("type") or "node"
        observation_type = (
            "generation"
            if node.get("provider") not in {None, "internal"} and node.get("model_id")
            else "tool"
            if str(kind).startswith("tool_")
            else "span"
        )
        attributes = [
            attribute("langfuse.observation.type", observation_type),
            attribute("langfuse.observation.metadata.status", str(node.get("status") or "")),
            attribute("langfuse.observation.metadata.node_id", str(node.get("node_id") or "")),
        ]
        if node.get("model_id"):
            attributes.append(attribute("langfuse.observation.model.name", node["model_id"]))
        usage = {
            name: node[value]
            for name, value in (("input", "tokens_in"), ("output", "tokens_out"))
            if node.get(value) is not None
        }
        if usage:
            attributes.append(attribute("langfuse.observation.usage_details", json.dumps(usage)))
        if node.get("cost_usd_eq") is not None:
            attributes.append(
                attribute(
                    "langfuse.observation.metadata.reference_cost_usd_eq",
                    str(node["cost_usd_eq"]),
                )
            )
        if node.get("output_preview"):
            attributes.append(
                attribute("langfuse.observation.output", str(node["output_preview"])[:preview])
            )
        spans.append(
            {
                "traceId": trace_id,
                "spanId": span_id(trace_id, str(index)),
                "parentSpanId": root,
                "name": str(kind),
                "startTimeUnixNano": nanoseconds(start),
                "endTimeUnixNano": nanoseconds(min(completed, max(start, end))),
                "attributes": attributes,
            }
        )
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": [attribute("service.name", "neuroroute-backend")]},
                "scopeSpans": [{"scope": {"name": "neuroroute"}, "spans": spans}],
            }
        ]
    }


async def deliver(services: Services, trace: dict[str, Any]) -> None:
    settings = services.settings
    if not (
        settings.langfuse_public_key and settings.langfuse_secret_key and settings.langfuse_base_url
    ):
        return
    response = await services.http.post(
        settings.langfuse_base_url.rstrip("/") + "/api/public/otel/v1/traces",
        json=payload(trace, settings.trace_preview_characters),
        auth=(
            settings.langfuse_public_key.get_secret_value(),
            settings.langfuse_secret_key.get_secret_value(),
        ),
        headers={"x-langfuse-ingestion-version": "4"},
        timeout=services.orchestration.telemetry_timeout_seconds,
    )
    response.raise_for_status()


async def worker(services: Services) -> None:
    if not (services.settings.langfuse_public_key and services.settings.langfuse_secret_key):
        return
    while True:
        policy = services.orchestration
        if (
            services.database_ready
            and services.runtime.jobs_allowed.is_set()
            and services.runtime.running_jobs == 0
        ):
            try:
                row = await services.telemetry.lease(
                    policy.telemetry_lease_seconds, policy.telemetry_max_attempts
                )
                if row:
                    async with services.runtime.job_slot():
                        trace = await services.traces.find_owned(row["trace_id"], row["tenant_id"])
                        if trace is None:
                            await services.telemetry.finish(row, "missing_trace")
                        else:
                            try:
                                await deliver(services, trace)
                                await services.telemetry.finish(row, "sent")
                            except asyncio.CancelledError:
                                raise
                            except httpx.HTTPStatusError as exc:
                                await services.telemetry.finish(
                                    row,
                                    "failed"
                                    if exc.response.status_code in {401, 403}
                                    or row["attempts"] >= policy.telemetry_max_attempts
                                    else "queued",
                                    "http_" + str(exc.response.status_code),
                                )
                            except Exception as exc:
                                log.warning(
                                    "telemetry_delivery_failed", error_type=type(exc).__name__
                                )
                                await services.telemetry.finish(
                                    row,
                                    "queued"
                                    if row["attempts"] < policy.telemetry_max_attempts
                                    else "failed",
                                    type(exc).__name__,
                                )
                    continue
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("telemetry_worker_error", error_type=type(exc).__name__)
        await asyncio.sleep(policy.telemetry_poll_seconds)
