"""Bounded tenant-scoped LinUCB over observed model executions."""

import asyncio
import hashlib
import json
import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

from app.core.plan_schema import Candidate, Plan
from app.core.policy import OrchestrationSettings, ResolvedPolicy
from app.db.repo_bandit import BanditRepository
from app.providers.registry import Registry

FEATURES = 18
SCHEMA_VERSION = 1


def state_config_hash(settings: OrchestrationSettings) -> str:
    payload = [settings.bandit_ridge, settings.bandit_discount, settings.bandit_window]
    return hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()


def arm_id(
    tenant_id: str,
    provider: str,
    model_id: str,
    node_type: str,
    max_tokens: int,
    temperature: float | None,
) -> str:
    payload = [tenant_id, provider, model_id, node_type, max_tokens, temperature]
    return hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()


def context_vector(
    features: dict[str, Any],
    policy: ResolvedPolicy,
    registry: Registry,
    provider: str,
    model_id: str,
) -> NDArray[np.float64]:
    uncertainty = features.get("uncertainty")
    quota = registry.quotas.get(registry.state_key(provider, model_id))
    fraction = quota.snapshot().get("remaining_fraction") if quota else None
    domains = [0.0] * 4
    for domain in features.get("risk_domains") or []:
        bucket = hashlib.sha256(str(domain).encode()).digest()[0] % len(domains)
        domains[bucket] = 1.0
    values = [
        1.0,
        float(features.get("complexity") or 0),
        float(uncertainty) if uncertainty is not None else 0.0,
        float(uncertainty is None),
        float(bool(features.get("risk_domains"))),
        float(bool(features.get("has_image"))),
        float(bool(features.get("has_audio"))),
        float(bool(features.get("tool_name"))),
        min(
            1.0,
            math.log1p(max(0, features.get("input_tokens_estimate") or 0))
            / math.log1p(policy.max_total_tokens),
        ),
        *domains,
        float(fraction) if fraction is not None else 0.0,
        float(fraction is None),
        0.0,
        0.0,
        0.0,
    ]
    return np.asarray(values, dtype=np.float64)


def vector_with_mode(
    features: dict[str, Any],
    policy: ResolvedPolicy,
    settings: OrchestrationSettings,
    registry: Registry,
    provider: str,
    model_id: str,
) -> NDArray[np.float64]:
    vector = context_vector(features, policy, registry, provider, model_id)
    mode = settings.mode_weights[policy.mode]
    vector[-3:] = [mode.cost, mode.latency, mode.reliability]
    return vector


def ucb(
    document: dict[str, Any] | None,
    vector: NDArray[np.float64],
    settings: OrchestrationSettings,
) -> float:
    if (
        not document
        or document.get("schema_version") != SCHEMA_VERSION
        or document.get("config_hash") != state_config_hash(settings)
    ):
        matrix = np.eye(FEATURES, dtype=np.float64) * settings.bandit_ridge
        target = np.zeros(FEATURES, dtype=np.float64)
    else:
        matrix = np.asarray(document["A"], dtype=np.float64)
        target = np.asarray(document["b"], dtype=np.float64)
        if matrix.shape != (FEATURES, FEATURES) or target.shape != (FEATURES,):
            return 0.0
    try:
        theta = np.linalg.solve(matrix, target)
        uncertainty = math.sqrt(max(0.0, float(vector @ np.linalg.solve(matrix, vector))))
        result = float(theta @ vector) + settings.bandit_alpha * uncertainty
        return result if math.isfinite(result) else 0.0
    except np.linalg.LinAlgError:
        return 0.0


