"""Graph execution, budgets, routing and SSE regressions with isolated provider fixtures."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock

import pytest

from app.core.budget import Budget, BudgetExceeded
from app.core.estimator import estimate
from app.core.inference import InferenceRequest
from app.core.orchestration import run
from app.core.plan_schema import Candidate, Node, Plan
from app.core.planner import compose, rank_candidates
from app.core.policy import RequestPolicy, orchestration_defaults
from app.core.validator import validate_plan
from app.providers.base import Chunk, GenResult, ProviderError
from app.providers.registry import Registry
from tests.unit.test_foundation import client as _foundation_client
from tests.unit.test_foundation import identity
from tests.unit.test_inference import setup

client = _foundation_client


def automatic(services, body):
    body.pop("provider", None)
    body.pop("model_id", None)
    for provider in ["groq", "gemini", "openrouter"]:
        services.registry.models[(provider, "test-model")] = {
            "price_in_per_mtok": 2,
            "price_out_per_mtok": 4,
            "price_source": "fixture",
        }
    services.registry.providers = {name: Mock() for name in ["groq", "gemini", "openrouter"]}
    services.registry.stats = {
        services.registry.state_key("groq", "test-model"): {
            "ok": 10,
            "errors": 0,
            "latency_ewma_ms": 0.001,
        }
    }
    return body


def test_plan_preview_marks_pending_retrieval_without_calls(client):
    session, services = client
    headers, body = setup(services)
    automatic(services, body)
    body["doc_ids"] = ["document-id"]
    response = session.post("/v1/plan", headers=headers, json=body)
    assert response.status_code == 200
    data = response.json()
    assert data["dry_run"] is True
    assert data["runtime_evidence_pending"] is True
    assert any(node["type"] == "retrieve" for node in data["plan"]["nodes"])
    services.registry.generate_routed.assert_not_called()
    services.traces.record.assert_not_called()


def test_preview_reports_mode_weights_and_filters_candidate_providers(client):
    session, services = client
    headers, body = setup(services)
    automatic(services, body)
    weights = []
    for mode in ("eco", "balanced", "accuracy"):
        body["policy"] = {"mode": mode, "allow_providers": ["groq"]}
        response = session.post("/v1/plan", headers=headers, json=body)
        assert response.status_code == 200
        data = response.json()
        assert data["routing_policy"]["mode"] == mode
        assert data["routing_policy"]["allow_providers"] == ["groq"]
        assert data["routing_policy"]["eligible_candidate_count"] == 1
        assert all(
            candidate["provider"] == "groq"
            for node in data["plan"]["nodes"]
            for candidate in node["candidates"]
        )
        weights.append(data["routing_policy"]["weights"])
    assert len({tuple(sorted(row.items())) for row in weights}) == 3


def test_preview_orders_openrouter_after_primary_models(client):
    session, services = client
    headers, body = setup(services)
    automatic(services, body)
    response = session.post("/v1/plan", headers=headers, json=body)
    assert response.status_code == 200
    candidates = response.json()["plan"]["nodes"][0]["candidates"]
    providers = [candidate["provider"] for candidate in candidates]
    assert "openrouter" in providers
    assert providers[-1] == "openrouter"
    assert providers[0] == "groq"


def test_preview_abstains_when_only_openrouter_is_eligible(client):
    session, services = client
    headers, body = setup(services)
    automatic(services, body)
    services.registry.models = {
        key: value for key, value in services.registry.models.items()
        if key[0] == "openrouter"
    }
    response = session.post("/v1/plan", headers=headers, json=body)
    assert response.status_code == 200
    assert response.json()["plan"]["nodes"][0]["type"] == "abstain"


def test_preview_plans_automatic_knowledge_search_without_document_selection(client):
    session, services = client
    headers, body = setup(services)
    automatic(services, body)
    body["search_knowledge"] = True
    response = session.post("/v1/plan", headers=headers, json=body)
    assert response.status_code == 200
    data = response.json()
    assert data["features"]["retrieval_requested"] is True
    assert any(node["type"] == "retrieve" for node in data["plan"]["nodes"])


def test_auto_knowledge_match_plans_retrieval_and_unmatched_question_stays_direct(client):
    session, services = client
    headers, body = setup(services)
    automatic(services, body)
    body["text"] = "What is the support window?"
    services.kb.has_matching_source.return_value = True
    matched = session.post("/v1/plan", headers=headers, json=body).json()
    assert matched["features"]["knowledge_reason"] == "indexed_source_match"
    assert any(node["type"] == "retrieve" for node in matched["plan"]["nodes"])

    body["text"] = "Who is the Father of Computers?"
    services.kb.has_matching_source.return_value = False
    direct = session.post("/v1/plan", headers=headers, json=body).json()
    assert direct["features"]["route_path"] == "direct"
    assert [node["type"] for node in direct["plan"]["nodes"]] == ["generate"]
    assert direct["plan"]["nodes"][0]["candidates"][0]["provider"] == "groq"


def test_direct_request_skips_estimator_embedding_and_verifier(client):
    session, services = client
    headers, body = setup(services)
    automatic(services, body)
    services.orchestration.estimator_enabled = True
    services.orchestration.estimator_provider = "groq"
    services.orchestration.estimator_model = "test-model"
    services.registry.embed = AsyncMock()
    response = session.post("/v1/infer", headers=headers, json=body)
    assert response.status_code == 200
    assert response.json()["confidence"]["reason"] == "not_independently_checked"
    saved = services.traces.complete.call_args.args[0]
    assert [node["type"] for node in saved["nodes"]] == ["generate"]
    services.registry.embed.assert_not_called()


def test_direct_request_can_choose_faster_large_model(client):
    session, services = client
    headers, body = setup(services)
    automatic(services, body)
    services.registry.models[("groq", "test-model")]["tier"] = "large"
    services.registry.models[("gemini", "test-model")]["tier"] = "small"
    result = session.post("/v1/infer", headers=headers, json=body).json()
    assert result["provider"] == "groq"
    assert services.registry.generate_routed.await_args.args[0] == "groq"


def test_short_numbered_request_uses_single_direct_call(client):
    session, services = client
    headers, body = setup(services)
    automatic(services, body)
    body["text"] = (
        "1. Define caching. 2. Define batching. 3. Give one short example of each."
    )
    result = session.post("/v1/infer", headers=headers, json=body)
    assert result.status_code == 200
    saved = services.traces.complete.call_args.args[0]
    assert saved["features"]["route_path"] == "direct"
    assert [node["type"] for node in saved["nodes"]] == ["generate"]


def test_small_output_budget_does_not_split_many_parts():
    settings = orchestration_defaults()
    policy = RequestPolicy(max_tokens=512).resolve(settings)
    candidates = [Candidate(provider="groq", model_id="fixture", score=0,
                            latency_ms=100, estimate_source="measured", reasons=[])]
    features = estimate("1. First. 2. Second. 3. Third.", settings)
    features.update({"independent_parts": ["First", "Second", "Third"],
                     "retrieved_chunks": [], "retrieval_planned": False,
                     "has_image": False, "has_audio": False, "tool_name": None})
    plan = compose("1. First. 2. Second. 3. Third.", features, candidates, policy, settings)
    assert [node.type for node in plan.nodes] == ["generate"]


def test_ranking_uses_measured_output_length_only_after_enough_calls():
    settings = orchestration_defaults().model_copy(
        update={"preferred_primary_provider": None}
    )
    registry = Mock()
    registry.models = {
        ("groq", "short-output"): {
            "price_in_per_mtok": 0.5, "price_out_per_mtok": 0.7,
            "price_source": "fixture",
        },
        ("gemini", "long-output"): {
            "price_in_per_mtok": 0.5, "price_out_per_mtok": 0.3,
            "price_source": "fixture",
        },
    }
    registry.eligible.return_value = True
    registry.state_key.side_effect = lambda provider, model: provider + "|" + model
    registry.expected_generation_latency.return_value = (500, True)
    registry.expected_output_tokens.side_effect = (
        lambda provider, model, input_tokens, max_tokens:
        Registry.expected_output_tokens(registry, provider, model, input_tokens, max_tokens)
    )
    registry.stats = {
        "groq|short-output": {
            "ok": 10, "errors": 0, "latency_ewma_ms": 500,
            "output_tokens_ewma": 50, "output_tokens_samples": 10,
        },
        "gemini|long-output": {
            "ok": 10, "errors": 0, "latency_ewma_ms": 500,
            "output_tokens_ewma": 500, "output_tokens_samples": 10,
        },
    }
    policy = RequestPolicy(mode="eco", max_tokens=512).resolve(settings)
    ranked = rank_candidates(registry, policy, settings, input_text="Explain cache hits.")
    assert ranked[0].model_id == "short-output"
    assert "observed_output_length" in ranked[0].reasons

    registry.stats["groq|short-output"]["output_tokens_samples"] = 2
    ranked = rank_candidates(registry, policy, settings, input_text="Explain cache hits.")
    assert ranked[0].model_id == "long-output"
    assert "output_limit_cost_prior" in ranked[1].reasons


def test_automatic_ranking_prefers_eligible_groq_before_other_providers():
    settings = orchestration_defaults()
    registry = Mock()
    registry.models = {
        ("gemini", "fast-model"): {},
        ("groq", "preferred-model"): {},
    }
    registry.eligible.return_value = True
    registry.state_key.side_effect = lambda provider, model: provider + "|" + model
    registry.expected_generation_latency.side_effect = (
        lambda provider, *_: (1000 if provider == "groq" else 100, True)
    )
    registry.expected_output_tokens.return_value = (50, True)
    registry.stats = {}
    policy = RequestPolicy(mode="balanced", max_tokens=128).resolve(settings)

    ranked = rank_candidates(registry, policy, settings, input_text="Explain routing.")
    assert ranked[0].provider == "groq"

    gemini_only = RequestPolicy(
        mode="balanced", max_tokens=128, allow_providers=["gemini"]
    ).resolve(settings)
    ranked = rank_candidates(registry, gemini_only, settings, input_text="Explain routing.")
    assert [candidate.provider for candidate in ranked] == ["gemini"]


@pytest.mark.parametrize(
    "policy,reason",
    [
        ({"device_profile": {"network": "offline"}}, "offline"),
        ({"require_citations": True}, "retrieval"),
        ({"min_confidence": 0.9}, "verification"),
        ({"allow_providers": []}, "no_eligible"),
    ],
)
def test_policy_abstention_does_not_call_cloud(client, policy, reason):
    session, services = client
    headers, body = setup(services)
    automatic(services, body)
    body["policy"].update(policy)
    data = session.post("/v1/infer", headers=headers, json=body).json()
    assert data["abstained"] is True
    assert reason in data["reason"]
    assert data["totals"]["tokens_in"] == 0
    services.registry.generate_routed.assert_not_called()


def test_automatic_fallback_is_traced_and_unknown_usage_not_hidden(client):
    session, services = client
    headers, body = setup(services)
    automatic(services, body)
    services.registry.generate_routed.side_effect = [
        ProviderError("groq", "http_error", 429),
        GenResult(text="alternate answer", tokens_in=10, tokens_out=2, latency_ms=1),
    ]
    data = session.post("/v1/infer", headers=headers, json=body).json()
    assert data["answer"] == "alternate answer"
    assert data["provider"] == "gemini"
    assert data["totals"]["tokens_in"] is None
    saved = services.traces.complete.call_args.args[0]
    assert [node["provider"] for node in saved["nodes"][:2]] == ["groq", "gemini"]
    assert [n["status"] for n in saved["nodes"]] == ["failed", "ok"]
    assert "fallback" in [call.args[0]["type"] for call in services.events.append.call_args_list]


def test_sse_tokens_match_persisted_answer_and_finish(client):
    session, services = client
    headers, body = setup(services)

    async def chunks(*args):
        yield Chunk(text="Hello ")
        yield Chunk(text="there", tokens_in=5, tokens_out=2, finish_reason="stop")

    services.registry.stream_routed = chunks
    response = session.post("/v1/infer/stream", headers=headers, json=body)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: token" in response.text and "event: done" in response.text
    saved = services.traces.complete.call_args.args[0]
    assert saved["output"]["text"] == "Hello there"
    assert saved["totals"]["tokens_out"] == 2


def test_partial_stream_never_splices_another_model(client):
    session, services = client
    headers, body = setup(services)
    automatic(services, body)
    calls = []

    async def chunks(provider, *args):
        calls.append(provider)
        yield Chunk(text="Partial")
        raise ProviderError(provider, "http_error", 503)

    services.registry.stream_routed = chunks
    response = session.post("/v1/infer/stream", headers=headers, json=body)
    assert calls == ["groq"]
    assert response.text.count("event: error") == 1
    assert "event: done" not in response.text
    saved = services.traces.complete.call_args.args[0]
    assert saved["output"]["text"] == "Partial"
    assert saved["output"]["partial"] is True


def test_structured_estimator_builds_parallel_branches_and_fusion(client):
    session, services = client
    headers, body = setup(services)
    automatic(services, body)
    body["text"] = "1. Explain queues\n2. Explain stacks"
    services.orchestration.fast_path_max_characters = 20
    services.orchestration.estimator_enabled = True
    services.orchestration.estimator_provider = "groq"
    services.orchestration.estimator_model = "test-model"
    body["policy"]["max_tokens"] = 576
    active = peak = 0

    async def generate(provider, request, *args):
        nonlocal active, peak
        if request.json_mode:
            text = json.dumps(
                {
                    "complexity": 0.7,
                    "ambiguity": 0.1,
                    "reasoning_depth": 2,
                    "needs_retrieval": False,
                    "risk_domains": [],
                    "independent_parts": ["Explain queues", "Explain stacks"],
                }
            )
        elif request.messages[0]["role"] == "system":
            assert peak == 2
            text = "Combined answer"
        else:
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
            active -= 1
            text = "Partial answer"
        return GenResult(text=text, tokens_in=10, tokens_out=5, latency_ms=1)

    services.registry.generate_routed.side_effect = generate
    data = session.post("/v1/infer", headers=headers, json=body).json()
    assert data["answer"] == "Combined answer"
    trace = services.traces.complete.call_args.args[0]
    assert len(trace["plan_versions"][0]["nodes"]) == 3
    assert trace["features"]["estimator_source"] == "blend"
    assert trace["totals"]["tokens_out"] == 20


async def test_parallel_reservations_cannot_overspend():
    defaults = orchestration_defaults()
    policy = RequestPolicy(max_total_tokens=100).resolve(defaults)
    budget = Budget(policy, defaults)
    results = await asyncio.gather(
        budget.reserve(60, 0, 1), budget.reserve(60, 0, 1), return_exceptions=True
    )
    assert sum(isinstance(r, BudgetExceeded) for r in results) == 1
    assert budget.tokens_reserved == 60


def test_validator_rejects_cycles_and_unknown_prices(client):
    _, services = client
    _, body = setup(services)
    settings = services.orchestration
    policy = RequestPolicy().resolve(settings)
    candidate = Candidate(
        provider="groq",
        model_id="test-model",
        score=0,
        latency_ms=1,
        estimate_source="prior",
        reasons=[],
    )
    bad = Plan(
        nodes=[
            Node(node_id="a", type="generate", dependencies=["b"], candidates=[candidate]),
            Node(node_id="b", type="generate", dependencies=["a"], candidates=[candidate]),
        ],
        output_node="b",
        reason="fixture",
    )
    with pytest.raises(ValueError, match="cycle"):
        validate_plan(bad, services.registry, policy, settings)
    services.registry.models[("groq", "test-model")] = {}
    plan = compose("question", estimate("question", settings), [candidate], policy, settings)
    policy.max_cost_usd_eq = 1
    with pytest.raises(ValueError, match="unknown_price"):
        validate_plan(plan, services.registry, policy, settings)


def test_cost_bound_filters_unknown_prices_before_selecting(client):
    session, services = client
    headers, body = setup(services)
    automatic(services, body)
    services.registry.models[("groq", "test-model")] = {}
    body["policy"]["max_cost_usd_eq"] = 0.1
    result = session.post("/v1/infer", headers=headers, json=body).json()
    assert result["provider"] == "gemini"
    assert services.registry.generate_routed.call_args.args[0] == "gemini"


def test_orchestration_settings_are_admin_only_and_versioned(client):
    from tests.unit.test_foundation import authorize

    session, services = client
    headers, _ = setup(services)
    assert session.get("/v1/admin/orchestration/settings", headers=headers).status_code == 403
    headers = authorize(services)
    services.orchestration_repo.replace = AsyncMock(return_value=None)
    result = session.put(
        "/v1/admin/orchestration/settings",
        headers=headers,
        json={"version": 1, "value": services.orchestration.model_dump()},
    )
    assert result.status_code == 409


async def test_disconnect_cancels_producer_and_finalizes_trace(client):
    _, services = client
    _, body = setup(services)
    started = asyncio.Event()
    closed = asyncio.Event()

    async def chunks(*args):
        try:
            started.set()
            yield Chunk(text="first")
            await asyncio.Event().wait()
        finally:
            closed.set()

    services.registry.stream_routed = chunks
    queue = asyncio.Queue(maxsize=1)
    disconnected = asyncio.Event()
    task = asyncio.create_task(
        run(
            services,
            identity(),
            "cancel-test",
            InferenceRequest.model_validate(body),
            queue,
            disconnected,
        )
    )
    # Drain lifecycle events until the upstream is open, then simulate disconnect.
    while not started.is_set():
        await asyncio.wait_for(queue.get(), 2)
    disconnected.set()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 2)
    assert closed.is_set()
    assert services.traces.complete.call_args.args[0]["budget"]["stop_reason"] == "cancelled"
