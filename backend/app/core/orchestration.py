"""Durable adaptive request lifecycle shared by JSON and SSE endpoints."""

import asyncio
import json
import time
from typing import Any, cast

import structlog
from pydantic import ValidationError
from pymongo.errors import PyMongoError

from app.api.errors import ApiError
from app.core.budget import Budget, BudgetExceeded
from app.core.cache import (
    eligible as learning_eligible,
)
from app.core.cache import (
    embed_query,
    lookup_exact,
    lookup_semantic,
    numeric_tokens,
    policy_hash,
    query_hash,
)
from app.core.confidence import SIGNALS, combine
from app.core.escalation import independent_candidate, independent_candidates
from app.core.estimator import Analysis, blend, estimate
from app.core.events import EventSink
from app.core.executor import Executor
from app.core.inference import InferenceRequest, reference_cost
from app.core.media import MediaInput
from app.core.media import prepare as prepare_media
from app.core.nodes.abstain import output as abstain_output
from app.core.nodes.generate import messages as generate_messages
from app.core.nodes.verify import judge, question_with_media
from app.core.plan_schema import Candidate, Node, Plan
from app.core.planner import abstention, compose, rank_candidates
from app.core.privacy import inspect as inspect_pii
from app.core.query_memory import blend_memory, observed_difficulty
from app.core.realtime_direct import run_direct
from app.core.route_decision import direct_fast_path, knowledge_scope
from app.core.shadow import enqueue as enqueue_shadow
from app.core.validator import validate_plan
from app.db.models import Identity
from app.providers.base import Capability, ProviderError
from app.rag.grounding import citations_from_answer
from app.rag.retriever import search as retrieve_chunks
from app.rag.untrusted import screen as screen_sources
from app.services import Services
from app.tools.calculator import calculate
from app.tools.sympy_tool import symbolic
from app.tools.web_search import search as search_web
from app.utils.time import utcnow

log = structlog.get_logger()


def validate_request(services: Services, body: InferenceRequest) -> None:
    if body.provider == "openrouter":
        raise ApiError(
            503, "fallback_context_required", "OpenRouter is available only as a fallback."
        )
    policy = body.policy.resolve(services.orchestration)
    if (
        policy.max_tokens > services.settings.inference_max_output_tokens
        or policy.max_latency_ms > services.settings.inference_max_latency_ms
        or policy.max_total_tokens > services.settings.inference_max_total_tokens
        or len(body.text) > services.settings.inference_max_input_characters
    ):
        raise ApiError(422, "inference_limit_exceeded", "Requested limits exceed server limits.")


