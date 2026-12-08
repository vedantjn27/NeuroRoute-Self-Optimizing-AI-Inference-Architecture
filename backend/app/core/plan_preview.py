"""Request-scoped plan preview without provider calls or durable side effects."""

from typing import Any

from app.core.budget import Budget
from app.core.estimator import estimate
from app.core.inference import InferenceRequest
from app.core.media import MediaInput
from app.core.planner import abstention, compose, rank_candidates
from app.core.privacy import inspect as inspect_pii
from app.core.realtime_direct import preview_direct
from app.core.route_decision import direct_fast_path, knowledge_scope
from app.core.validator import validate_plan
from app.db.models import Identity
from app.services import Services


async def preview(
    services: Services, identity: Identity, body: InferenceRequest, media: MediaInput | None
) -> dict[str, Any]:
    settings = services.orchestration
    policy = body.policy.resolve(settings)
    if policy.mode == "realtime":
        return preview_direct(services, body, media)
    safe_text, pii = inspect_pii(body.text, body.policy.redact_pii)
    text = safe_text if pii["redacted"] else body.text
    features = estimate(text, settings)
    features["pii"] = pii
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
    features["retrieval_planned"] = bool(
        knowledge or policy.require_citations or features["needs_retrieval"]
    )
    candidates = rank_candidates(
        services.registry, policy, settings, body.provider, body.model_id, text
    )
    plan = compose(text, features, candidates, policy, settings)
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
    try:
        validate_plan(plan, services.registry, policy, settings)
    except ValueError:
        plan = abstention("plan_validation_failed")

    budget = Budget(policy, settings)
    generation_tokens = 0
    generation_cost = 0.0
    cost_known = True
    for node in plan.nodes:
        if not node.candidates:
            continue
        candidate = node.candidates[0]
        model = services.registry.models[(candidate.provider, candidate.model_id)]
        tokens, cost = budget.estimate(
            [{"role": "user", "content": node.prompt}], node.max_tokens, model
        )
        generation_tokens += tokens
        if cost is None:
            cost_known = False
        else:
            generation_cost += cost
    return {
        "dry_run": True,
        "plan": plan.public(),
        "routing_policy": {
            "mode": policy.mode,
            "weights": settings.mode_weights[policy.mode].model_dump(),
            "allow_providers": policy.allow_providers,
            "deny_providers": policy.deny_providers,
            "eligible_candidate_count": len(candidates),
        },
        "features": features,
        "estimate": {
            "estimated_generation_tokens": generation_tokens,
            "generation_cost_usd_eq": generation_cost if cost_known else None,
            "cost_label": "Equivalent reference cost, not billed spend",
            "excludes": [
                "retrieval_and_media_usage",
                "verification_and_escalation",
                "retries_and_provider_variance",
            ],
        },
        "runtime_evidence_pending": bool(
            features["retrieval_planned"] or features["has_image"] or features["has_audio"]
        ),
    }
