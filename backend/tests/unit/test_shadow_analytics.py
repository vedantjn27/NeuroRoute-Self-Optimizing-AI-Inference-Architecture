"""Paired shadow labels and tenant analytics remain measured and bounded."""

from datetime import timedelta
from unittest.mock import AsyncMock, Mock

import pytest

from app.core.analytics import calibration, pathways, savings
from app.core.inference import InferenceRequest
from app.core.policy import orchestration_defaults
from app.core.shadow import PairVerdict, eligible_request, evaluate, quota_safe, selected_baseline
from app.db.repo_analytics import AnalyticsRepository
from app.db.repo_shadow import ShadowRepository
from app.providers.base import GenResult
from app.utils.time import utcnow
from tests.unit.test_foundation import authorize
from tests.unit.test_foundation import client as _client

client = _client


@pytest.mark.asyncio
async def test_interactive_pair_is_saved_without_duplicate_answers():
    repo = ShadowRepository.__new__(ShadowRepository)
    repo.traces = Mock(update_one=AsyncMock())
    await repo.record_interactive(
        "tenant",
        "trace",
        {
            "status": "judged",
            "adaptive": {"answer": "private answer", "quality": 0.8},
            "baseline": {"answer": "private baseline", "quality": 0.7},
        },
    )
    selector, update = repo.traces.update_one.await_args.args
    assert selector == {"tenant_id": "tenant", "trace_id": "trace", "kind": "inference"}
    assert update["$set"]["shadow"]["adaptive"] == {"quality": 0.8}
    assert update["$set"]["shadow"]["baseline"] == {"quality": 0.7}


def test_shadow_restricts_noncomparable_requests():
    settings = orchestration_defaults().model_copy(update={"shadow_sample_rate": 1.0})
    trace = {
        "status": "ok",
        "output": {"text": "Answer"},
        "input": {"has_image": False, "has_audio": False},
        "features": {},
    }
    assert eligible_request(InferenceRequest(text="Explain routing"), trace, settings)
    assert not eligible_request(
        InferenceRequest(text="Explain", doc_ids=["document"]), trace, settings
    )
    assert not eligible_request(
        InferenceRequest(text="Explain", provider="groq", model_id="x"), trace, settings
    )
    trace["features"] = {"retrieval_requested": True}
    assert not eligible_request(InferenceRequest(text="support window"), trace, settings)
    trace["features"] = {"risk_domains": ["medical"]}
    assert not eligible_request(InferenceRequest(text="medical advice"), trace, settings)


def test_shadow_guard_pauses_on_reported_low_quota(client):
    _, services = client
    quota = Mock()
    quota.snapshot.return_value = {"remaining_fraction": 0.05}
    services.registry.state = Mock(return_value=(Mock(), quota))
    assert not quota_safe(services, "groq", "live-model", 0.2)


def test_judge_verdict_rejects_conflicting_winner():
    with pytest.raises(ValueError):
        PairVerdict(score_a=0.8, score_b=0.2, winner="b", rationale="Conflicting")


@pytest.mark.asyncio
async def test_shadow_judges_randomized_pair_with_other_family(client, monkeypatch):
    _, services = client
    services.orchestration.comparison_baseline_model = "large-fixture"
    services.registry.eligible = Mock(return_value=True)
    services.registry.models = {
        ("groq", "large-fixture"): {
            "tier": "large",
            "family": "alpha",
            "context_window": 8192,
            "price_in_per_mtok": 2,
            "price_out_per_mtok": 4,
            "price_source": "fixture",
            "capabilities": ["text"],
        },
        ("groq", "small-fixture"): {"tier": "small", "family": "alpha"},
        ("gemini", "judge-fixture"): {
            "tier": "small",
            "family": "beta",
            "context_window": 8192,
            "price_in_per_mtok": 1,
            "price_out_per_mtok": 1,
            "price_source": "fixture",
            "capabilities": ["text", "json_mode"],
        },
    }
    monkeypatch.setattr("app.core.shadow.secrets.randbelow", lambda _: 0)
    services.registry.generate = AsyncMock(
        side_effect=[
            GenResult(text="Baseline answer", tokens_in=20, tokens_out=10, latency_ms=50),
            GenResult(
                text='{"score_a":0.8,"score_b":0.5,"winner":"a","rationale":"Better"}',
                tokens_in=30,
                tokens_out=20,
                latency_ms=25,
            ),
        ]
    )
    job = {
        "text": "Explain routing",
        "max_tokens": 64,
        "temperature": None,
        "adaptive_answer": "Adaptive answer",
        "adaptive_provider": "groq",
        "adaptive_model": "small-fixture",
        "adaptive_latency_ms": 35,
        "adaptive_tokens_in": 12,
        "adaptive_tokens_out": 8,
        "adaptive_cost_usd_eq": 0.000056,
    }
    assert selected_baseline(services, job["text"], 64) == ("groq", "large-fixture")
    services.orchestration.comparison_baseline_model = "missing-fixture"
    assert selected_baseline(services, job["text"], 64) is None
    services.orchestration.comparison_baseline_model = "large-fixture"
    outcome = await evaluate(services, job)
    assert outcome["status"] == "judged"
    assert outcome["judge"]["family"] == "beta"
    assert outcome["adaptive"]["quality"] == 0.8
    assert outcome["baseline"]["quality"] == 0.5
    assert outcome["verdict"]["winner"] == "adaptive"
    assert outcome["baseline"]["cost_usd_eq"] == 0.00008
    assert services.registry.generate.await_count == 2


