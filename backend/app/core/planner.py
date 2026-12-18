"""Compose graphs from request features and ranked live candidates, never question templates."""

from typing import Any

from app.core.budget import Budget
from app.core.plan_schema import Candidate, Node, Plan
from app.core.policy import OrchestrationSettings, ResolvedPolicy
from app.providers.base import Capability
from app.providers.registry import Registry


def rank_candidates(
    registry: Registry,
    policy: ResolvedPolicy,
    settings: OrchestrationSettings,
    provider: str | None = None,
    model_id: str | None = None,
    input_text: str = "",
) -> list[Candidate]:
    rows = []
    for (name, model), info in registry.models.items():
        if not policy.permits(name) or not registry.eligible(name, model, Capability.TEXT):
            continue
        if provider and (name != provider or model != model_id):
            continue
        stats = registry.stats.get(registry.state_key(name, model), {})
        token_estimate, cost_estimate = Budget(policy, settings).estimate(
            [{"role": "user", "content": input_text}], policy.max_tokens, info
        )
        input_estimate = token_estimate - policy.max_tokens
        output_estimate, output_measured = registry.expected_output_tokens(
            name, model, input_estimate, policy.max_tokens
        )
        latency, latency_measured = registry.expected_generation_latency(
            name, model, input_estimate, output_estimate, settings.cold_latency_ms
        )
        if (
            token_estimate > policy.max_total_tokens
            or latency > policy.max_latency_ms
            or (info.get("context_window") and token_estimate > info["context_window"])
            or (
                policy.max_cost_usd_eq is not None
                and (cost_estimate is None or cost_estimate > policy.max_cost_usd_eq)
            )
        ):
            continue
        predicted_cost = None
        if (
            info.get("price_source")
            and info.get("price_in_per_mtok") is not None
            and info.get("price_out_per_mtok") is not None
        ):
            predicted_cost = (
                input_estimate * info["price_in_per_mtok"]
                + output_estimate * info["price_out_per_mtok"]
            ) / 1_000_000
        rows.append(
            (name, model, latency, latency_measured, predicted_cost, output_measured, stats)
        )
    max_latency = max((r[2] for r in rows), default=1) or 1
    max_price = max((r[4] for r in rows if r[4] is not None), default=1) or 1
    weights = settings.mode_weights[policy.mode]
    result = []
    for name, model, latency, latency_measured, predicted_cost, output_measured, stats in rows:
        # Unknown prices and reliability receive conservative penalties, not fake observations.
        attempts = stats.get("ok", 0) + stats.get("errors", 0)
        failure = stats.get("errors", 0) / attempts if attempts else 1.0
        score = (
            weights.latency * latency / max_latency
            + weights.cost * (
                predicted_cost / max_price if predicted_cost is not None else 1
            )
            + weights.reliability * failure
        )
        result.append(
            Candidate(
                provider=name,
                model_id=model,
                score=score,
                latency_ms=latency,
                estimated_cost_usd_eq=predicted_cost,
                estimate_source="measured" if latency_measured else "prior",
                reasons=[
                    "live_capability_quota_and_policy_filter",
                    "mode_weighted_expected_cost_latency_failure_rate",
                    "price_unknown" if predicted_cost is None else "sourced_reference_price",
                    "observed_output_length" if output_measured else "output_limit_cost_prior",
                    "similar_length_generation_latency"
                    if len(stats.get("generation_observations") or []) >= 3
                    else "model_latency_prior",
                    "reliability_unknown" if not attempts else "observed_failure_rate",
                    "accuracy_mode_is_not_measured_answer_quality",
                ],
            )
        )
    ranked = sorted(
        result,
        key=lambda c: (
            c.provider == "openrouter",
            c.provider != settings.preferred_primary_provider
            if settings.preferred_primary_provider else False,
            c.score,
            c.provider,
            c.model_id,
        ),
    )
    first, remaining = [], []
    seen: set[str] = set()
    for candidate in ranked:
        if candidate.provider not in seen:
            first.append(candidate)
            seen.add(candidate.provider)
        else:
            remaining.append(candidate)
    ordered = first + remaining
    if ordered and all(candidate.provider == "openrouter" for candidate in ordered):
        return []
    return ordered[: settings.max_candidates_per_node]


