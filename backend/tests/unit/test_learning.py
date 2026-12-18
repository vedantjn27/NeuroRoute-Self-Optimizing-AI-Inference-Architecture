"""Phase 9 cache gates, measured memory, bandit reward and feedback isolation."""

from datetime import timedelta
from unittest.mock import AsyncMock, Mock

import numpy as np
import pytest

from app.core.bandit import FEATURES, Bandit, arm_id, fit, state_config_hash, ucb
from app.core.cache import acceptable, eligible, query_hash
from app.core.estimator import estimate
from app.core.inference import InferenceRequest
from app.core.plan_schema import Candidate, Node, Plan
from app.core.policy import RequestPolicy, orchestration_defaults
from app.db.repo_cache import CacheRepository
from app.db.repo_feedback import FeedbackRepository
from app.db.repo_query_memory import QueryMemoryRepository
from app.providers.base import EmbedResult
from app.utils.time import utcnow
from tests.unit.test_foundation import client as _client
from tests.unit.test_inference import setup

client = _client


def learning_fixture(services, body):
    body.pop("provider")
    body.pop("model_id")
    services.rag.embedding_provider = "gemini"
    services.rag.embedding_model = "embedding-fixture"
    services.rag.vector_dimensions = 3
    services.registry.models[("gemini", "embedding-fixture")] = {
        "price_in_per_mtok": 1,
        "price_source": "fixture",
    }
    services.registry.embed = AsyncMock(
        return_value=EmbedResult(
            vectors=[[0.1, 0.2, 0.3]],
            tokens_in=8,
            latency_ms=1,
        )
    )
    services.cache.exact = AsyncMock(return_value=None)
    services.cache.semantic = AsyncMock(return_value=[])
    services.cache.hit = AsyncMock()
    services.cache.save = AsyncMock()
    services.query_memory.neighbors = AsyncMock(return_value=[])
    services.query_memory.save = AsyncMock()


def test_cache_policy_and_uncalibrated_semantic_gate():
    settings = orchestration_defaults()
    body = InferenceRequest(text="What is 2 + 2?")
    policy = body.policy.resolve(settings)
    features = estimate(body.text, settings)
    assert eligible(body, policy, features, False, settings)
    row = {
        "answer": "4",
        "query_hash": query_hash(body.text),
        "numeric_tokens": ["2", "2"],
        "score": 0.99,
        "confidence": {
            "score": 0.95,
            "calibrated": False,
            "raw_signals": {"verifier_agreement": 1.0},
        },
    }
    assert acceptable(row, body.text, settings, semantic=False)
    assert not acceptable(row, "What is 2 + 3?", settings, semantic=True)
    assert not acceptable(row, body.text, settings, semantic=True)
    row["confidence"]["calibrated"] = True
    assert acceptable(row, body.text, settings, semantic=True)
    assert not eligible(
        InferenceRequest(text="latest price"),
        policy,
        estimate("latest price", settings),
        False,
        settings,
    )
    assert not eligible(
        InferenceRequest(text="medical advice"),
        policy,
        estimate("medical advice", settings),
        False,
        settings,
    )
    assert not eligible(
        body, RequestPolicy(require_citations=True).resolve(settings), features, False, settings
    )


def test_exact_cache_hit_skips_generation(client):
    session, services = client
    headers, body = setup(services)
    learning_fixture(services, body)
    services.cache.exact.return_value = {
        "_id": "cache-entry",
        "query_hash": query_hash(body["text"]),
        "answer": "Verified stored answer",
        "source_trace_id": "same-tenant-source",
        "confidence": {
            "score": 0.95,
            "calibrated": False,
            "raw_signals": {"verifier_agreement": 1.0},
        },
    }
    data = session.post("/v1/infer", headers=headers, json=body).json()
    assert data["status"] == "cached"
    assert data["answer"] == "Verified stored answer"
    assert data["cache"]["match_type"] == "exact"
    services.registry.generate.assert_not_called()
    services.registry.embed.assert_not_called()
    trace = services.traces.complete.call_args.args[0]
    assert trace["nodes"][-1]["type"] == "cache_lookup"