def fit(
    rows: list[dict[str, Any]],
    settings: OrchestrationSettings,
) -> dict[str, Any]:
    matrix = np.eye(FEATURES, dtype=np.float64) * settings.bandit_ridge
    target = np.zeros(FEATURES, dtype=np.float64)
    costs = [float(row["cost_usd_eq"]) for row in rows if row.get("cost_usd_eq") is not None]
    latencies = [float(row["latency_ms"]) for row in rows if row.get("latency_ms") is not None]
    cost_scale = max(costs, default=0.0)
    latency_scale = max(latencies, default=0.0)
    rewards: list[float] = []
    sources: dict[str, int] = {}
    for age, row in enumerate(rows):
        quality = row.get("feedback_rating")
        source = "feedback" if quality is not None else row.get("quality_source")
        if quality is not None:
            quality = (float(quality) + 1) / 2
        else:
            quality = row.get("quality")
        vector = np.asarray(row.get("context_vector"), dtype=np.float64)
        if quality is None or vector.shape != (FEATURES,):
            continue
        weights = row.get("mode_weights") or {}
        reward = float(quality)
        if cost_scale and row.get("cost_usd_eq") is not None:
            reward -= float(weights.get("cost", 0)) * float(row["cost_usd_eq"]) / cost_scale
        if latency_scale and row.get("latency_ms") is not None:
            reward -= float(weights.get("latency", 0)) * float(row["latency_ms"]) / latency_scale
        discount = settings.bandit_discount**age
        matrix += discount * np.outer(vector, vector)
        target += discount * reward * vector
        rewards.append(reward)
        if source:
            sources[str(source)] = sources.get(str(source), 0) + 1
    return {
        "schema_version": SCHEMA_VERSION,
        "config_hash": state_config_hash(settings),
        "A": matrix.tolist(),
        "b": target.tolist(),
        "pulls": len(rows),
        "labeled": len(rewards),
        "mean_reward": sum(rewards) / len(rewards) if rewards else None,
        "reward_sources": sources,
        "window": [row["trace_id"] + ":" + row["action"] for row in rows],
    }


