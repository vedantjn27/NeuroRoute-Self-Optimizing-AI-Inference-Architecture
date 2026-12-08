"""Inference durability, honest accounting and tenant boundary regressions."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from pymongo.errors import ConnectionFailure

from app.core.inference import reference_cost
from app.providers.base import GenResult, ProviderError
from tests.unit.test_foundation import authorize
from tests.unit.test_foundation import client as _foundation_client

client = _foundation_client


def setup(services):
    headers = authorize(services, "user")
    services.traces.record = AsyncMock()
    services.traces.record_replay_input = AsyncMock()
    services.traces.complete = AsyncMock()
    services.outcomes.expected = AsyncMock(
        return_value={
            "gain": None,
            "cost_usd_eq": None,
            "sample_size": 0,
        }
    )
    services.outcomes.record_escalation = AsyncMock()
    services.bandit.observe_trace = AsyncMock(return_value={"arms_pulled": []})
    services.events.append = AsyncMock()
    services.orchestration.cold_latency_ms = 0.001
    services.registry.eligible = Mock(return_value=True)
    services.registry.models = {
        ("groq", "test-model"): {
            "price_in_per_mtok": 2,
            "price_out_per_mtok": 4,
            "price_source": "test-source",
        }
    }
    services.registry.generate = AsyncMock(
        return_value=GenResult(
            text="Measured answer",
            tokens_in=100,
            tokens_out=50,
            latency_ms=12,
            finish_reason="stop",
        )
    )
    services.registry.generate_routed = services.registry.generate
    body = {
        "text": "Explain routing",
        "provider": "groq",
        "model_id": "test-model",
        "policy": {"max_tokens": 64, "max_latency_ms": 1000},
    }
    return headers, body


def test_success_persists_trace_before_call_and_before_response(client):
    session, services = client
    headers, body = setup(services)

    async def generate(*args):
        services.traces.record.assert_awaited_once()
        return GenResult(text="answer", tokens_in=100, tokens_out=50, latency_ms=12)

    services.registry.generate.side_effect = generate
    response = session.post("/v1/infer", headers=headers, json=body)
    assert response.status_code == 200
    data = response.json()
    assert data["totals"]["cost_usd_eq"] == 0.0004
    assert data["confidence"]["score"] is None
    assert data["trace_id"] == response.headers["x-trace-id"]
    saved = services.traces.complete.call_args.args[0]
    assert saved["tenant_id"] == "test-tenant"
    assert saved["output"]["text"] == "answer"
    assert saved["nodes"][0]["reference_prices"]["source"] == "test-source"


def test_simple_direct_groq_request_uses_configured_low_reasoning(client):
    session, services = client
    headers, body = setup(services)
    body["text"] = "What is a cache hit? Answer in one sentence."
    body["model_id"] = "openai/gpt-oss-20b"
    services.registry.models[("groq", body["model_id"])] = services.registry.models.pop(
        ("groq", "test-model")
    )
    response = session.post("/v1/infer", headers=headers, json=body)
    assert response.status_code == 200
    request = services.registry.generate_routed.await_args.args[1]
    assert request.reasoning_effort == "low"
    saved = services.traces.complete.call_args.args[0]
    assert saved["nodes"][0]["reasoning_effort"] == "low"


@pytest.mark.parametrize("stage", ["record", "complete"])
def test_persistence_failure_never_returns_success(client, stage):
    session, services = client
    headers, body = setup(services)
    getattr(services.traces, stage).side_effect = ConnectionFailure("private-db-detail")
    response = session.post("/v1/infer", headers=headers, json=body)
    assert response.status_code == 503
    assert "private-db-detail" not in response.text
    if stage == "record":
        services.registry.generate.assert_not_called()


def test_provider_failure_trace_and_public_error_are_sanitized(client):
    session, services = client
    headers, body = setup(services)
    services.registry.generate.side_effect = ProviderError("groq", "http_error", 429)
    response = session.post("/v1/infer", headers=headers, json=body)
    assert response.status_code == 503
    saved = services.traces.complete.call_args.args[0]
    assert saved["status"] == "failed"
    assert saved["nodes"][0]["error"]["http_status"] == 429
    assert saved["totals"]["tokens_out"] is None
    assert saved["totals"]["cost_usd_eq"] is None
    assert saved["totals"]["reported_usage"]["tokens_out"] == {
        "value": 0,
        "reported_calls": 0,
        "total_calls": len(saved["nodes"]),
    }


def test_deadline_cancels_call_and_persists_failure(client):
    session, services = client
    headers, body = setup(services)

    async def wait(*args):
        await asyncio.Event().wait()

    services.registry.generate.side_effect = wait
    body["policy"]["max_latency_ms"] = 1
    response = session.post("/v1/infer", headers=headers, json=body)
    assert response.status_code == 504
    assert services.traces.complete.call_args.args[0]["status"] == "failed"


def test_usage_missing_and_truncated_answer_are_honest(client):
    session, services = client
    headers, body = setup(services)
    services.registry.generate.return_value = GenResult(
        text="partial", latency_ms=1, finish_reason="length"
    )
    response = session.post("/v1/infer", headers=headers, json=body).json()
    assert response["status"] == "degraded"
    assert response["totals"]["tokens_in"] is None
    assert response["totals"]["cost_reason"] == "usage_unreported"


@pytest.mark.parametrize(
    "extra",
    [
        {"image": "image-data"},
        {"policy": {"unknown_option": True}},
        {"text": "   "},
    ],
)
def test_unimplemented_options_rejected_without_provider_call(client, extra):
    session, services = client
    headers, body = setup(services)
    assert session.post("/v1/infer", headers=headers, json={**body, **extra}).status_code == 422
    services.registry.generate.assert_not_called()


def test_trace_read_enforces_tenant_even_for_admin(client):
    session, services = client
    headers = authorize(services)
    services.traces.find_owned = AsyncMock(return_value=None)
    response = session.get("/v1/traces/other-tenant-trace", headers=headers)
    assert response.status_code == 404
    services.traces.find_owned.assert_awaited_once_with("other-tenant-trace", "test-tenant")
    services.traces.list_owned = AsyncMock(return_value=[])
    assert session.get("/v1/traces?status=failed", headers=headers).status_code == 200
    services.traces.list_owned.assert_awaited_once_with("test-tenant", 0, 51, "failed")


def test_reference_cost_unknown_zero_and_partial_usage():
    assert reference_cost({}, 1, 2)["cost_usd_eq"] is None
    prices = {"price_in_per_mtok": 0, "price_out_per_mtok": 0, "price_source": "test"}
    assert reference_cost(prices, 1, 2)["cost_usd_eq"] == 0
    assert reference_cost(prices, 1, None)["cost_usd_eq"] is None


def test_openrouter_cannot_be_used_as_primary(client):
    session, services = client
    headers, body = setup(services)
    body["provider"] = "openrouter"
    services.registry.models[("openrouter", "test-model")] = {"fallback_only": True}
    response = session.post("/v1/infer", headers=headers, json=body)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "fallback_context_required"
    services.registry.generate_routed.assert_not_awaited()


def test_server_limit_rejected_before_upstream(client):
    session, services = client
    headers, body = setup(services)
    body["policy"]["max_tokens"] = services.settings.inference_max_output_tokens + 1
    assert session.post("/v1/infer", headers=headers, json=body).status_code == 422
    services.registry.generate.assert_not_called()
