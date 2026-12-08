"""Find a live independent family that fits the remaining request budget."""

from app.core.budget import Budget
from app.core.confidence import model_family
from app.core.plan_schema import Candidate
from app.core.policy import OrchestrationSettings, ResolvedPolicy
from app.providers.registry import Registry


def independent_candidate(
    candidates: list[Candidate],
    origin: Candidate,
    registry: Registry,
    policy: ResolvedPolicy,
    settings: OrchestrationSettings,
    budget: Budget,
    prompt: str,
) -> Candidate | None:
    matches = independent_candidates(candidates, origin, registry, policy, settings, budget, prompt)
    return matches[0] if matches else None


def independent_candidates(
    candidates: list[Candidate],
    origin: Candidate,
    registry: Registry,
    policy: ResolvedPolicy,
    settings: OrchestrationSettings,
    budget: Budget,
    prompt: str,
) -> list[Candidate]:
    source = model_family(registry.models.get((origin.provider, origin.model_id), {}))
    if source is None:
        return []
    matches: list[Candidate] = []
    for candidate in candidates:
        if candidate.provider in {origin.provider, "openrouter"} or not policy.permits(
            candidate.provider
        ):
            continue
        family = model_family(registry.models.get((candidate.provider, candidate.model_id), {}))
        if family is None or family == source:
            continue
        tokens, cost = budget.estimate(
            [{"role": "user", "content": prompt}],
            min(settings.verifier_max_tokens, policy.max_tokens),
            registry.models[(candidate.provider, candidate.model_id)],
        )
        if (
            budget.tokens_reserved + tokens <= policy.max_total_tokens
            and budget.remaining_ms() >= candidate.latency_ms
            and (
                policy.max_cost_usd_eq is None
                or (cost is not None and budget.cost_reserved + cost <= policy.max_cost_usd_eq)
            )
        ):
            matches.append(candidate)
    return matches
