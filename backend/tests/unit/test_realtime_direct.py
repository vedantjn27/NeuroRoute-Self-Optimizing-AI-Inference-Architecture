"""Realtime makes one configured text-model call without adaptive routing."""

from unittest.mock import Mock

import pytest

from app.providers.base import Chunk, GenResult
from tests.unit.test_foundation import client as _foundation_client
from tests.unit.test_inference import setup

client = _foundation_client


def realtime(services):
    headers, body = setup(services)
    body.pop("provider")
    body.pop("model_id")
    body["policy"] = {"mode": "realtime", "max_tokens": 96}
    services.registry.models[("groq", "openai/gpt-oss-20b")] = {
        "price_in_per_mtok": 0.1,
        "price_out_per_mtok": 0.2,
        "price_source": "fixture",
        "context_window": 8192,
    }
    services.registry.eligible = Mock(return_value=True)
    return headers, body


def test_realtime_preview_shows_single_direct_call_without_provider_call(client):
    session, services = client
    headers, body = realtime(services)
    response = session.post("/v1/plan", headers=headers, json=body)
    assert response.status_code == 200
    data = response.json()
    assert data["features"]["route_path"] == "provider_direct"
    assert data["plan"]["reason"] == "realtime_direct_call"
    assert [node["type"] for node in data["plan"]["nodes"]] == ["generate"]
    assert data["plan"]["nodes"][0]["candidates"][0]["model_id"] == "openai/gpt-oss-20b"
    services.registry.generate.assert_not_awaited()
    services.kb.has_matching_source.assert_not_awaited()


def test_realtime_run_calls_only_configured_model_and_records_direct_trace(client):
    session, services = client
    headers, body = realtime(services)
    response = session.post("/v1/infer", headers=headers, json=body)
    assert response.status_code == 200
    data = response.json()
    assert data["answer"] == "Measured answer"
    assert data["model_id"] == "openai/gpt-oss-20b"
    assert data["confidence"]["score"] is None
    assert data["totals"]["nodes_run"] == 1
    called = services.registry.generate.await_args
    assert called.args[0] == "groq"
    assert called.args[1].model_id == "openai/gpt-oss-20b"
    saved = services.traces.record.await_args.args[0]
    assert saved["features"]["route_path"] == "provider_direct"
    assert [node["type"] for node in saved["nodes"]] == ["generate"]
    services.kb.has_matching_source.assert_not_awaited()
    services.bandit.observe_trace.assert_not_awaited()


def test_realtime_stream_sends_tokens_and_done(client):
    session, services = client
    headers, body = realtime(services)

    async def streamed(_provider, _request):
        yield Chunk(text="Fast ")
        yield Chunk(text="answer", tokens_in=4, tokens_out=2, finish_reason="stop")

    services.registry.stream = streamed
    response = session.post("/v1/infer/stream", headers=headers, json=body)
    assert response.status_code == 200
    assert "event: token" in response.text
    assert "event: done" in response.text
    assert "Fast answer" in response.text
    saved = services.traces.record.await_args.args[0]
    assert saved["output"]["text"] == "Fast answer"
    services.registry.generate.assert_not_awaited()


@pytest.mark.parametrize(
    "extra",
    [
        {"search_knowledge": True},
        {"doc_ids": ["document"]},
        {"tool": {"name": "calculator", "expression": "2+2"}},
        {"policy": {"mode": "realtime", "require_citations": True}},
        {"policy": {"mode": "realtime", "min_confidence": 0.9}},
    ],
)
def test_realtime_rejects_requests_that_need_other_processing(client, extra):
    session, services = client
    headers, body = realtime(services)
    response = session.post("/v1/infer", headers=headers, json={**body, **extra})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "realtime_text_only"
    services.registry.generate.assert_not_awaited()


def test_realtime_unavailable_does_not_silently_switch_models(client):
    session, services = client
    headers, body = realtime(services)
    services.registry.eligible = Mock(return_value=False)
    response = session.post("/v1/infer", headers=headers, json=body)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "realtime_model_unavailable"
    services.registry.generate.assert_not_awaited()


def test_realtime_empty_answer_records_failure(client):
    session, services = client
    headers, body = realtime(services)
    services.registry.generate.return_value = GenResult(text="", latency_ms=8)
    response = session.post("/v1/infer", headers=headers, json=body)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "realtime_empty_response"
    saved = services.traces.record.await_args.args[0]
    assert saved["status"] == "failed"
    assert saved["nodes"][0]["status"] == "failed"


def test_realtime_unexpected_provider_error_records_failure(client):
    session, services = client
    headers, body = realtime(services)
    services.registry.generate.side_effect = RuntimeError("provider detail")
    response = session.post("/v1/infer", headers=headers, json=body)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "realtime_provider_error"
    saved = services.traces.record.await_args.args[0]
    assert saved["status"] == "failed"
