"""Independent verification, missing signals and enforced policy regressions."""

from unittest.mock import AsyncMock

from app.core import orchestration
from app.core.confidence import Calibrator, Judgment, combine, model_family, signals_from_judgment
from app.core.nodes.verify import question_with_media
from app.core.policy import orchestration_defaults
from app.providers.base import GenResult, ProviderError
from tests.unit.test_foundation import client as _client
from tests.unit.test_inference import setup

client = _client


def independent(services):
    services.registry.models[("groq", "test-model")]["family"] = "OpenAI"
    services.registry.models[("gemini", "judge-model")] = {
        "family": "Google",
        "price_in_per_mtok": 2,
        "price_out_per_mtok": 4,
        "price_source": "fixture",
    }


def test_missing_signals_are_null_and_not_assumed_zero():
    settings = orchestration_defaults()
    signals = signals_from_judgment(Judgment(agrees=True), [])
    result = combine(signals, settings)
    assert result["raw_signals"]["grounding"] is None
    assert result["raw_signals"]["logprob_conf"] is None
    assert result["score"] is not None
    assert result["calibrated"] is False
    assert model_family({}) is None


def test_validated_calibrator_is_distinguished_from_cold_prior():
    settings = orchestration_defaults()
    model = Calibrator(
        version=3,
        status="validated",
        weights={"verifier_agreement": 2},
        bias=0,
        sample_size=100,
        expected_calibration_error=0.05,
    )
    result = combine({"verifier_agreement": 1.0}, settings, model)
    assert result["calibrated"] is True
    assert result["calibrator_version"] == 3


def test_grounding_requires_citation_in_answer():
    judgment = Judgment.model_validate(
        {
            "agrees": True,
            "claims": [{"supported": True, "cited_chunk_ids": ["doc:0"]}],
        }
    )
    signals = signals_from_judgment(judgment, [{"chunk_id": "doc:0"}], set())
    assert signals["grounding"] == 0


def test_required_verifier_accepts_and_records_plan_extension(client):
    session, services = client
    headers, body = setup(services)
    independent(services)
    body["policy"]["min_confidence"] = 0.9
    services.registry.generate = AsyncMock(
        side_effect=[
            GenResult(text="Answer", tokens_in=10, tokens_out=3, latency_ms=1),
            GenResult(
                text='{"agrees":true,"claims":[]}', tokens_in=20, tokens_out=10, latency_ms=1
            ),
        ]
    )
    services.registry.generate_routed = services.registry.generate
    data = session.post("/v1/infer", headers=headers, json=body).json()
    assert data["answer"] == "Answer"
    assert data["provider"] == "groq"
    assert data["abstained"] is False
    assert data["confidence"]["score"] >= 0.9
    trace = services.traces.complete.call_args.args[0]
    assert trace["plan_versions"][-1]["created_by"] == "escalation"
    assert trace["nodes"][-1]["type"] == "verify_llm"
    assert trace["escalations"][0]["chosen_action"] == "add_verifier"


def test_verifier_uses_second_model_after_model_quota_limit(client):
    session, services = client
    headers, body = setup(services)
    independent(services)
    services.registry.models[("gemini", "judge-z")] = {
        **services.registry.models[("gemini", "judge-model")],
    }
    body["policy"]["min_confidence"] = 0.9
    services.registry.generate.side_effect = [
        GenResult(text="Answer", tokens_in=10, tokens_out=3, latency_ms=1),
        ProviderError("gemini", "http_error", 429),
        GenResult(text='{"agrees":true,"claims":[]}', tokens_in=20, tokens_out=10, latency_ms=1),
    ]
    services.registry.generate_routed = services.registry.generate
    data = session.post("/v1/infer", headers=headers, json=body).json()
    assert data["status"] == "ok"
    trace = services.traces.complete.call_args.args[0]
    verifier_calls = [node for node in trace["nodes"] if node["node_id"] == "verify_1"]
    assert [node["status"] for node in verifier_calls] == ["failed", "ok"]
    assert verifier_calls[0]["model_id"] != verifier_calls[1]["model_id"]


def test_risk_disagreement_abstains_without_answer(client):
    session, services = client
    headers, body = setup(services)
    independent(services)
    body["text"] = "Give me medical advice"
    services.registry.generate = AsyncMock(
        side_effect=[
            GenResult(text="Unsafe answer", tokens_in=10, tokens_out=3, latency_ms=1),
            GenResult(
                text='{"agrees":false,"claims":[]}', tokens_in=20, tokens_out=10, latency_ms=1
            ),
        ]
    )
    services.registry.generate_routed = services.registry.generate
    data = session.post("/v1/infer", headers=headers, json=body).json()
    assert data["abstained"] is True
    assert not data["answer"]
    assert data["reason"] == "verification_threshold_not_met"


def test_cross_family_retry_records_realized_gain(client):
    session, services = client
    headers, body = setup(services)
    independent(services)
    body.pop("provider")
    body.pop("model_id")
    body["policy"]["min_confidence"] = 0.9
    services.registry.generate = AsyncMock(
        side_effect=[
            GenResult(text="First answer", tokens_in=10, tokens_out=3, latency_ms=1),
            GenResult(
                text='{"agrees":false,"claims":[]}', tokens_in=10, tokens_out=8, latency_ms=1
            ),
            GenResult(text="Second answer", tokens_in=10, tokens_out=3, latency_ms=1),
            GenResult(text='{"agrees":true,"claims":[]}', tokens_in=10, tokens_out=8, latency_ms=1),
        ]
    )
    services.registry.generate_routed = services.registry.generate
    data = session.post("/v1/infer", headers=headers, json=body).json()
    assert data["answer"] == "Second answer"
    assert data["abstained"] is False
    trace = services.traces.complete.call_args.args[0]
    assert data["provider"] == next(
        node["provider"] for node in trace["nodes"] if node["node_id"] == "upgrade_1"
    )
    assert len(trace["plan_versions"]) == 3
    assert trace["escalations"][-1]["realized_gain"] > 0
    assert trace["escalations"][-1]["expected_gain"] is None
    services.outcomes.record_escalation.assert_awaited_once()


