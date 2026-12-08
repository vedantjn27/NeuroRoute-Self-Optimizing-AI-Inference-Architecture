"""Configured single-model text path for Realtime requests."""

import asyncio
import time
from contextlib import aclosing
from typing import Any

from pymongo.errors import PyMongoError

from app.api.errors import ApiError
from app.core.budget import Budget
from app.core.inference import InferenceRequest, reference_cost
from app.core.media import MediaInput
from app.core.plan_schema import Candidate, Node, Plan
from app.core.policy import OrchestrationSettings, ResolvedPolicy
from app.core.privacy import inspect as inspect_pii
from app.db.models import Identity
from app.providers.base import Capability, GenRequest, ProviderError
from app.services import Services
from app.utils.time import utcnow


def configured_model(settings: OrchestrationSettings) -> tuple[str, str]:
    return settings.realtime_direct_provider, settings.realtime_direct_model


def validate_options(
    body: InferenceRequest,
    policy: ResolvedPolicy,
    settings: OrchestrationSettings,
    media: MediaInput | None,
) -> None:
    provider, model_id = configured_model(settings)
    unsupported = bool(
        media
        or body.doc_ids
        or body.search_knowledge
        or body.tool
        or policy.require_citations
        or policy.min_confidence is not None
        or policy.abstain_below is not None
    )
    if unsupported:
        raise ApiError(
            422,
            "realtime_text_only",
            "Realtime direct mode supports text without documents, tools, or verification.",
        )
    if policy.device_profile.network == "offline":
        raise ApiError(
            422, "realtime_requires_network", "Realtime direct mode needs a network connection."
        )
    if body.provider is not None and (body.provider, body.model_id) != (provider, model_id):
        raise ApiError(
            422, "realtime_model_fixed", "Realtime direct mode uses its configured model."
        )
    if not policy.permits(provider):
        raise ApiError(
            422,
            "realtime_provider_excluded",
            "The configured Realtime provider is excluded by the request.",
        )


def direct_plan(settings: OrchestrationSettings, eligible: bool) -> Plan:
    if not eligible:
        return Plan(
            nodes=[Node(node_id="abstain", type="abstain", reason="realtime_model_unavailable")],
            output_node="abstain",
            reason="realtime_model_unavailable",
        )
    provider, model_id = configured_model(settings)
    return Plan(
        nodes=[
            Node(
                node_id="generate",
                type="generate",
                max_tokens=settings.default_max_tokens,
                reason="configured_direct_provider_call",
                candidates=[
                    Candidate(
                        provider=provider,
                        model_id=model_id,
                        score=0,
                        latency_ms=settings.cold_latency_ms,
                        estimate_source="prior",
                        reasons=["configured_realtime_direct_call"],
                    )
                ],
            )
        ],
        output_node="generate",
        created_by="realtime_direct",
        reason="realtime_direct_call",
    )


def check_model(
    services: Services, policy: ResolvedPolicy, settings: OrchestrationSettings, text: str
) -> tuple[dict[str, Any], int, float | None]:
    provider, model_id = configured_model(settings)
    info = services.registry.models.get((provider, model_id))
    if info is None or not services.registry.eligible(provider, model_id, Capability.TEXT):
        raise ApiError(503, "realtime_model_unavailable", "The Realtime model is unavailable.")
    estimate, cost = Budget(policy, settings).estimate(
        [{"role": "user", "content": text}], policy.max_tokens, info
    )
    if info.get("context_window") and estimate > info["context_window"]:
        raise ApiError(
            422, "realtime_context_exceeded", "The request exceeds the Realtime model context."
        )
    if estimate > policy.max_total_tokens:
        raise ApiError(422, "realtime_token_budget", "The request exceeds its token budget.")
    if policy.max_cost_usd_eq is not None and (cost is None or cost > policy.max_cost_usd_eq):
        raise ApiError(
            422, "realtime_cost_budget", "The direct call exceeds its reference cost limit."
        )
    return info, estimate, cost


