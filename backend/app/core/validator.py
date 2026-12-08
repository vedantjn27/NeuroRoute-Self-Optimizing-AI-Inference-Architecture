"""Reject malformed, oversized or unexecutable graphs before compilation."""

from app.core.budget import Budget
from app.core.plan_schema import Plan
from app.core.policy import OrchestrationSettings, ResolvedPolicy
from app.providers.base import Capability
from app.providers.registry import Registry


def validate_plan(
    plan: Plan, registry: Registry, policy: ResolvedPolicy, settings: OrchestrationSettings
) -> None:
    nodes = {node.node_id: node for node in plan.nodes}
    if not nodes or len(nodes) != len(plan.nodes) or len(nodes) > settings.max_nodes:
        raise ValueError("invalid_node_count_or_duplicate_ids")
    if plan.output_node not in nodes:
        raise ValueError("missing_output_node")
    visited: set[str] = set()
    active: set[str] = set()

    def visit(identifier: str) -> None:
        if identifier not in nodes or identifier in active:
            raise ValueError("missing_dependency_or_cycle")
        if identifier in visited:
            return
        active.add(identifier)
        node = nodes[identifier]
        if (
            node.type
            not in {
                "abstain",
                "retrieve",
                "stt",
                "vision_describe",
                "tool_calc",
                "tool_sympy",
                "cache_lookup",
            }
            and not node.candidates
        ):
            raise ValueError("missing_model_candidates")
        for candidate in node.candidates:
            if not policy.permits(candidate.provider) or not registry.eligible(
                candidate.provider, candidate.model_id, Capability.TEXT
            ):
                raise ValueError("candidate_unavailable")
        if node.max_tokens > policy.max_tokens:
            raise ValueError("node_token_limit_exceeded")
        if node.type == "fuse" and not node.dependencies:
            raise ValueError("fuse_requires_inputs")
        for dependency in node.dependencies:
            visit(dependency)
        active.remove(identifier)
        visited.add(identifier)

    visit(plan.output_node)
    if visited != set(nodes):
        raise ValueError("disconnected_graph")
    # Preflight first-attempt reservations; retries are separately reserved at runtime.
    budget = Budget(policy, settings)
    token_estimate = 0
    cost_estimate = 0.0
    critical: dict[str, float] = {}

    def estimate_node(identifier: str) -> None:
        nonlocal token_estimate, cost_estimate
        if identifier in critical:
            return
        node = nodes[identifier]
        for dependency in node.dependencies:
            estimate_node(dependency)
        if node.type in {
            "abstain",
            "retrieve",
            "stt",
            "vision_describe",
            "tool_calc",
            "tool_sympy",
            "cache_lookup",
        }:
            critical[identifier] = 0
            return
        candidate = node.candidates[0]
        model = registry.models[(candidate.provider, candidate.model_id)]
        content = node.prompt
        if node.type == "fuse":
            # Reserve a conservative character prior for generated branch answers.
            content += settings.fuse_prompt + " " * int(
                sum(nodes[d].max_tokens for d in node.dependencies)
                * settings.cold_input_characters_per_token
            )
        tokens, cost = budget.estimate(
            [{"role": "user", "content": content}], node.max_tokens, model
        )
        token_estimate += tokens
        if policy.max_cost_usd_eq is not None:
            if cost is None:
                raise ValueError("unknown_price_for_cost_bound")
            cost_estimate += cost
        critical[identifier] = candidate.latency_ms + max(
            (critical[d] for d in node.dependencies), default=0
        )

    estimate_node(plan.output_node)
    if (
        token_estimate > policy.max_total_tokens
        or critical[plan.output_node] > policy.max_latency_ms
        or (policy.max_cost_usd_eq is not None and cost_estimate > policy.max_cost_usd_eq)
    ):
        raise ValueError("estimated_plan_budget_exceeded")
