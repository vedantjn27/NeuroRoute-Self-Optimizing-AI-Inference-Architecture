"""Langfuse mirror emits bounded real-trace OTLP spans without claiming billed cost."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr

from app.core.telemetry import deliver, payload


def trace() -> dict:
    created = datetime(2026, 12, 5, tzinfo=UTC)
    return {
        "trace_id": "a" * 32,
        "tenant_id": "tenant",
        "created_at": created,
        "completed_at": created + timedelta(seconds=2),
        "status": "ok",
        "input": {"text_preview": "example input"},
        "output": {"text": "example output"},
        "policy": {"mode": "balanced"},
        "nodes": [
            {
                "node_id": "generate",
                "type": "generate",
                "provider": "provider",
                "model_id": "discovered-model",
                "status": "ok",
                "start_ms": 100,
                "end_ms": 900,
                "tokens_in": 10,
                "tokens_out": 5,
                "cost_usd_eq": 0.001,
            }
        ],
    }


def test_otlp_payload_has_parented_generation_and_reference_cost_label():
    data = payload(trace(), 100)
    spans = data["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert len(spans) == 2
    assert spans[1]["parentSpanId"] == spans[0]["spanId"]
    attributes = {entry["key"]: entry["value"]["stringValue"] for entry in spans[1]["attributes"]}
    assert json.loads(attributes["langfuse.observation.usage_details"]) == {
        "input": 10,
        "output": 5,
    }
    assert attributes["langfuse.observation.metadata.reference_cost_usd_eq"] == "0.001"
    assert "langfuse.observation.cost_details" not in attributes


@pytest.mark.asyncio
async def test_delivery_targets_configured_langfuse_host_with_basic_auth():
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "cloud.langfuse.com"
        assert request.url.path == "/api/public/otel/v1/traces"
        assert request.headers["x-langfuse-ingestion-version"] == "4"
        assert request.headers["authorization"].startswith("Basic ")
        assert b"private-secret" not in request.content
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        services = SimpleNamespace(
            http=client,
            settings=SimpleNamespace(
                langfuse_public_key=SecretStr("public-key"),
                langfuse_secret_key=SecretStr("private-secret"),
                langfuse_base_url="https://cloud.langfuse.com",
                trace_preview_characters=100,
            ),
            orchestration=SimpleNamespace(telemetry_timeout_seconds=2),
        )
        await deliver(services, trace())