def preview_direct(
    services: Services, body: InferenceRequest, media: MediaInput | None
) -> dict[str, Any]:
    settings = services.orchestration
    policy = body.policy.resolve(settings)
    validate_options(body, policy, settings, media)
    provider, model_id = configured_model(settings)
    safe_text, pii = inspect_pii(body.text, body.policy.redact_pii)
    text = safe_text if pii["redacted"] else body.text
    eligible = (provider, model_id) in services.registry.models and services.registry.eligible(
        provider, model_id, Capability.TEXT
    )
    plan = direct_plan(settings, eligible)
    if eligible:
        plan.nodes[0].max_tokens = policy.max_tokens
        _info, tokens, cost = check_model(services, policy, settings, text)
    else:
        tokens, cost = 0, None
    return {
        "dry_run": True,
        "plan": plan.public(),
        "routing_policy": {
            "mode": "realtime",
            "weights": settings.mode_weights["realtime"].model_dump(),
            "allow_providers": policy.allow_providers,
            "deny_providers": policy.deny_providers,
            "eligible_candidate_count": int(eligible),
        },
        "features": {"route_path": "provider_direct", "pii": pii, "retrieval_requested": False},
        "estimate": {
            "estimated_generation_tokens": tokens,
            "generation_cost_usd_eq": cost,
            "cost_label": "Estimated reference cost",
            "excludes": ["provider_variance"],
        },
        "runtime_evidence_pending": False,
    }