def test_negative_observed_gain_stops_retry(client):
    session, services = client
    headers, body = setup(services)
    independent(services)
    body.pop("provider")
    body.pop("model_id")
    body["policy"]["min_confidence"] = 0.9
    services.outcomes.expected.return_value = {
        "gain": -0.1,
        "cost_usd_eq": 0.001,
        "sample_size": 5,
    }
    services.registry.generate = AsyncMock(
        side_effect=[
            GenResult(text="First answer", tokens_in=10, tokens_out=3, latency_ms=1),
            GenResult(
                text='{"agrees":false,"claims":[]}', tokens_in=10, tokens_out=8, latency_ms=1
            ),
        ]
    )
    services.registry.generate_routed = services.registry.generate
    data = session.post("/v1/infer", headers=headers, json=body).json()
    assert data["abstained"] is True
    assert services.registry.generate.await_count == 2
    services.outcomes.record_escalation.assert_not_awaited()


def test_required_verification_respects_budget_before_cloud_call(client):
    session, services = client
    headers, body = setup(services)
    independent(services)
    body["policy"]["min_confidence"] = 0.9
    body["policy"]["max_total_tokens"] = 40
    data = session.post("/v1/infer", headers=headers, json=body).json()
    assert data["abstained"] is True
    services.registry.generate.assert_not_called()


def test_required_verification_holds_sse_answer_tokens(client):
    session, services = client
    headers, body = setup(services)
    independent(services)
    body["policy"]["min_confidence"] = 0.9
    services.registry.generate = AsyncMock(
        side_effect=[
            GenResult(text="Answer", tokens_in=10, tokens_out=3, latency_ms=1),
            GenResult(text='{"agrees":true,"claims":[]}', tokens_in=10, tokens_out=8, latency_ms=1),
        ]
    )
    services.registry.generate_routed = services.registry.generate
    response = session.post("/v1/infer/stream", headers=headers, json=body)
    assert response.status_code == 200
    assert "event: token" not in response.text
    assert "event: confidence_updated" in response.text
    assert "event: done" in response.text


def test_required_citations_reject_semantically_unsupported_claim(client, monkeypatch):
    session, services = client
    headers, body = setup(services)
    independent(services)
    body["policy"]["require_citations"] = True
    body["doc_ids"] = ["owned-document"]
    monkeypatch.setattr(
        orchestration,
        "retrieve_chunks",
        AsyncMock(
            return_value=[
                {
                    "chunk_id": "owned-document:0",
                    "doc_id": "owned-document",
                    "text": "NeuroRoute routes inference.",
                    "score": 0.9,
                }
            ]
        ),
    )
    services.registry.generate = AsyncMock(
        side_effect=[
            GenResult(
                text="It guarantees perfect accuracy [owned-document:0].",
                tokens_in=10,
                tokens_out=10,
                latency_ms=1,
            ),
            GenResult(
                text='{"agrees":true,"claims":[{"supported":false,'
                '"cited_chunk_ids":["owned-document:0"]}]}',
                tokens_in=20,
                tokens_out=15,
                latency_ms=1,
            ),
        ]
    )
    services.registry.generate_routed = services.registry.generate
    data = session.post("/v1/infer", headers=headers, json=body).json()
    assert data["abstained"] is True
    assert data["confidence"]["raw_signals"]["grounding"] == 0
    assert data["reason"] == "verification_threshold_not_met"


def test_unknown_family_is_skipped_for_required_verification(client):
    session, services = client
    headers, body = setup(services)
    independent(services)
    body.pop("provider")
    body.pop("model_id")
    body["policy"]["min_confidence"] = 0.9
    services.registry.models[("groq", "unknown-family")] = {
        "price_in_per_mtok": 2,
        "price_out_per_mtok": 4,
        "price_source": "fixture",
    }
    services.registry.stats[services.registry.state_key("groq", "unknown-family")] = {
        "ok": 100,
        "errors": 0,
        "latency_ewma_ms": 0.0001,
    }
    services.registry.generate = AsyncMock(
        side_effect=[
            GenResult(text="Answer", tokens_in=10, tokens_out=3, latency_ms=1),
            GenResult(text='{"agrees":true,"claims":[]}', tokens_in=10, tokens_out=8, latency_ms=1),
        ]
    )
    services.registry.generate_routed = services.registry.generate
    data = session.post("/v1/infer", headers=headers, json=body).json()
    assert data["abstained"] is False
    trace = services.traces.complete.call_args.args[0]
    assert trace["nodes"][0]["model_id"] != "unknown-family"


def test_verification_question_includes_audio_transcript():
    question = question_with_media(
        "Answer the transcribed request.",
        [{"type": "stt", "text": "What is my college name? B&M Institute of Technology."}],
    )
    assert "Audio transcript: What is my college name? B&M Institute of Technology." in question
