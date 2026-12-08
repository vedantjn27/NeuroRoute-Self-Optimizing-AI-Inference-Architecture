"""Phase 11 scoring, calibration, source mapping, and replay boundaries."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.api.errors import ApiError
from app.api.routes_benchmark import (
    BenchmarkCreate,
    HuggingFaceSource,
    import_huggingface,
    pause_benchmark,
    resume_benchmark,
)
from app.api.routes_compat import CompareRequest, compare
from app.api.routes_traces import ReplayRequest, get_trace, replay_trace
from app.core.inference import InferenceRequest
from app.eval.benchmark import summarize, truth_score
from app.eval.calibration import fit
from tests.unit.test_foundation import identity


def test_benchmark_truth_and_small_sample_are_honest():
    assert truth_score("  42.0 ", "42") == 1
    assert truth_score("The answer is 42", "42") == 0
    rows = [
        {
            "category": "arithmetic",
            "result": {
                "status": "judged",
                "adaptive": {
                    "quality": 1,
                    "cost_usd_eq": 0.1,
                    "latency_ms": 10,
                    "tokens_in": 1,
                    "tokens_out": 1,
                },
                "baseline": {
                    "quality": 1,
                    "cost_usd_eq": 0.2,
                    "latency_ms": 20,
                    "tokens_in": 2,
                    "tokens_out": 2,
                },
            },
        }
    ]
    result = summarize(rows, 20)
    assert result["quality_retained_pct"] == 100
    assert result["paired_metrics"]["cost_saved_pct"]["ci95"] is None
    assert result["categories"]["arithmetic"]["judged"] == 1
    assert result["categories"]["arithmetic"]["quality_retained_pct"] == 100
    assert result["categories"]["arithmetic"]["paired_metrics"]["latency_saved_ms"]["samples"] == 1


@pytest.mark.asyncio
async def test_benchmark_state_routes_scope_changes_to_tenant():
    repo = SimpleNamespace(change_state=AsyncMock(side_effect=[{"status": "paused"}, None]))
    services = SimpleNamespace(benchmarks=repo)
    caller = SimpleNamespace(tenant_id="tenant-a")
    assert await pause_benchmark("run-a", services, caller) == {"status": "paused"}
    repo.change_state.assert_awaited_with("tenant-a", "run-a", "pause")
    with pytest.raises(ApiError) as error:
        await resume_benchmark("run-a", services, caller)
    assert error.value.status == 409


def test_calibration_requires_real_balanced_feedback():
    now = datetime.now(UTC)
    rows = [
        {
            "signals": {"verifier_agreement": float(i % 2)},
            "label": float(i % 2),
            "timestamp": now + timedelta(seconds=i),
        }
        for i in range(100)
    ]
    assert fit(rows[:10], 100, 1)["status"] == "insufficient_data"
    result = fit(rows, 100, 1)
    assert result["status"] == "validated"
    assert result["validation_count"] == 20
    assert "verifier_agreement" in result["weights"]


def test_ground_truth_strategy_requires_labels():
    with pytest.raises(ValueError):
        BenchmarkCreate.model_validate(
            {
                "items": [{"text": "question without answer"}],
                "judge_strategy": "ground_truth",
            }
        )


@pytest.mark.asyncio
async def test_compare_rejects_provider_restrictions_before_spending_quota():
    services = SimpleNamespace(runtime=SimpleNamespace(memory_pressure=False))
    request = SimpleNamespace(state=SimpleNamespace(trace_id="trace"))
    with pytest.raises(ApiError) as exc:
        await compare(
            CompareRequest(text="question", policy={"allow_providers": ["groq"]}),
            request,
            services,
            identity(),
        )
    assert exc.value.code == "compare_policy_unsupported"


@pytest.mark.asyncio
async def test_interactive_compare_uses_shared_answer_budget(monkeypatch):
    services = SimpleNamespace(
        runtime=SimpleNamespace(memory_pressure=False),
        orchestration=SimpleNamespace(compare_max_tokens=1536, shadow_quota_min_fraction=0.2,
                                      default_mode="balanced"),
        shadow_jobs=SimpleNamespace(record_interactive=AsyncMock()),
    )
    request = SimpleNamespace(state=SimpleNamespace(trace_id="comparison-trace"))
    monkeypatch.setattr(
        "app.api.routes_compat.selected_baseline", lambda *_: ("groq", "large-model")
    )
    monkeypatch.setattr("app.api.routes_compat.quota_safe", lambda *_: True)
    execute = AsyncMock(
        return_value={
            "status": "ok",
            "answer": "NeuroRoute answer",
            "provider": "groq",
            "model_id": "small-model",
            "trace_id": "comparison-trace",
            "totals": {"latency_ms": 50, "tokens_in": 10, "tokens_out": 20, "cost_usd_eq": 0.001},
        }
    )
    evaluate_pair = AsyncMock(
        return_value={"status": "unjudged", "reason": "independent_judge_or_quota_unavailable"}
    )
    monkeypatch.setattr("app.api.routes_compat.run", execute)
    monkeypatch.setattr("app.api.routes_compat.evaluate", evaluate_pair)
    result = await compare(
        CompareRequest(text="Who invented the light bulb?", policy={"mode": "realtime"}),
        request, services, identity()
    )
    assert execute.await_args.args[3].policy.max_tokens == 1536
    assert execute.await_args.args[3].policy.mode == "realtime"
    assert evaluate_pair.await_args.args[1]["max_tokens"] == 1536
    assert result["baseline"]["model_id"] == "large-model"
    assert result["mode"] == "realtime"
    assert services.shadow_jobs.record_interactive.await_args.args[2]["mode"] == "realtime"


@pytest.mark.asyncio
async def test_interactive_compare_records_incomplete_adaptive_run(monkeypatch):
    services = SimpleNamespace(
        runtime=SimpleNamespace(memory_pressure=False),
        orchestration=SimpleNamespace(compare_max_tokens=512, shadow_quota_min_fraction=0.2,
                                      default_mode="balanced"),
        shadow_jobs=SimpleNamespace(record_interactive=AsyncMock()),
    )
    request = SimpleNamespace(state=SimpleNamespace(trace_id="incomplete-trace"))
    monkeypatch.setattr(
        "app.api.routes_compat.selected_baseline", lambda *_: ("groq", "large-model")
    )
    monkeypatch.setattr("app.api.routes_compat.quota_safe", lambda *_: True)
    monkeypatch.setattr(
        "app.api.routes_compat.run",
        AsyncMock(
            return_value={
                "trace_id": "incomplete-trace",
                "status": "degraded",
                "answer": "partial",
                "provider": "groq",
                "model_id": "small-model",
            }
        ),
    )
    evaluate_pair = AsyncMock()
    monkeypatch.setattr("app.api.routes_compat.evaluate", evaluate_pair)
    result = await compare(
        CompareRequest(text="Three short points."), request, services, identity()
    )
    assert result["status"] == "unjudged"
    assert result["reason"] == "adaptive_incomplete"
    assert result["mode"] == "balanced"
    assert services.shadow_jobs.record_interactive.await_args.args[2]["mode"] == "balanced"
    evaluate_pair.assert_not_awaited()


@pytest.mark.asyncio
async def test_replay_is_tenant_scoped_and_uses_saved_request(monkeypatch):
    user = identity()
    trace = {"trace_id": "source", "tenant_id": user.tenant_id}
    services = SimpleNamespace(
        traces=SimpleNamespace(
            find_owned=AsyncMock(return_value=trace),
            replay_input=AsyncMock(return_value=InferenceRequest(text="original").model_dump()),
        )
    )
    execute = AsyncMock(return_value={"answer": "replayed"})
    monkeypatch.setattr("app.api.routes_traces.run", execute)
    request = SimpleNamespace(state=SimpleNamespace(trace_id="new-trace"))
    result = await replay_trace("source", ReplayRequest(), request, services, user)
    assert result["answer"] == "replayed"
    assert execute.await_args.args[3].text == "original"
    assert execute.await_args.kwargs["request_origin"]["source_trace_id"] == "source"
    services.traces.find_owned.return_value = None
    with pytest.raises(ApiError) as exc:
        await replay_trace("other", ReplayRequest(), request, services, user)
    assert exc.value.status == 404


@pytest.mark.asyncio
async def test_existing_trace_citations_gain_tenant_owned_source_names():
    user = identity()
    document = {
        "trace_id": "old",
        "output": {"citations": [{"chunk_id": "owned:0", "doc_id": "owned"}]},
    }
    services = SimpleNamespace(
        traces=SimpleNamespace(find_owned=AsyncMock(return_value=document)),
        kb=SimpleNamespace(get=AsyncMock(return_value={"name": "knowledge-source.pdf"})),
    )
    result = await get_trace("old", services, user)
    assert result["output"]["citations"][0]["source_name"] == "knowledge-source.pdf"
    services.kb.get.assert_awaited_once_with(user.tenant_id, "owned")


@pytest.mark.asyncio
async def test_huggingface_import_uses_explicit_columns_and_rejects_truncation():

    payload = {"rows": [{"row": {"question": "What is 2+2?", "answer": 4}, "truncated_cells": []}]}

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "datasets-server.huggingface.co"
        assert request.url.params["dataset"] == "org/data"
        return httpx.Response(200, json=payload)

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        services = SimpleNamespace(
            http=client,
            orchestration=SimpleNamespace(benchmark_max_items=50),
            settings=SimpleNamespace(inference_max_input_characters=1000),
        )
        source = HuggingFaceSource(
            dataset="org/data",
            config="default",
            split="test",
            count=1,
            text_column="question",
            expected_column="answer",
        )
        rows = await import_huggingface(services, source)
        assert rows[0].expected == "4"
        payload["rows"][0]["truncated_cells"] = ["question"]
        with pytest.raises(ApiError) as exc:
            await import_huggingface(services, source)
        assert exc.value.status == 422