class Bandit:
    def __init__(self, repository: BanditRepository) -> None:
        self.repository = repository
        self.states: dict[str, dict[str, Any]] = {}
        self.locks: dict[str, asyncio.Lock] = {}

    async def load(self, settings: OrchestrationSettings) -> None:
        rows = await self.repository.load(settings.bandit_max_states)
        self.states = {row["arm_id"]: row for row in rows}

    def rank_plan(
        self,
        plan: Plan,
        tenant_id: str,
        features: dict[str, Any],
        policy: ResolvedPolicy,
        settings: OrchestrationSettings,
        registry: Registry,
        temperature: float | None,
    ) -> None:
        if not settings.bandit_enabled:
            return
        for node in plan.nodes:
            if node.type not in {"generate", "fuse"} or len(node.candidates) < 2:
                continue
            scored: list[tuple[Candidate, float, int, float]] = []
            for candidate in node.candidates:
                identifier = arm_id(
                    tenant_id,
                    candidate.provider,
                    candidate.model_id,
                    node.type,
                    node.max_tokens,
                    temperature,
                )
                state = self.states.get(identifier)
                vector = vector_with_mode(
                    features, policy, settings, registry, candidate.provider, candidate.model_id
                )
                scored.append(
                    (
                        candidate,
                        ucb(state, vector, settings),
                        int(state.get("labeled", 0)) if state else 0,
                        ucb(state, vector, settings.model_copy(update={"bandit_alpha": 0.0})),
                    )
                )
            if not any(item[2] for item in scored):
                node.candidates = [item[0] for item in scored]
                node.candidates[0].reasons.append("bandit_cold_start_ranked_prior")
                continue
            ranked = sorted(
                scored,
                key=lambda item: (
                    item[0].provider == "openrouter",
                    item[0].provider != settings.preferred_primary_provider
                    if settings.preferred_primary_provider else False,
                    -item[1],
                    item[0].score,
                ),
            )
            node.candidates = [item[0] for item in ranked]
            for candidate, _value, labeled, _expected in ranked:
                candidate.reasons.append(
                    "linucb_observed_reward" if labeled else "linucb_unobserved_optimism"
                )
            plan.decisions.append(
                {
                    "node_id": node.node_id,
                    "kind": "linucb",
                    "selected_provider": ranked[0][0].provider,
                    "selected_model": ranked[0][0].model_id,
                    "ucb_score": ranked[0][1],
                    "labeled_observations": ranked[0][2],
                    "expected_reward": ranked[0][3],
                    "exploration_selected": ranked[0][0]
                    != max(scored, key=lambda item: item[3])[0],
                }
            )

    async def rebuild(
        self,
        tenant_id: str,
        identifier: str,
        settings: OrchestrationSettings,
    ) -> None:
        lock = self.locks.setdefault(identifier, asyncio.Lock())
        async with lock:
            rows = await self.repository.observations(tenant_id, identifier, settings.bandit_window)
            state = {"tenant_id": tenant_id, "arm_id": identifier, **fit(rows, settings)}
            await self.repository.save(state)
            self.states[identifier] = state
            if len(self.states) > settings.bandit_max_states:
                oldest = next(iter(self.states))
                if oldest != identifier:
                    self.states.pop(oldest)

    async def observe_trace(
        self,
        trace: dict[str, Any],
        policy: ResolvedPolicy,
        settings: OrchestrationSettings,
        registry: Registry,
        temperature: float | None,
    ) -> dict[str, Any]:
        if not settings.bandit_enabled:
            return {"arms_pulled": [], "reason": "disabled"}
        node_limits = {
            node["node_id"]: node["max_tokens"]
            for version in trace["plan_versions"]
            for node in version["nodes"]
            if node["type"] in {"generate", "fuse"}
        }
        records = [
            row
            for row in trace["nodes"]
            if row.get("type") in {"generate", "fuse"} and row.get("node_id") in node_limits
        ]
        pulled = []
        touched: set[str] = set()
        for record in records:
            if not record.get("model_id") or record.get("provider") == "openrouter":
                continue
            action = record["node_id"] + ":" + str(record.get("attempt", 1))
            decision = next(
                (
                    item
                    for version in trace["plan_versions"]
                    for item in version.get("decisions", [])
                    if item.get("kind") == "linucb" and item.get("node_id") == record["node_id"]
                ),
                None,
            )
            identifier = arm_id(
                trace["tenant_id"],
                record["provider"],
                record["model_id"],
                record["type"],
                node_limits[record["node_id"]],
                temperature,
            )
            vector = vector_with_mode(
                trace["features"],
                policy,
                settings,
                registry,
                record["provider"],
                record["model_id"],
            )
            quality = None
            source = None
            if record.get("status") == "failed":
                quality, source = 0.0, "provider_failure"
            elif record["node_id"] == trace["output"].get("answer_node_id"):
                raw = trace["confidence"].get("raw_signals") or {}
                values = [
                    raw[name]
                    for name in ("verifier_agreement", "grounding")
                    if raw.get(name) is not None
                ]
                if values:
                    quality, source = min(values), "independent_verifier"
                elif trace["confidence"].get("calibrated"):
                    quality, source = trace["confidence"]["score"], "calibrated_confidence"
            await self.repository.record_pull(
                {
                    "tenant_id": trace["tenant_id"],
                    "trace_id": trace["trace_id"],
                    "action": action,
                    "arm_id": identifier,
                    "provider": record["provider"],
                    "model_id": record["model_id"],
                    "node_type": record["type"],
                    "context_vector": vector.tolist(),
                    "quality": quality,
                    "quality_source": source,
                    "cost_usd_eq": record.get("cost_usd_eq"),
                    "latency_ms": record.get("latency_ms"),
                    "mode_weights": settings.mode_weights[policy.mode].model_dump(),
                    "exploration_selected": decision.get("exploration_selected")
                    if decision
                    and decision.get("selected_provider") == record["provider"]
                    and decision.get("selected_model") == record["model_id"]
                    else None,
                }
            )
            pulled.append(
                {
                    "arm_id": identifier,
                    "node_id": record["node_id"],
                    "action": action,
                    "quality_source": source,
                }
            )
            touched.add(identifier)
        for identifier in touched:
            await self.rebuild(trace["tenant_id"], identifier, settings)
        answer = next(
            (row for row in pulled if row["node_id"] == trace["output"].get("answer_node_id")), None
        )
        return {
            "arms_pulled": pulled,
            "answer_action": answer["action"] if answer else None,
            "answer_arm_id": answer["arm_id"] if answer else None,
        }

    async def feedback(
        self,
        tenant_id: str,
        trace_id: str,
        action: str,
        rating: float,
        settings: OrchestrationSettings,
    ) -> bool:
        identifier = await self.repository.update_feedback(tenant_id, trace_id, action, rating)
        if identifier is None:
            return False
        await self.rebuild(tenant_id, identifier, settings)
        return True