async def run(
    services: Services,
    identity: Identity,
    trace_id: str,
    body: InferenceRequest,
    queue: asyncio.Queue[dict[str, Any]] | None = None,
    disconnected: asyncio.Event | None = None,
    media: MediaInput | None = None,
    request_origin: dict[str, Any] | None = None,
) -> dict[str, Any]:
    validate_request(services, body)
    if body.policy.resolve(services.orchestration).mode == "realtime":
        return await run_direct(
            services, identity, trace_id, body, media, queue, disconnected, request_origin
        )
    safe_text, pii = inspect_pii(body.text, body.policy.redact_pii)
    if pii["redacted"]:
        body = body.model_copy(update={"text": safe_text})
    settings = services.orchestration.model_copy(deep=True)
    policy = body.policy.resolve(settings)
    budget = Budget(policy, settings)
    features = estimate(body.text, settings)
    features["pii"] = pii
    rule_needs_retrieval = features["needs_retrieval"]
    features["has_image"] = bool(media and media.image)
    features["has_audio"] = bool(media and media.audio)
    features["tool_name"] = body.tool.name if body.tool else None
    knowledge, knowledge_reason = await knowledge_scope(
        services, identity.tenant_id, body, settings
    )
    features["retrieval_requested"] = knowledge
    features["knowledge_reason"] = knowledge_reason
    fast_path = direct_fast_path(body, features, policy, settings)
    features["route_path"] = "direct" if fast_path else "adaptive"
    chaos_generation = services.registry.chaos_generation
    trace: dict[str, Any] = {
        "trace_id": trace_id,
        "tenant_id": identity.tenant_id,
        "api_key_id": identity.key_id,
        "kind": "inference",
        "origin": request_origin,
        "chaos": services.registry.chaos_active(),
        "created_at": utcnow(),
        "status": "running",
        "input": {
            "modalities": [
                "text",
                *(["image"] if media and media.image else []),
                *(["audio"] if media and media.audio else []),
            ],
            "text_preview": body.text[: services.settings.trace_preview_characters],
            "text_length": len(body.text),
            "has_image": bool(media and media.image),
            "has_audio": bool(media and media.audio),
        },
        "policy": policy.model_dump(),
        "orchestration_settings_version": services.orchestration_version,
        "features": features,
        "nodes": [],
        "plan_versions": [],
        "confidence": combine(dict.fromkeys(SIGNALS), settings, services.calibrator),
        "escalations": [],
        "output": {"text": None, "citations": [], "abstained": False},
    }
    if media is None:
        # Replay material is tenant scoped and expires with its source trace.
        await asyncio.gather(
            services.traces.record(trace),
            services.traces.record_replay_input(
                trace_id, identity.tenant_id, body.model_dump()
            ),
        )
    else:
        await services.traces.record(trace)
    events = EventSink(services.events, trace_id, identity.tenant_id, settings, queue, disconnected)
    executor = Executor(
        services.registry,
        policy,
        settings,
        budget,
        events,
        trace["nodes"],
        reference_cost,
        services.settings.trace_preview_characters,
        queue is not None,
    )
    executor.temperature = body.temperature
    if fast_path:
        executor.direct_reasoning_effort = settings.direct_reasoning_effort
    verification_required = bool(
        features["risk_domains"]
        or policy.require_citations
        or policy.min_confidence is not None
        or policy.abstain_below is not None
    )
    # Never send an answer token before a required verification/abstention decision.
    if verification_required:
        executor.streaming = False
    failure: ApiError | None = None
    stop_reason = "completed"
    plan = None
    learning_allowed = False
    cache_hit: dict[str, Any] | None = None
    query_vector: list[float] | None = None
    cache_policy_key: str | None = None
    query_key: str | None = None
    embedding_model: str | None = services.rag.embedding_model
    try:
        async with asyncio.timeout(max(0, budget.remaining_ms()) / 1000):
            offline = policy.device_profile.network == "offline"
            if media and not offline:
                executor.media_context = await prepare_media(
                    services,
                    media,
                    body.text,
                    policy,
                    budget,
                    events,
                    trace["nodes"],
                    reference_cost,
                )
            verification_question = question_with_media(body.text, executor.media_context)
            if body.tool and not offline:
                kind = "tool_calc" if body.tool.name == "calculator" else "tool_sympy"
                record: dict[str, Any] = {
                    "node_id": kind,
                    "type": kind,
                    "provider": "internal",
                    "model_id": None,
                    "status": "running",
                    "tokens_in": 0,
                    "tokens_out": 0,
                    "cost_usd_eq": 0.0,
                    "actual_billed_usd": 0.0,
                }
                trace["nodes"].append(record)
                await events.emit("node_started", {"node_id": kind, "type": kind})
                started = time.perf_counter()
                try:
                    if body.tool.name == "calculator":
                        result: Any = calculate(body.tool.expression, services.tools)
                    else:
                        async with services.symbolic_semaphore:
                            result = await asyncio.to_thread(
                                symbolic,
                                body.tool.action or "",
                                body.tool.expression,
                                body.tool.variable,
                                services.tools.sympy_timeout_seconds,
                            )
                    executor.tool_context = [
                        {
                            "type": kind,
                            "expression": body.tool.expression,
                            "result": json.dumps(result),
                        }
                    ]
                    record["status"] = "ok"
                except (ValueError, SyntaxError) as exc:
                    record["status"] = "failed"
                    record["error"] = {"code": "invalid_tool_request"}
                    raise ApiError(
                        422, "invalid_tool_request", "Tool input is invalid or unavailable."
                    ) from exc
                finally:
                    record["latency_ms"] = (time.perf_counter() - started) * 1000
                    await events.emit(
                        "node_finished",
                        {
                            "node_id": kind,
                            "status": record["status"],
                            "latency_ms": record["latency_ms"],
                        },
                    )
            if (
                settings.estimator_enabled
                and not fast_path
                and not offline
                and not features["risk_domains"]
            ):
                name, model = settings.estimator_provider, settings.estimator_model
                if (
                    name
                    and model
                    and policy.permits(name)
                    and services.registry.eligible(name, model, Capability.TEXT)
                ):
                    candidate = Candidate(
                        provider=name,
                        model_id=model,
                        score=0,
                        latency_ms=min(settings.cold_latency_ms, settings.estimator_timeout_ms),
                        estimate_source="prior",
                        reasons=["configured_structured_estimator"],
                    )
                    # One schema retry, fully accounted and within the global budget.
                    for attempt in range(2):
                        try:
                            async with asyncio.timeout(settings.estimator_timeout_ms / 1000):
                                analysis = await executor.call(
                                    Node(
                                        node_id=f"estimate_{attempt}",
                                        type="generate",
                                        candidates=[candidate],
                                        max_tokens=settings.estimator_max_tokens,
                                    ),
                                    [
                                        {"role": "system", "content": settings.estimator_prompt},
                                        {"role": "user", "content": body.text},
                                    ],
                                    json_mode=True,
                                )
                            blend(features, Analysis.model_validate_json(analysis.text), settings)
                            break
                        except (ProviderError, TimeoutError, ValidationError, BudgetExceeded):
                            features["reasons"].append(
                                "structured_estimator_unavailable_or_invalid"
                            )
                else:
                    features["reasons"].append("structured_estimator_model_not_eligible")
            if (
                media
                and not rule_needs_retrieval
                and not body.doc_ids
                and features["needs_retrieval"]
            ):
                features["needs_retrieval"] = False
                features["reasons"].append("media_observation_satisfies_estimator_evidence_request")
            if features["risk_domains"]:
                verification_required = True
                executor.streaming = False
            learning_allowed = learning_eligible(body, policy, features, bool(media), settings)
            embedding_model = services.rag.embedding_model
            if learning_allowed and embedding_model:
                cache_policy_key = policy_hash(
                    policy, services.orchestration_version, body.temperature
                )
                query_key = query_hash(body.text)
                if settings.cache_enabled:
                    try:
                        cache_hit = await lookup_exact(
                            services,
                            identity.tenant_id,
                            cache_policy_key,
                            body.text,
                            embedding_model,
                            settings,
                        )
                    except PyMongoError:
                        features["reasons"].append("exact_cache_unavailable")
                if cache_hit is None and not fast_path:
                    try:
                        query_vector = await embed_query(
                            services, body.text, budget, events, trace["nodes"], settings
                        )
                    except (ProviderError, BudgetExceeded, TimeoutError, PyMongoError, ValueError):
                        features["reasons"].append("query_embedding_unavailable")
                    if (
                        query_vector is not None
                        and settings.cache_enabled
                        and services.learning_indexes.get("semantic_cache") in {None, "queryable"}
                    ):
                        try:
                            cache_hit = await lookup_semantic(
                                services,
                                identity.tenant_id,
                                cache_policy_key,
                                body.text,
                                embedding_model,
                                query_vector,
                                settings,
                            )
                        except PyMongoError:
                            features["reasons"].append("semantic_cache_unavailable")
                    if (
                        query_vector is not None
                        and cache_hit is None
                        and settings.query_memory_enabled
                        and services.learning_indexes.get("query_memory") in {None, "queryable"}
                    ):
                        try:
                            neighbors = await services.query_memory.neighbors(
                                identity.tenant_id,
                                embedding_model,
                                query_vector,
                                settings.query_memory_vector_index,
                                settings.query_memory_neighbors,
                            )
                            blend_memory(features, neighbors, settings)
                        except PyMongoError:
                            features["knn_reason"] = "query_memory_index_unavailable"
                    elif query_vector is not None and settings.query_memory_enabled:
                        features["knn_reason"] = "query_memory_index_building_or_unavailable"
                if cache_hit is not None:
                    features["cache_hit"] = True
                    executor.cached_answer = cache_hit["answer"]
                    trace["cache"] = {
                        key: cache_hit[key]
                        for key in ("source_trace_id", "match_type", "similarity")
                    }
            if not offline and (
                features["retrieval_requested"]
                or policy.require_citations
                or features["needs_retrieval"]
            ):
                try:
                    chunks = await retrieve_chunks(
                        services, identity.tenant_id, body.text, services.rag, body.doc_ids
                    )
                except ApiError as exc:
                    chunks = []
                    features["reasons"].append("retrieval_unavailable_" + exc.code)
                if features["needs_retrieval"] and not body.doc_ids:
                    try:
                        web = await search_web(
                            services.http,
                            services.db,
                            services.settings.tavily_api_key,
                            identity.tenant_id,
                            body.text,
                            services.tools,
                        )
                        chunks = web + chunks
                    except ValueError as exc:
                        features["reasons"].append(str(exc))
                chunks, rejected_sources = screen_sources(chunks)
                features["rejected_source_instructions"] = rejected_sources
                size = services.rag.generation_context_characters
                selected = []
                used = 0
                for chunk in chunks:
                    if used + len(chunk["text"]) > size:
                        break
                    selected.append(chunk)
                    used += len(chunk["text"])
                features["retrieved_chunks"] = [
                    {"chunk_id": r["chunk_id"], "doc_id": r["doc_id"], "score": r["score"]}
                    for r in selected
                ]
                executor.retrieved = selected
            candidates = rank_candidates(
                services.registry, policy, settings, body.provider, body.model_id, body.text
            )
            all_candidates = rank_candidates(
                services.registry, policy, settings, None, None, body.text
            )
            if verification_required and body.provider is None:
                candidates = [
                    candidate
                    for candidate in candidates
                    if candidate.provider != "openrouter"
                    and independent_candidate(
                        all_candidates,
                        candidate,
                        services.registry,
                        policy,
                        settings,
                        budget,
                        body.text,
                    )
                    is not None
                ]
            plan = compose(body.text, features, candidates, policy, settings)
            if body.provider is None:
                services.bandit.rank_plan(
                    plan,
                    identity.tenant_id,
                    features,
                    policy,
                    settings,
                    services.registry,
                    body.temperature,
                )
            if (
                verification_required
                and not candidates
                and plan.reason == "no_eligible_primary_model"
            ):
                plan = abstention("independent_verification_unavailable_or_over_budget")
            if verification_required and plan.nodes[0].type != "abstain":
                preflight_origin = plan.nodes[-1].candidates[0]
                preflight_verifier = independent_candidate(
                    all_candidates,
                    preflight_origin,
                    services.registry,
                    policy,
                    settings,
                    budget,
                    body.text,
                )
                if preflight_verifier is None or len(plan.nodes) >= settings.max_nodes:
                    plan = abstention("independent_verification_unavailable_or_over_budget")
            try:
                validate_plan(plan, services.registry, policy, settings)
            except ValueError:
                repaired_features = {**features, "independent_parts": []}
                plan = compose(body.text, repaired_features, candidates, policy, settings)
                if body.provider is None:
                    services.bandit.rank_plan(
                        plan,
                        identity.tenant_id,
                        features,
                        policy,
                        settings,
                        services.registry,
                        body.temperature,
                    )
                plan.created_by = "fallback"
                plan.reason = "validation_repair_recomputed_live_candidates"
                try:
                    validate_plan(plan, services.registry, policy, settings)
                except ValueError:
                    plan = abstention("plan_validation_failed")
            trace["plan_versions"].append(plan.public())
            await events.emit("plan_created", plan.public())
            if plan.nodes[0].type == "abstain":
                trace["output"].update(abstain_output(plan.reason))
                stop_reason = "abstain"
                if offline:
                    trace["edge_advice"] = {
                        "can_run_local": None,
                        "declared_local_models": policy.device_profile.local_models,
                        "reason": "local_execution_unverified_no_cloud_calls",
                    }
            answer = "" if trace["output"]["abstained"] else await executor.execute(plan)
            if not trace["output"]["abstained"]:
                trace["output"]["text"] = answer
                trace["output"]["answer_node_id"] = plan.output_node
            if cache_hit is not None:
                trace["confidence"] = {**cache_hit["confidence"], "source": "cache"}
                trace["output"]["cached"] = True
                stop_reason = "cache_hit"
            if executor.retrieved:
                citations, invalid = citations_from_answer(answer, executor.retrieved)
                trace["output"]["citations"] = citations
                trace["grounding"] = {
                    "valid_citation_ids": not invalid,
                    "unsupported_citation_ids": invalid,
                    "entailment_score": None,
                    "reason": "entailment_not_verified",
                }
                if policy.require_citations and (not citations or invalid):
                    trace["output"]["abstained"] = True
                    trace["output"]["reason"] = (
                        "unsupported_citation_id" if invalid else "required_citations_missing"
                    )
                    trace["output"]["text"] = None
                    answer = ""
                    stop_reason = "abstain"
                if invalid:
                    trace["status"] = "degraded"
            if (
                cache_hit is None
                and not trace["output"]["abstained"]
                and answer.strip()
                and (not fast_path or verification_required)
            ):
                actual = next(
                    (
                        row
                        for row in reversed(trace["nodes"])
                        if row.get("node_id") == plan.output_node and row.get("status") == "ok"
                    ),
                    None,
                )
                origin = (
                    Candidate(
                        provider=actual["provider"],
                        model_id=actual["model_id"],
                        score=0,
                        latency_ms=0,
                        estimate_source="measured",
                        reasons=[],
                    )
                    if actual
                    else None
                )
                verifier_options = (
                    independent_candidates(
                        all_candidates,
                        origin,
                        services.registry,
                        policy,
                        settings,
                        budget,
                        body.text,
                    )
                    if origin
                    else []
                )
                verifier = verifier_options[0] if verifier_options else None
                if verifier is None or len(plan.nodes) >= settings.max_nodes:
                    trace["confidence"]["reason"] = (
                        "independent_verification_unavailable_or_over_budget"
                    )
                    if verification_required:
                        trace["output"].update(
                            abstain_output("independent_verification_unavailable_or_over_budget")
                        )
                        stop_reason = "abstain"
                else:
                    verify_node = Node(
                        node_id="verify_1",
                        type="verify_llm",
                        dependencies=[plan.output_node],
                        candidates=verifier_options,
                        max_tokens=min(settings.verifier_max_tokens, policy.max_tokens),
                        reason="independent_family_judgment",
                    )
                    extension = Plan(
                        version=plan.version + 1,
                        nodes=[*plan.nodes, verify_node],
                        output_node=verify_node.node_id,
                        created_by="escalation",
                        reason="independent_verification",
                    )
                    trace["plan_versions"].append(extension.public())
                    trace.setdefault("escalations", []).append(
                        {
                            "from_conf": None,
                            "chosen_action": "add_verifier",
                            "expected_gain": None,
                            "expected_cost": None,
                            "reason": "required_policy_or_risk_verification",
                            "realized_gain": None,
                        }
                    )
                    await events.emit("escalation", trace["escalations"][-1])
                    await events.emit("plan_extended", extension.public())
                    try:
                        judgment, signals = await judge(
                            executor,
                            verifier_options,
                            verification_question,
                            answer,
                            executor.retrieved,
                            verify_node.node_id,
                        )
                        trace["confidence"] = combine(signals, settings, services.calibrator)
                        trace["confidence"]["history"] = [
                            {"node_id": verify_node.node_id, "score": trace["confidence"]["score"]}
                        ]
                        await events.emit("confidence_updated", trace["confidence"])
                        if executor.retrieved:
                            trace["grounding"]["entailment_score"] = signals["grounding"]
                            trace["grounding"]["reason"] = "independent_model_judgment"
                        score = trace["confidence"]["score"]
                        target = (
                            policy.min_confidence
                            if policy.min_confidence is not None
                            else settings.default_confidence_target
                        )
                        if features["risk_domains"]:
                            target = max(target, settings.risk_confidence_target)
                        if (
                            score is not None
                            and score < target
                            and origin is not None
                            and settings.escalation_max_steps >= 2
                            and body.provider is None
                            and not executor.retrieved
                            and not executor.media_context
                            and not executor.tool_context
                            and len(plan.nodes) + 3 <= settings.max_nodes
                        ):
                            origin_ranked = next(
                                (
                                    c
                                    for c in all_candidates
                                    if c.provider == origin.provider
                                    and c.model_id == origin.model_id
                                ),
                                None,
                            )
                            context_bucket = (
                                policy.mode
                                + ":"
                                + ("risk" if features["risk_domains"] else "standard")
                            )
                            try:
                                history = await services.outcomes.expected(
                                    identity.tenant_id,
                                    "ensemble",
                                    context_bucket,
                                    settings.escalation_history_window,
                                )
                            except PyMongoError:
                                history = {"gain": None, "cost_usd_eq": None, "sample_size": 0}
                            remaining_cost = (
                                None
                                if policy.max_cost_usd_eq is None
                                else policy.max_cost_usd_eq - budget.cost_reserved
                            )
                            if history[
                                "sample_size"
                            ] >= settings.escalation_history_min_samples and (
                                history["gain"] is None
                                or history["gain"] <= 0
                                or (
                                    remaining_cost is not None
                                    and (
                                        history["cost_usd_eq"] is None
                                        or history["cost_usd_eq"] > remaining_cost
                                    )
                                )
                            ):
                                origin_ranked = None
                            if origin_ranked is not None:
                                upgrade_node = Node(
                                    node_id="upgrade_1",
                                    type="generate",
                                    prompt=body.text,
                                    candidates=[verifier],
                                    max_tokens=policy.max_tokens,
                                    reason="independent_family_alternative",
                                )
                                reverify_node = Node(
                                    node_id="verify_2",
                                    type="verify_llm",
                                    dependencies=[upgrade_node.node_id],
                                    candidates=[origin_ranked],
                                    max_tokens=min(settings.verifier_max_tokens, policy.max_tokens),
                                    reason="cross_family_reverification",
                                )
                                second = Plan(
                                    version=extension.version + 1,
                                    nodes=[*extension.nodes, upgrade_node, reverify_node],
                                    output_node=reverify_node.node_id,
                                    created_by="escalation",
                                    reason="low_confidence_retry",
                                )
                                trace["plan_versions"].append(second.public())
                                escalation = {
                                    "from_conf": score,
                                    "chosen_action": "ensemble",
                                    "expected_gain": history["gain"],
                                    "expected_cost": history["cost_usd_eq"],
                                    "expected_sample_size": history["sample_size"],
                                    "reason": (
                                        "observed_outcome_history"
                                        if history["sample_size"]
                                        else "cold_start_no_outcome_gain_history"
                                    ),
                                    "realized_gain": None,
                                }
                                trace["escalations"].append(escalation)
                                await events.emit("escalation", escalation)
                                await events.emit("plan_extended", second.public())
                                before_nodes = len(trace["nodes"])
                                try:
                                    upgraded = await executor.call(
                                        upgrade_node, generate_messages(body.text)
                                    )
                                    new_judgment, new_signals = await judge(
                                        executor,
                                        origin_ranked,
                                        verification_question,
                                        upgraded.text,
                                        [],
                                        reverify_node.node_id,
                                    )
                                    new_confidence = combine(
                                        new_signals, settings, services.calibrator
                                    )
                                    new_score = new_confidence["score"]
                                    if new_score is not None:
                                        escalation["realized_gain"] = new_score - score
                                        new_nodes = trace["nodes"][before_nodes:]
                                        observed_costs = [n.get("cost_usd_eq") for n in new_nodes]
                                        observed_cost = (
                                            sum(observed_costs)
                                            if observed_costs
                                            and all(value is not None for value in observed_costs)
                                            else None
                                        )
                                        if not trace["chaos"]:
                                            try:
                                                await services.outcomes.record_escalation(
                                                    identity.tenant_id,
                                                    trace_id,
                                                    "ensemble",
                                                    context_bucket,
                                                    escalation["realized_gain"],
                                                    observed_cost,
                                                )
                                            except PyMongoError:
                                                trace["outcome_persistence"] = "failed"
                                    if (
                                        new_judgment.agrees
                                        and new_score is not None
                                        and new_score > score
                                    ):
                                        answer = upgraded.text
                                        trace["output"]["text"] = answer
                                        trace["output"]["answer_node_id"] = upgrade_node.node_id
                                        judgment, signals = new_judgment, new_signals
                                        trace["confidence"] = new_confidence
                                        trace["confidence"]["history"] = [
                                            {"node_id": verify_node.node_id, "score": score},
                                            {"node_id": reverify_node.node_id, "score": new_score},
                                        ]
                                        score = new_score
                                        await events.emit("confidence_updated", new_confidence)
                                except (
                                    ProviderError,
                                    TimeoutError,
                                    ValidationError,
                                    BudgetExceeded,
                                    ValueError,
                                ):
                                    escalation["reason"] = "upgrade_unavailable_or_invalid"
                        if (
                            (verification_required and not judgment.agrees)
                            or (
                                features["risk_domains"]
                                and (score is None or score < settings.risk_confidence_target)
                            )
                            or (policy.require_citations and signals["grounding"] != 1)
                            or (
                                policy.min_confidence is not None
                                and (score is None or score < policy.min_confidence)
                            )
                            or (
                                policy.abstain_below is not None
                                and (score is None or score < policy.abstain_below)
                            )
                        ):
                            trace["output"].update(abstain_output("verification_threshold_not_met"))
                            stop_reason = "abstain"
                        elif not judgment.agrees:
                            trace["output"]["low_confidence"] = True
                            stop_reason = "low_confidence"
                    except (
                        ProviderError,
                        TimeoutError,
                        ValidationError,
                        BudgetExceeded,
                        ValueError,
                    ):
                        trace["confidence"]["reason"] = "independent_verification_failed"
                        if verification_required:
                            trace["output"].update(
                                abstain_output("independent_verification_failed")
                            )
                            stop_reason = "abstain"
            if fast_path and cache_hit is None and not verification_required:
                trace["confidence"]["reason"] = "not_independently_checked"
            if trace["confidence"]["score"] is not None:
                target = (
                    policy.min_confidence
                    if policy.min_confidence is not None
                    else settings.default_confidence_target
                )
                if features["risk_domains"]:
                    target = max(target, settings.risk_confidence_target)
                trace["output"]["low_confidence"] = trace["confidence"]["score"] < target
            trace["status"] = (
                "degraded"
                if trace["output"]["abstained"]
                or trace["output"].get("low_confidence")
                or not answer.strip()
                else "ok"
            )
            if cache_hit is not None and trace["status"] == "ok":
                trace["status"] = "cached"
            if trace.get("grounding", {}).get("unsupported_citation_ids"):
                trace["status"] = "degraded"
            if any(n.get("finish_reason") in {"length", "MAX_TOKENS"} for n in trace["nodes"]):
                trace["status"] = "degraded"
                if stop_reason != "abstain":
                    stop_reason = "output_token_limit"
    except asyncio.CancelledError:
        stop_reason = "cancelled"
        trace["status"] = "failed"
        raise
    except (TimeoutError, BudgetExceeded) as exc:
        stop_reason = "budget"
        trace["status"] = "failed"
        failure = ApiError(
            504 if isinstance(exc, TimeoutError) else 503,
            "inference_deadline_exceeded" if isinstance(exc, TimeoutError) else "budget_exhausted",
            "Inference budget was exhausted.",
        )
    except ProviderError as exc:
        stop_reason = "error"
        trace["status"] = "failed"
        failure = ApiError(503, exc.code, "No eligible model could complete this request.")
    except ApiError as exc:
        stop_reason = "error"
        trace["status"] = "failed"
        failure = exc
    except Exception:
        stop_reason = "error"
        trace["status"] = "failed"
        failure = ApiError(503, "inference_unavailable", "Inference could not be completed.")
    finally:
        trace["chaos"] = trace["chaos"] or services.registry.chaos_generation != chaos_generation
        if (
            not trace["output"]["abstained"]
            and not trace["output"]["text"]
            and (executor.partial_answer or executor.outputs)
        ):
            trace["output"]["text"] = executor.partial_answer or "\n\n".join(
                executor.outputs.values()
            )
            trace["output"]["partial"] = True
            trace["status"] = "degraded" if stop_reason != "cancelled" else "failed"
            if stop_reason == "budget":
                failure = None
        nodes = trace["nodes"]

        def total(field: str) -> int | float | None:
            if any(n.get(field) is None for n in nodes):
                return None
            return cast(int | float, sum(n[field] for n in nodes))

        def reported(field: str) -> dict[str, int | float]:
            known = [n[field] for n in nodes if n.get(field) is not None]
            return {"value": sum(known), "reported_calls": len(known), "total_calls": len(nodes)}

        trace["completed_at"] = utcnow()
        # Full intermediate model output stays request-local; only bounded previews persist.
        trace["features"] = {
            **features,
            "independent_parts": [
                {
                    "text_preview": part[: services.settings.trace_preview_characters],
                    "length": len(part),
                }
                for part in features["independent_parts"]
            ],
        }
        if "llm_analysis" in features:
            trace["features"]["llm_analysis"] = {
                k: v for k, v in features["llm_analysis"].items() if k != "independent_parts"
            }
        trace["budget"] = {**budget.snapshot(), "stop_reason": stop_reason}
        trace["totals"] = {
            "latency_ms": (time.perf_counter() - budget.started) * 1000,
            "tokens_in": total("tokens_in"),
            "tokens_out": total("tokens_out"),
            "cost_usd_eq": total("cost_usd_eq"),
            "reported_usage": {
                field: reported(field) for field in ("tokens_in", "tokens_out", "cost_usd_eq")
            },
            "cost_label": "Equivalent cost (reference pricing)",
            "cost_reason": next((n["cost_reason"] for n in nodes if n.get("cost_reason")), None),
            "actual_billed_usd": None,
            "nodes_run": len(nodes),
            "providers_used": sorted({n["provider"] for n in nodes}),
        }
        if failure:
            trace["error"] = {"code": failure.code}
        try:
            trace["bandit"] = (
                {"arms_pulled": [], "reason": "chaos_simulation"}
                if trace["chaos"]
                else await services.bandit.observe_trace(
                    trace, policy, settings, services.registry, body.temperature
                )
            )
        except Exception:
            trace["bandit"] = {"arms_pulled": [], "reason": "observation_unavailable"}
        trace["event_count_at_finalize"] = events.sequence
        await services.traces.complete(trace)
        if services.settings.langfuse_public_key and services.settings.langfuse_secret_key:
            try:
                await services.telemetry.enqueue(
                    trace_id,
                    identity.tenant_id,
                    services.runtime.settings.trace_retention_seconds,
                )
            except Exception as exc:
                log.warning("telemetry_enqueue_failed", error_type=type(exc).__name__)
        try:
            if request_origin is None and not trace["chaos"]:
                await enqueue_shadow(services, body, trace, settings)
        except Exception as exc:
            log.warning("shadow_enqueue_failed", error_type=type(exc).__name__)
        if (
            learning_allowed
            and not trace["chaos"]
            and query_vector is not None
            and query_key is not None
            and cache_policy_key is not None
            and embedding_model is not None
            and trace["status"] == "ok"
            and failure is None
        ):
            try:
                raw = trace["confidence"].get("raw_signals") or {}
                if (
                    settings.cache_enabled
                    and raw.get("verifier_agreement") == 1
                    and trace["confidence"].get("score") is not None
                    and trace["confidence"]["score"] >= settings.cache_confidence_min
                    and trace["output"]["text"]
                ):
                    await services.cache.save(
                        identity.tenant_id,
                        cache_policy_key,
                        query_key,
                        embedding_model,
                        query_vector,
                        trace["output"]["text"],
                        trace["confidence"],
                        trace_id,
                        numeric_tokens(body.text),
                        services.runtime.settings.cache_retention_seconds,
                    )
                difficulty = observed_difficulty(trace, policy)
                if settings.query_memory_enabled and difficulty is not None:
                    await services.query_memory.save(
                        identity.tenant_id,
                        query_key,
                        embedding_model,
                        query_vector,
                        difficulty,
                        trace_id,
                        services.runtime.settings.cache_retention_seconds,
                    )
            except PyMongoError as exc:
                log.warning("learning_storage_unavailable", error_type=type(exc).__name__)
    answer_record = next(
        (
            row
            for row in reversed(nodes)
            if row.get("node_id") == trace["output"].get("answer_node_id")
            and row.get("status") == "ok"
        ),
        None,
    )
    response = {
        "trace_id": trace_id,
        "status": trace["status"],
        "answer": trace["output"]["text"],
        "abstained": trace["output"]["abstained"],
        "reason": trace["output"].get("reason"),
        "partial": trace["output"].get("partial", False),
        "low_confidence": trace["output"].get("low_confidence"),
        "citations": trace["output"]["citations"],
        "confidence": trace["confidence"],
        "totals": trace["totals"],
        "stop_reason": stop_reason,
        "edge_advice": trace.get("edge_advice"),
        "cache": trace.get("cache"),
        "provider": answer_record["provider"] if answer_record else None,
        "model_id": answer_record["model_id"] if answer_record else None,
    }
    if failure:
        await events.emit(
            "error", {"code": failure.code, "message": failure.message, "trace_id": trace_id}
        )
        failure.event_emitted = True
        raise failure
    await events.emit("done", response)
    return response