@pytest.mark.asyncio
async def test_shadow_pauses_without_cross_family_judge(client):
    _, services = client
    services.orchestration.comparison_baseline_model = "large-fixture"
    services.registry.eligible = Mock(return_value=True)
    services.registry.models = {
        ("groq", "large-fixture"): {"tier": "large", "family": "alpha"},
        ("groq", "small-fixture"): {"tier": "small", "family": "alpha"},
    }
    services.registry.generate = AsyncMock()
    outcome = await evaluate(
        services,
        {
            "text": "Explain",
            "max_tokens": 64,
            "adaptive_provider": "groq",
            "adaptive_model": "small-fixture",
        },
    )
    assert outcome["status"] == "paused"
    services.registry.generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_interactive_comparison_keeps_both_answers_without_judge(client):
    _, services = client
    services.orchestration.comparison_baseline_model = "large-fixture"
    services.registry.eligible = Mock(return_value=True)
    services.registry.models = {
        ("groq", "large-fixture"): {
            "tier": "large",
            "family": "alpha",
            "context_window": 8192,
            "capabilities": ["text"],
        },
        ("groq", "small-fixture"): {"tier": "small", "family": "alpha"},
    }
    services.registry.generate = AsyncMock(
        return_value=GenResult(text="Baseline answer", tokens_in=20, tokens_out=10, latency_ms=50)
    )
    outcome = await evaluate(
        services,
        {
            "text": "Explain",
            "max_tokens": 64,
            "temperature": None,
            "adaptive_answer": "Adaptive answer",
            "adaptive_provider": "groq",
            "adaptive_model": "small-fixture",
            "adaptive_latency_ms": 35,
            "adaptive_tokens_in": 12,
            "adaptive_tokens_out": 8,
            "adaptive_cost_usd_eq": 0.000056,
        },
        include_answers=True,
        allow_unjudged_pair=True,
    )
    assert outcome["status"] == "unjudged"
    assert outcome["reason"] == "independent_judge_or_quota_unavailable"
    assert outcome["adaptive"]["answer"] == "Adaptive answer"
    assert outcome["baseline"]["answer"] == "Baseline answer"
    services.registry.generate.assert_awaited_once()


def test_savings_excludes_unknown_cost_and_requires_pairs():
    row = {
        "shadow": {
            "status": "judged",
            "adaptive": {
                "quality": 0.8,
                "latency_ms": 50,
                "tokens_in": 10,
                "tokens_out": 5,
                "cost_usd_eq": None,
            },
            "baseline": {
                "quality": 0.6,
                "latency_ms": 70,
                "tokens_in": 20,
                "tokens_out": 10,
                "cost_usd_eq": 0.1,
            },
        }
    }
    one = savings([row], 2, False)
    assert one["metrics"]["quality_delta"]["mean"] == pytest.approx(0.2)
    assert one["metrics"]["quality_delta"]["ci95"] is None
    two = savings([row, row], 2, False)
    assert two["metrics"]["quality_delta"]["mean"] == pytest.approx(0.2)
    assert two["metrics"]["cost_saved_usd_eq"]["mean"] is None
    assert two["metrics"]["latency_saved_ms"]["mean"] == 20


def test_recent_interactive_comparisons_have_readable_labels_and_unjudged_status():
    rows = [
        {
            "created_at": utcnow(),
            "input": {"text_preview": "Explain cache hit latency"},
            "shadow": {
                "source": "interactive_comparison",
                "mode": "eco",
                "status": "judged",
                "quality_delta": 0.1,
                "adaptive": {
                    "model_id": "small",
                    "quality": 0.9,
                    "latency_ms": 80,
                    "cost_usd_eq": 0.01,
                },
                "baseline": {
                    "model_id": "large",
                    "quality": 0.8,
                    "latency_ms": 100,
                    "cost_usd_eq": 0.02,
                },
            },
        },
        {
            "created_at": utcnow(),
            "input": {"text_preview": "Compare batching and caching"},
            "shadow": {
                "source": "interactive_comparison",
                "mode": "realtime",
                "status": "unjudged",
                "reason": "baseline_incomplete",
                "adaptive": {"model_id": "small"},
                "baseline": {"model_id": "large"},
            },
        },
    ]
    result = savings(rows, 20, False)
    assert result["paired_samples"] == 1
    assert result["eligible_shadow_jobs"] == 2
    assert result["joint_wins"] == 1
    assert result["recent_comparisons"][0]["label"] == "Cache Hit Latency"
    assert result["recent_comparisons"][0]["cost_saved_usd_eq"] == pytest.approx(0.01)
    assert result["recent_comparisons"][1]["quality_delta"] is None
    assert "trace_id" not in result["recent_comparisons"][0]
    assert result["by_mode"][0] == {
        "mode": "eco",
        "comparisons": 1,
        "quality_scored": 1,
        "joint_wins": 1,
        "quality_delta": pytest.approx(0.1),
        "latency_saved_ms": pytest.approx(20),
        "cost_saved_usd_eq": pytest.approx(0.01),
    }
    assert result["by_mode"][1]["mode"] == "realtime"
    assert result["by_mode"][1]["quality_scored"] == 0