def test_measured_query_memory_blends_only_tenant_neighbors(client):
    session, services = client
    headers, body = setup(services)
    learning_fixture(services, body)
    body["text"] = (
        "Explain the tradeoffs among queueing strategies for a service with variable "
        "traffic, retries, and strict response deadlines. " * 3
    )
    expiry = utcnow() + timedelta(hours=1)
    services.query_memory.neighbors.return_value = [
        {"score": 0.91, "observed_difficulty": 0.8, "expires_at": expiry},
        {"score": 0.86, "observed_difficulty": 0.6, "expires_at": expiry},
    ]
    data = session.post("/v1/infer", headers=headers, json=body).json()
    assert data["abstained"] is False
    trace = services.traces.complete.call_args.args[0]
    assert trace["features"]["knn_reason"] == "measured_tenant_neighbors"
    assert trace["features"]["source_weights"]["knn"] > 0
    services.query_memory.save.assert_awaited_once()


def test_unknown_embedding_price_respects_request_cost_ceiling(client):
    session, services = client
    headers, body = setup(services)
    learning_fixture(services, body)
    body["text"] = (
        "Explain the tradeoffs among queueing strategies for a service with variable "
        "traffic, retries, and strict response deadlines. " * 3
    )
    body["policy"]["max_cost_usd_eq"] = 0.01
    services.registry.models[("gemini", "embedding-fixture")].pop("price_source")
    data = session.post("/v1/infer", headers=headers, json=body).json()
    assert data["abstained"] is False
    services.registry.embed.assert_not_called()
    trace = services.traces.complete.call_args.args[0]
    assert "query_embedding_unavailable" in trace["features"]["reasons"]


def test_feedback_requires_owned_completed_trace(client):
    session, services = client
    headers, _ = setup(services)
    services.traces.find_owned = AsyncMock(return_value=None)
    response = session.post(
        "/v1/feedback", headers=headers, json={"trace_id": "foreign", "rating": "up"}
    )
    assert response.status_code == 404
    services.traces.find_owned.return_value = {
        "kind": "inference",
        "status": "ok",
        "bandit": {"answer_action": "generate:1"},
    }
    services.feedback.upsert = AsyncMock()
    services.feedback.aggregate_rating = AsyncMock(return_value=1.0)
    services.bandit.feedback = AsyncMock(return_value=True)
    response = session.post(
        "/v1/feedback", headers=headers, json={"trace_id": "owned", "rating": "up"}
    )
    assert response.status_code == 200
    assert response.json()["reward_applied"] is True
    assert services.feedback.upsert.await_args.args[:3] == ("test-tenant", "owned", "test-key")


def test_discounted_linucb_replaces_delayed_reward_without_duplicate_pull():
    settings = orchestration_defaults()
    vector = np.ones(FEATURES).tolist()
    row = {
        "trace_id": "trace",
        "action": "generate:1",
        "context_vector": vector,
        "quality": 0.0,
        "quality_source": "independent_verifier",
        "cost_usd_eq": None,
        "latency_ms": 2.0,
        "mode_weights": {"cost": 0.0, "latency": 0.0},
    }
    before = fit([row], settings)
    after = fit([{**row, "feedback_rating": 1.0}], settings)
    assert before["pulls"] == after["pulls"] == 1
    assert before["labeled"] == after["labeled"] == 1
    assert sum(after["b"]) > sum(before["b"])
    assert ucb(after, np.ones(FEATURES), settings) > ucb(before, np.ones(FEATURES), settings)


