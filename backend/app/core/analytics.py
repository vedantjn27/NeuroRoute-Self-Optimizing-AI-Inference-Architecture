"""Measured tenant analytics with explicit sample limits and missing-data labels."""

from collections import Counter, defaultdict
from datetime import UTC, datetime
from hashlib import sha256
from statistics import mean
from typing import Any

import numpy as np

from app.db.repo_traces import request_label


def metric(values: list[float]) -> dict[str, Any]:
    ordered = sorted(values)
    return {
        "mean": mean(ordered) if ordered else None,
        "samples": len(ordered),
        "p50": ordered[(len(ordered) - 1) // 2] if ordered else None,
        "p95": ordered[max(0, (95 * len(ordered) + 99) // 100 - 1)] if ordered else None,
    }


def overview(rows: list[dict[str, Any]], truncated: bool) -> dict[str, Any]:
    completed = [r for r in rows if r.get("status") in {"ok", "cached", "degraded"}]
    costs = [r.get("totals", {}).get("cost_usd_eq") for r in rows]
    latencies = [r.get("totals", {}).get("latency_ms") for r in rows]
    tokens = [r.get("totals", {}).get("tokens_in") for r in rows]
    tokens_out = [r.get("totals", {}).get("tokens_out") for r in rows]
    return {
        "requests": len(rows),
        "completed": len(completed),
        "status_counts": dict(Counter(str(r.get("status")) for r in rows)),
        "latency_ms": metric([float(v) for v in latencies if v is not None]),
        "tokens_in": sum(v for v in tokens if v is not None),
        "tokens_out": sum(v for v in tokens_out if v is not None),
        "token_usage_complete": all(v is not None for v in tokens + tokens_out),
        "equivalent_cost_usd": sum(v for v in costs if v is not None),
        "cost_sample_count": sum(v is not None for v in costs),
        "cost_complete": all(v is not None for v in costs),
        "escalation_rate": sum(bool(r.get("escalations")) for r in rows) / len(rows)
        if rows
        else None,
        "cache_hit_rate": sum(r.get("status") == "cached" for r in rows) / len(rows)
        if rows
        else None,
        "sample_truncated": truncated,
    }


def pathways(rows: list[dict[str, Any]], truncated: bool) -> dict[str, Any]:
    shapes: Counter[str] = Counter()
    for row in rows:
        versions = row.get("plan_versions") or []
        if not versions:
            continue
        nodes = versions[-1].get("nodes") or []
        types = {n.get("node_id"): str(n.get("type")) for n in nodes}
        shape = " | ".join(
            sorted(
                str(n.get("type"))
                + "<-"
                + ",".join(sorted(types.get(dep, "unknown") for dep in n.get("dependencies", [])))
                for n in nodes
            )
        )
        shapes[shape] += 1
    return {
        "items": [{"shape": shape, "count": count} for shape, count in shapes.most_common(50)],
        "sample_size": sum(shapes.values()),
        "other_shapes": sum(shapes.values()) - sum(count for _, count in shapes.most_common(50)),
        "sample_truncated": truncated,
    }


def models(rows: list[dict[str, Any]], truncated: bool) -> dict[str, Any]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        for node in row.get("nodes") or []:
            if node.get("provider") and node.get("provider") != "internal" and node.get("model_id"):
                groups[(node["provider"], node["model_id"])].append(node)
    total = sum(len(v) for v in groups.values())
    items = []
    for (provider, model_id), nodes in sorted(groups.items()):
        latency = metric([float(n["latency_ms"]) for n in nodes if n.get("latency_ms") is not None])
        items.append(
            {
                "provider": provider,
                "model_id": model_id,
                "calls": len(nodes),
                "usage_share": len(nodes) / total if total else None,
                "latency_ms": latency,
                "error_rate": sum(n.get("status") != "ok" for n in nodes) / len(nodes),
                "measured_tokens": sum(
                    (n.get("tokens_in") or 0) + (n.get("tokens_out") or 0) for n in nodes
                ),
                "unknown_usage_calls": sum(
                    n.get("tokens_in") is None or n.get("tokens_out") is None for n in nodes
                ),
            }
        )
    return {
        "items": items,
        "model_calls": total,
        "sample_truncated": truncated,
        "quota_consumed": None,
        "quota_reason": "provider_quota_is_not_tenant_attributable",
    }


def bandit(rows: list[dict[str, Any]], truncated: bool) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[row["arm_id"]].append(row)
    items = []
    for arm_id, pulls in sorted(groups.items()):
        labels = [
            (float(r["feedback_rating"]) + 1) / 2
            if r.get("feedback_rating") is not None
            else float(r["quality"])
            for r in pulls
            if r.get("feedback_rating") is not None or r.get("quality") is not None
        ]
        items.append(
            {
                "arm_id": arm_id,
                "provider": pulls[0].get("provider"),
                "model_id": pulls[0].get("model_id"),
                "pulls": len(pulls),
                "labeled": len(labels),
                "mean_observed_quality": mean(labels) if labels else None,
                "feedback_labeled": sum(r.get("feedback_rating") is not None for r in pulls),
            }
        )
    return {
        "items": items,
        "pulls": len(rows),
        "sample_truncated": truncated,
        "exploration_share": (
            sum(r.get("exploration_selected") is True for r in rows)
            / sum(r.get("exploration_selected") is not None for r in rows)
            if any(r.get("exploration_selected") is not None for r in rows)
            else None
        ),
        "exploration_samples": sum(r.get("exploration_selected") is not None for r in rows),
        "exploration_reason": None
        if any(r.get("exploration_selected") is not None for r in rows)
        else "no_labeled_routing_decisions",
    }


def calibration(
    rows: list[dict[str, Any]], ratings: dict[str, float], truncated: bool
) -> dict[str, Any]:
    bins: dict[int, list[tuple[float, float]]] = defaultdict(list)
    versions = set()
    calibrated_count = 0
    for row in rows:
        confidence = row.get("confidence") or {}
        score = confidence.get("score")
        rating = ratings.get(row.get("trace_id", ""))
        if score is None or rating is None:
            continue
        bins[min(9, int(float(score) * 10))].append((float(score), (rating + 1) / 2))
        calibrated_count += bool(confidence.get("calibrated"))
        versions.add(confidence.get("calibrator_version") or "uncalibrated")
    count = sum(len(v) for v in bins.values())
    items = [
        {
            "lower": i / 10,
            "upper": (i + 1) / 10,
            "samples": len(bins[i]),
            "mean_confidence": mean(x for x, _ in bins[i]) if bins[i] else None,
            "observed_positive_rate": mean(y for _, y in bins[i]) if bins[i] else None,
        }
        for i in range(10)
    ]
    ece = (
        sum(
            len(v) / count * abs(mean(x for x, _ in v) - mean(y for _, y in v))
            for v in bins.values()
            if v
        )
        if count
        else None
    )
    return {
        "bins": items,
        "ece": ece,
        "sample_size": count,
        "calibrated_samples": calibrated_count,
        "uncalibrated_samples": count - calibrated_count,
        "calibrator_versions": sorted(str(v) for v in versions),
        "label_source": "explicit_tenant_feedback",
        "sample_truncated": truncated,
        "reason": None if count else "no_rated_confidence_pairs",
    }


def paired_interval(values: list[float], minimum: int, seed_label: str) -> dict[str, Any]:
    if len(values) < minimum:
        return {
            "mean": mean(values) if values else None,
            "ci95": None,
            "samples": len(values),
            "reason": "interval_needs_more_pairs" if values else "insufficient_paired_samples",
        }
    seed = int.from_bytes(sha256(seed_label.encode()).digest()[:8], "big")
    rng = np.random.default_rng(seed)
    data = np.asarray(values, dtype=np.float64)
    bootstrap = sorted(
        float(np.mean(rng.choice(data, size=len(data), replace=True))) for _ in range(500)
    )
    return {
        "mean": mean(values),
        "ci95": [bootstrap[12], bootstrap[487]],
        "samples": len(values),
        "reason": None,
        "ci_crosses_zero": bootstrap[12] <= 0 <= bootstrap[487],
    }


def savings(rows: list[dict[str, Any]], minimum: int, truncated: bool) -> dict[str, Any]:
    judged = [r for r in rows if (r.get("shadow") or {}).get("status") == "judged"]
    pairs: dict[str, list[float]] = {
        "quality_delta": [],
        "cost_saved_usd_eq": [],
        "cost_saved_pct": [],
        "latency_saved_ms": [],
        "tokens_saved": [],
    }
    for row in judged:
        shadow = row["shadow"]
        a, b = shadow["adaptive"], shadow["baseline"]
        pairs["quality_delta"].append(float(a["quality"] - b["quality"]))
        if a.get("cost_usd_eq") is not None and b.get("cost_usd_eq") is not None:
            pairs["cost_saved_usd_eq"].append(float(b["cost_usd_eq"] - a["cost_usd_eq"]))
            if b["cost_usd_eq"] > 0:
                pairs["cost_saved_pct"].append(
                    100 * float(b["cost_usd_eq"] - a["cost_usd_eq"]) / b["cost_usd_eq"]
                )
        if a.get("latency_ms") is not None and b.get("latency_ms") is not None:
            pairs["latency_saved_ms"].append(float(b["latency_ms"] - a["latency_ms"]))
        if all(
            v is not None
            for v in (
                a.get("tokens_in"),
                a.get("tokens_out"),
                b.get("tokens_in"),
                b.get("tokens_out"),
            )
        ):
            pairs["tokens_saved"].append(
                float(b["tokens_in"] + b["tokens_out"] - a["tokens_in"] - a["tokens_out"])
            )
    recent = []
    by_mode: dict[str, dict[str, Any]] = {}
    for row in rows:
        shadow = row.get("shadow") or {}
        if shadow.get("source") != "interactive_comparison":
            continue
        adaptive = shadow.get("adaptive") or {}
        baseline = shadow.get("baseline") or {}
        judged_pair = shadow.get("status") == "judged"
        mode = shadow.get("mode") or (row.get("policy") or {}).get("mode")
        if mode in {"eco", "balanced", "accuracy", "realtime"}:
            summary = by_mode.setdefault(
                mode,
                {"mode": mode, "comparisons": 0, "quality_scored": 0, "joint_wins": 0,
                 "quality_deltas": [], "latency_savings": [], "cost_savings": []},
            )
            summary["comparisons"] += 1
            if judged_pair:
                summary["quality_scored"] += 1
                if shadow.get("quality_delta") is not None:
                    summary["quality_deltas"].append(float(shadow["quality_delta"]))
                if (
                    adaptive.get("latency_ms") is not None
                    and baseline.get("latency_ms") is not None
                ):
                    summary["latency_savings"].append(
                        float(baseline["latency_ms"] - adaptive["latency_ms"])
                    )
                if (
                    adaptive.get("cost_usd_eq") is not None
                    and baseline.get("cost_usd_eq") is not None
                ):
                    summary["cost_savings"].append(
                        float(baseline["cost_usd_eq"] - adaptive["cost_usd_eq"])
                    )
                if (
                    shadow.get("quality_delta") is not None
                    and shadow["quality_delta"] >= 0
                    and adaptive.get("latency_ms") is not None
                    and baseline.get("latency_ms") is not None
                    and adaptive.get("cost_usd_eq") is not None
                    and baseline.get("cost_usd_eq") is not None
                    and adaptive["latency_ms"] < baseline["latency_ms"]
                    and adaptive["cost_usd_eq"] < baseline["cost_usd_eq"]
                ):
                    summary["joint_wins"] += 1
        recent.append({
            "label": request_label(row.get("input")),
            "mode": mode,
            "created_at": row.get("created_at"),
            "status": shadow.get("status"),
            "reason": shadow.get("reason"),
            "adaptive_model": adaptive.get("model_id"),
            "baseline_model": baseline.get("model_id"),
            "quality_delta": shadow.get("quality_delta") if judged_pair else None,
            "latency_saved_ms": (
                baseline["latency_ms"] - adaptive["latency_ms"]
                if judged_pair and baseline.get("latency_ms") is not None
                and adaptive.get("latency_ms") is not None else None
            ),
            "cost_saved_usd_eq": (
                baseline["cost_usd_eq"] - adaptive["cost_usd_eq"]
                if judged_pair and baseline.get("cost_usd_eq") is not None
                and adaptive.get("cost_usd_eq") is not None else None
            ),
        })
    for summary in by_mode.values():
        for key, output_key in (
            ("quality_deltas", "quality_delta"),
            ("latency_savings", "latency_saved_ms"),
            ("cost_savings", "cost_saved_usd_eq"),
        ):
            values = summary.pop(key)
            summary[output_key] = mean(values) if values else None
    return {
        "paired_samples": len(judged),
        "recent_comparisons": recent[:10],
        "by_mode": [
            by_mode[mode]
            for mode in ("eco", "balanced", "accuracy", "realtime")
            if mode in by_mode
        ],
        "joint_wins": sum(summary["joint_wins"] for summary in by_mode.values()),
        "eligible_shadow_jobs": sum(bool(r.get("shadow")) for r in rows),
        "metrics": {
            key: paired_interval(values, minimum, key + str(len(rows)))
            for key, values in pairs.items()
        },
        "cost_label": "Equivalent cost (reference pricing), not billed spend",
        "latency_basis": "adaptive_end_to_end_vs_baseline_model_call",
        "shadow_judge_overhead_included": False,
        "sample_truncated": truncated,
    }


def timeseries(
    rows: list[dict[str, Any]], metric_name: str, interval: str, truncated: bool
) -> dict[str, Any]:
    groups: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        timestamp = row.get("created_at")
        if not isinstance(timestamp, datetime):
            continue
        stamp = timestamp.astimezone(UTC).strftime(
            "%Y-%m-%dT%H:00:00Z" if interval == "hour" else "%Y-%m-%d"
        )
        if metric_name == "requests":
            groups[stamp].append(1.0)
        elif metric_name == "cache_hits":
            groups[stamp].append(float(row.get("status") == "cached"))
        else:
            value = (row.get("totals") or {}).get(metric_name)
            if value is not None:
                groups[stamp].append(float(value))
    return {
        "metric": metric_name,
        "interval": interval,
        "items": [
            {
                "bucket": key,
                "value": sum(values)
                if metric_name
                in {"requests", "cache_hits", "cost_usd_eq", "tokens_in", "tokens_out"}
                else mean(values),
                "samples": len(values),
            }
            for key, values in sorted(groups.items())
        ],
        "sample_truncated": truncated,
    }