async def run_direct(
    services: Services,
    identity: Identity,
    trace_id: str,
    body: InferenceRequest,
    media: MediaInput | None,
    queue: asyncio.Queue[dict[str, Any]] | None,
    disconnected: asyncio.Event | None,
    request_origin: dict[str, Any] | None,
) -> dict[str, Any]:
    started = time.perf_counter()
    created_at = utcnow()
    settings = services.orchestration
    policy = body.policy.resolve(settings)
    validate_options(body, policy, settings, media)
    safe_text, pii = inspect_pii(body.text, body.policy.redact_pii)
    text = safe_text if pii["redacted"] else body.text
    replay_body = body.model_copy(update={"text": text})
    info, estimate, estimated_cost = check_model(services, policy, settings, text)
    provider, model_id = configured_model(settings)
    plan = direct_plan(settings, True)
    plan.nodes[0].max_tokens = policy.max_tokens
    request = GenRequest(
        model_id=model_id,
        messages=[{"role": "user", "content": text}],
        max_tokens=policy.max_tokens,
        temperature=body.temperature,
        reasoning_effort=settings.direct_reasoning_effort if provider == "groq" else None,
    )
    answer = ""
    tokens_in: int | None = None
    tokens_out: int | None = None
    finish_reason: str | None = None
    failure: ApiError | None = None
    call_started = time.perf_counter()
    try:
        async with asyncio.timeout(policy.max_latency_ms / 1000):
            if queue is None:
                result = await services.registry.generate(provider, request)
                answer = result.text
                tokens_in, tokens_out = result.tokens_in, result.tokens_out
                finish_reason = result.finish_reason
            else:
                async with aclosing(services.registry.stream(provider, request)) as chunks:
                    async for chunk in chunks:
                        if disconnected is not None and disconnected.is_set():
                            raise asyncio.CancelledError
                        tokens_in = chunk.tokens_in if chunk.tokens_in is not None else tokens_in
                        tokens_out = (
                            chunk.tokens_out if chunk.tokens_out is not None else tokens_out
                        )
                        finish_reason = chunk.finish_reason or finish_reason
                        if chunk.text:
                            answer += chunk.text
                            if len(answer) > settings.max_output_characters:
                                raise ProviderError(provider, "output_limit_exceeded")
                            await queue.put(
                                {
                                    "event": "token",
                                    "data": {"node_id": "generate", "text": chunk.text},
                                }
                            )
            if len(answer) > settings.max_output_characters:
                raise ProviderError(provider, "output_limit_exceeded")
    except TimeoutError:
        failure = ApiError(504, "realtime_deadline_exceeded", "The Realtime model timed out.")
    except ProviderError as exc:
        failure = ApiError(503, exc.code, "The Realtime model could not complete the request.")
    except Exception:
        failure = ApiError(
            503, "realtime_provider_error", "The Realtime model could not complete the request."
        )
    if not failure and not answer.strip():
        failure = ApiError(503, "realtime_empty_response", "The Realtime model returned no answer.")
    call_latency_ms = (time.perf_counter() - call_started) * 1000
    latency_ms = (time.perf_counter() - started) * 1000
    cost = reference_cost(info, tokens_in, tokens_out)
    partial = bool(answer and (failure or finish_reason in {"length", "MAX_TOKENS"}))
    status = "failed" if failure else "degraded" if partial else "ok"
    stop_reason = "error" if failure else "output_limit" if partial else "completed"
    confidence: dict[str, Any] = {
        "score": None,
        "calibrated": False,
        "reason": "not_independently_checked",
        "raw_signals": {},
    }
    node = {
        "node_id": "generate",
        "type": "generate",
        "attempt": 1,
        "provider": provider,
        "model_id": model_id,
        "status": "failed" if failure else "ok",
        "latency_ms": call_latency_ms,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd_eq": cost["cost_usd_eq"],
        "cost_reason": cost["cost_reason"],
        "reference_prices": cost["reference_prices"],
        "actual_billed_usd": None,
        "reasoning_effort": request.reasoning_effort,
        "finish_reason": finish_reason,
        "output_preview": answer[: services.settings.trace_preview_characters],
        "output_length": len(answer),
        "estimate": {"tokens": estimate, "cost_usd_eq": estimated_cost},
        "error": {"code": failure.code} if failure else None,
    }
    trace = {
        "trace_id": trace_id,
        "tenant_id": identity.tenant_id,
        "api_key_id": identity.key_id,
        "kind": "inference",
        "origin": request_origin,
        "chaos": False,
        "created_at": created_at,
        "completed_at": utcnow(),
        "status": status,
        "input": {
            "modalities": ["text"],
            "text_preview": text[: services.settings.trace_preview_characters],
            "text_length": len(text),
            "has_image": False,
            "has_audio": False,
        },
        "policy": policy.model_dump(),
        "orchestration_settings_version": services.orchestration_version,
        "features": {"route_path": "provider_direct", "pii": pii, "retrieval_requested": False},
        "nodes": [node],
        "plan_versions": [plan.public()],
        "confidence": confidence,
        "escalations": [],
        "output": {
            "text": answer,
            "citations": [],
            "abstained": False,
            "partial": partial,
            "answer_node_id": "generate",
        },
        "totals": {
            "latency_ms": latency_ms,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cost_usd_eq": cost["cost_usd_eq"],
            "reported_usage": {
                field: {
                    "value": value or 0,
                    "reported_calls": int(value is not None),
                    "total_calls": 1,
                }
                for field, value in (
                    ("tokens_in", tokens_in),
                    ("tokens_out", tokens_out),
                    ("cost_usd_eq", cost["cost_usd_eq"]),
                )
            },
            "cost_label": cost["cost_label"],
            "cost_reason": cost["cost_reason"],
            "actual_billed_usd": None,
            "nodes_run": 1,
            "providers_used": [provider],
        },
        "stop_reason": stop_reason,
        "bandit": {"arms_pulled": [], "reason": "provider_direct"},
        "event_count_at_finalize": 0,
        **({"error": {"code": failure.code}} if failure else {}),
    }
    try:
        await asyncio.gather(
            services.traces.record(trace),
            services.traces.record_replay_input(
                trace_id, identity.tenant_id, replay_body.model_dump()
            ),
        )
    except PyMongoError:
        raise ApiError(503, "database_unavailable", "The request could not be recorded.") from None
    if failure:
        raise failure
    response = {
        "trace_id": trace_id,
        "status": status,
        "answer": answer,
        "abstained": False,
        "reason": None,
        "partial": partial,
        "low_confidence": None,
        "citations": [],
        "confidence": confidence,
        "totals": trace["totals"],
        "stop_reason": stop_reason,
        "edge_advice": None,
        "cache": None,
        "provider": provider,
        "model_id": model_id,
    }
    if queue is not None:
        await queue.put({"event": "done", "data": response})
    return response