def test_pathway_graph_and_feedback_calibration():
    rows = [
        {
            "trace_id": "one",
            "confidence": {"score": 0.8, "calibrator_version": None},
            "plan_versions": [
                {
                    "nodes": [
                        {"node_id": "a", "type": "generate"},
                        {"node_id": "b", "type": "fuse", "dependencies": ["a"]},
                    ]
                }
            ],
        },
        {
            "trace_id": "two",
            "confidence": {"score": 0.2, "calibrator_version": None},
            "plan_versions": [
                {
                    "nodes": [
                        {"node_id": "a", "type": "generate"},
                        {"node_id": "b", "type": "fuse", "dependencies": []},
                    ]
                }
            ],
        },
    ]
    assert len(pathways(rows, False)["items"]) == 2
    result = calibration(rows, {"one": 1, "two": -1}, False)
    assert result["sample_size"] == 2
    assert result["label_source"] == "explicit_tenant_feedback"
    assert result["ece"] == pytest.approx(0.2)


def test_analytics_endpoint_passes_authenticated_tenant(client):
    session, services = client
    headers = authorize(services, "user")
    services.analytics.traces_since = AsyncMock(
        return_value=(
            [
                {
                    "trace_id": "owned",
                    "status": "ok",
                    "created_at": utcnow() - timedelta(hours=1),
                    "totals": {
                        "latency_ms": 20,
                        "tokens_in": 10,
                        "tokens_out": 5,
                        "cost_usd_eq": 0.1,
                    },
                }
            ],
            False,
        )
    )
    response = session.get("/v1/analytics/overview", headers=headers)
    assert response.status_code == 200
    assert response.json()["requests"] == 1
    assert services.analytics.traces_since.call_args.args[0] == "test-tenant"
    services.analytics.shadow_counts = AsyncMock(return_value={"done": 1})
    savings_response = session.get("/v1/analytics/savings", headers=headers)
    assert savings_response.status_code == 200
    assert savings_response.json()["job_status_counts"] == {"done": 1}
    assert (
        savings_response.json()["metrics"]["quality_delta"]["reason"]
        == "insufficient_paired_samples"
    )
    paths = session.app.openapi()["paths"]
    assert all(
        "/v1/analytics/" + suffix in paths
        for suffix in (
            "overview",
            "savings",
            "models",
            "bandit",
            "calibration",
            "pathways",
            "timeseries",
        )
    )


@pytest.mark.asyncio
async def test_analytics_repository_limits_tenant_reads_and_excludes_answer_text():
    class Cursor:
        def sort(self, *args):
            return self

        def limit(self, size):
            assert size == 3
            return self

        def __aiter__(self):
            async def rows():
                for index in range(3):
                    yield {"trace_id": str(index)}

            return rows()

    traces = Mock()
    traces.find.return_value = Cursor()
    repository = AnalyticsRepository(
        {
            "traces": traces,
            "outcomes": Mock(),
            "bandit_state": Mock(),
            "feedback": Mock(),
            "shadow_jobs": Mock(),
        }
    )
    rows, truncated = await repository.traces_since("tenant-a", utcnow(), 2)
    assert len(rows) == 2 and truncated
    query, projection = traces.find.call_args.args
    assert query["tenant_id"] == "tenant-a"
    assert "input" not in projection and "output" not in projection


@pytest.mark.asyncio
async def test_shadow_result_is_staged_before_trace_and_input_cleanup():
    events = []

    async def update_job(query, change):
        events.append(("job", change))
        return Mock(matched_count=1)

    async def update_trace(query, change):
        events.append(("trace", change))
        return Mock(matched_count=1)

    jobs = Mock(update_one=AsyncMock(side_effect=update_job))
    traces = Mock(update_one=AsyncMock(side_effect=update_trace))
    repo = ShadowRepository({"shadow_jobs": jobs, "traces": traces})
    row = {"_id": "job", "lease_id": "lease", "tenant_id": "tenant", "trace_id": "trace"}
    assert await repo.finish(row, {"status": "judged", "quality_delta": 0.2})
    assert [kind for kind, _ in events] == ["job", "trace", "job"]
    assert events[0][1]["$set"]["status"] == "persisting"
    assert "text" in events[2][1]["$unset"]