def abstention(reason: str) -> Plan:
    return Plan(
        nodes=[Node(node_id="abstain", type="abstain", reason=reason)],
        output_node="abstain",
        reason=reason,
    )


def compose(
    text: str,
    features: dict[str, Any],
    candidates: list[Candidate],
    policy: ResolvedPolicy,
    settings: OrchestrationSettings,
) -> Plan:
    if features.get("cache_hit"):
        return Plan(
            nodes=[
                Node(
                    node_id="cache_lookup",
                    type="cache_lookup",
                    reason="tenant_policy_confidence_gated_hit",
                )
            ],
            output_node="cache_lookup",
            reason="qualified_cache_hit",
        )
    if policy.device_profile.network == "offline":
        return abstention("offline_cloud_calls_disabled")
    if (
        (
            policy.require_citations
            or features["needs_retrieval"]
            or features.get("retrieval_requested")
        )
        and not features.get("retrieved_chunks")
        and not features.get("retrieval_planned")
    ):
        return abstention("retrieval_required_but_no_evidence")
    if not candidates:
        return abstention("no_eligible_primary_model")
    if (
        features.get("retrieved_chunks")
        or features.get("retrieval_planned")
        or features.get("has_image")
        or features.get("has_audio")
        or features.get("tool_name")
    ):
        prep = []
        if features.get("tool_name"):
            kind = "tool_calc" if features["tool_name"] == "calculator" else "tool_sympy"
            prep.append(Node(node_id=kind, type=kind, reason="guarded_tool_result"))
        if features.get("has_audio"):
            prep.append(Node(node_id="stt", type="stt", reason="preprocessed_audio"))
        if features.get("has_image"):
            prep.append(
                Node(node_id="vision_describe", type="vision_describe", reason="preprocessed_image")
            )
        if features.get("retrieved_chunks") or features.get("retrieval_planned"):
            prep.append(
                Node(
                    node_id="retrieve",
                    type="retrieve",
                    reason="retrieval_pending"
                    if features.get("retrieval_planned")
                    else "tenant_vector_search",
                )
            )
        return Plan(
            nodes=[
                *prep,
                Node(
                    node_id="generate",
                    type="generate",
                    prompt=text,
                    dependencies=[node.node_id for node in prep],
                    candidates=candidates,
                    max_tokens=policy.max_tokens,
                ),
            ],
            output_node="generate",
            reason="grounded_generation"
            if features.get("retrieved_chunks")
            else "tool_or_media_generation",
        )
    device = policy.device_profile
    constrained = (
        device.network == "poor"
        or device.thermal == "hot"
        or (device.battery_pct is not None and device.battery_pct < settings.low_battery_pct)
    )
    parts = features["independent_parts"]
    if (
        len(parts) >= settings.decomposition_min_parts
        and not constrained
        and policy.mode not in {"eco", "realtime"}
    ):
        parts = parts[: min(settings.max_branches, settings.max_nodes - 1)]
        per_node = policy.max_tokens // (len(parts) + 1)
        if len(parts) >= 2 and per_node >= max(
            settings.minimum_node_output_tokens, settings.decomposition_min_output_tokens
        ):
            branches = [
                Node(
                    node_id=f"part_{i}",
                    type="generate",
                    prompt=part,
                    candidates=candidates,
                    max_tokens=per_node,
                )
                for i, part in enumerate(parts)
            ]
            return Plan(
                nodes=[
                    *branches,
                    Node(
                        node_id="fuse",
                        type="fuse",
                        prompt=text,
                        dependencies=[n.node_id for n in branches],
                        candidates=candidates,
                        max_tokens=per_node,
                    ),
                ],
                output_node="fuse",
                reason="validated_independent_parts_parallel_then_fuse",
            )
    return Plan(
        nodes=[
            Node(
                node_id="generate",
                type="generate",
                prompt=text,
                candidates=candidates,
                max_tokens=policy.max_tokens,
            )
        ],
        output_node="generate",
        reason="single_call_device_or_mode_constraint" if constrained else "direct_generation",
    )