@pytest.mark.parametrize(
    ("preferred_provider", "expected_model"),
    [(None, "second"), ("groq", "first")],
)
def test_bandit_learned_ranking_is_tenant_scoped(preferred_provider, expected_model):
    settings = orchestration_defaults().model_copy(
        update={"preferred_primary_provider": preferred_provider}
    )
    policy = RequestPolicy(max_tokens=64).resolve(settings)
    features = estimate("Explain routing", settings)
    registry = Mock()
    registry.quotas = {}
    registry.state_key.side_effect = lambda provider, model: provider + "|" + model
    first = Candidate(
        provider="groq",
        model_id="first",
        score=0,
        latency_ms=1,
        estimate_source="prior",
        reasons=[],
    )
    second = Candidate(
        provider="gemini",
        model_id="second",
        score=1,
        latency_ms=1,
        estimate_source="prior",
        reasons=[],
    )
    plan = Plan(
        nodes=[
            Node(node_id="generate", type="generate", candidates=[first, second], max_tokens=64)
        ],
        output_node="generate",
        reason="test",
    )
    bandit = Bandit(Mock())
    identity = np.eye(FEATURES).tolist()
    common = {
        "schema_version": 1,
        "config_hash": state_config_hash(settings),
        "A": identity,
        "labeled": 1,
    }
    bandit.states[arm_id("tenant-a", "groq", "first", "generate", 64, None)] = {
        **common,
        "b": np.zeros(FEATURES).tolist(),
    }
    bandit.states[arm_id("tenant-a", "gemini", "second", "generate", 64, None)] = {
        **common,
        "b": np.ones(FEATURES).tolist(),
    }
    bandit.rank_plan(plan, "tenant-a", features, policy, settings, registry, None)
    assert plan.nodes[0].candidates[0].model_id == expected_model
    assert arm_id("tenant-a", "gemini", "second", "generate", 64, None) != arm_id(
        "tenant-b", "gemini", "second", "generate", 64, None
    )


@pytest.mark.asyncio
async def test_vector_repositories_prefilter_tenant_and_policy():
    cache = CacheRepository.__new__(CacheRepository)
    cache.collection = Mock()
    cache.collection.find_one = AsyncMock(return_value=None)
    await cache.exact("tenant-a", "policy-a", "query-a", "embedding-a")
    filter_doc = cache.collection.find_one.await_args.args[0]
    assert filter_doc["tenant_id"] == "tenant-a"
    assert filter_doc["policy_hash"] == "policy-a"

    async def empty_rows():
        if False:
            yield {}

    cache.collection.aggregate = AsyncMock(return_value=empty_rows())
    await cache.semantic("tenant-a", "policy-a", "embedding-a", [0.1], "cache_vec", 5)
    vector_filter = cache.collection.aggregate.await_args.args[0][0]["$vectorSearch"]["filter"]
    assert vector_filter["tenant_id"] == "tenant-a"
    assert vector_filter["policy_hash"] == "policy-a"

    memory = QueryMemoryRepository.__new__(QueryMemoryRepository)
    memory.collection = Mock()
    memory.collection.aggregate = AsyncMock(return_value=empty_rows())
    await memory.neighbors("tenant-b", "embedding-a", [0.1], "memory_vec", 5)
    memory_filter = memory.collection.aggregate.await_args.args[0][0]["$vectorSearch"]["filter"]
    assert memory_filter == {"tenant_id": "tenant-b", "embedding_model": "embedding-a"}


@pytest.mark.asyncio
async def test_feedback_upsert_uses_stable_idempotency_key():
    feedback = FeedbackRepository.__new__(FeedbackRepository)
    feedback.collection = Mock()
    feedback.collection.update_one = AsyncMock()
    await feedback.upsert("tenant-a", "trace-a", "key-a", 1, None)
    await feedback.upsert("tenant-a", "trace-a", "key-a", 1, None)
    filters = [call.args[0] for call in feedback.collection.update_one.await_args_list]
    assert (
        filters[0]
        == filters[1]
        == {"tenant_id": "tenant-a", "trace_id": "trace-a", "api_key_id": "key-a"}
    )
