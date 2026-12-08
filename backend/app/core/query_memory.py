"""Blend measured execution difficulty from same-tenant vector neighbors."""

import math
from typing import Any

from app.core.policy import OrchestrationSettings, ResolvedPolicy
from app.utils.time import utcnow


def blend_memory(
    features: dict[str, Any],
    rows: list[dict[str, Any]],
    settings: OrchestrationSettings,
) -> bool:
    now = utcnow()
    eligible = [
        row
        for row in rows
        if isinstance(row.get("score"), (int, float))
        and row["score"] >= settings.query_memory_similarity_min
        and isinstance(row.get("observed_difficulty"), (int, float))
        and math.isfinite(row["observed_difficulty"])
        and 0 <= row["observed_difficulty"] <= 1
        and row.get("expires_at") is not None
        and row["expires_at"] > now
    ]
    if len(eligible) < settings.query_memory_min_neighbors:
        features["knn_reason"] = "insufficient_measured_neighbors"
        return False
    denominator = sum(row["score"] for row in eligible)
    if denominator <= 0:
        features["knn_reason"] = "zero_neighbor_similarity"
        return False
    difficulty = sum(row["score"] * row["observed_difficulty"] for row in eligible) / denominator
    previous = features["complexity"]
    weight = settings.query_memory_weight
    features["complexity"] = (1 - weight) * previous + weight * difficulty
    features["uncertainty"] = abs(previous - difficulty)
    features["uncertainty_reason"] = "rule_memory_observation_disagreement"
    features["source_weights"] = {
        key: value * (1 - weight) for key, value in features["source_weights"].items()
    }
    features["source_weights"]["knn"] = weight
    features["knn_reason"] = "measured_tenant_neighbors"
    features["knn_neighbors"] = len(eligible)
    features["knn_observed_difficulty"] = difficulty
    return True


def observed_difficulty(
    trace: dict[str, Any],
    policy: ResolvedPolicy,
) -> float | None:
    if trace["status"] != "ok" or trace["output"].get("partial"):
        return None
    totals = trace["totals"]
    latency = totals.get("latency_ms")
    if not isinstance(latency, (int, float)) or not math.isfinite(latency):
        return None
    ratios = [max(0.0, latency / policy.max_latency_ms)]
    if totals.get("tokens_in") is not None and totals.get("tokens_out") is not None:
        ratios.append((totals["tokens_in"] + totals["tokens_out"]) / policy.max_total_tokens)
    return min(1.0, max(ratios))
