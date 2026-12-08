"""Tenant-scoped, measured review data shared by the UI and exports."""

from collections import Counter
from datetime import timedelta
from typing import Any
import re

from app.core import analytics
from app.eval.benchmark import summarize
from app.services import Services
from app.utils.time import utcnow


def request_label(row: dict[str, Any]) -> str:
    preview = str((row.get("input") or {}).get("text_preview") or "").strip()
    words = re.findall(r"[\w'-]+", preview, re.UNICODE)
    if words:
        return " ".join(words[:6]) + ("…" if len(words) > 6 else "")
    modalities = (row.get("input") or {}).get("modalities") or []
    if "audio" in modalities:
        return "Audio request"
    if "image" in modalities:
        return "Image request"
    return "Inference request"


async def build_snapshot(services: Services, tenant_id: str, days: int) -> dict[str, Any]:
    generated = utcnow()
    since = generated - timedelta(days=days)
    rows, truncated = await services.analytics.traces_since(
        tenant_id, since, services.orchestration.analytics_sample_cap
    )
    bandit_rows, bandit_truncated = await services.analytics.bandit_since(
        tenant_id, since, services.orchestration.analytics_sample_cap
    )
    ratings = await services.analytics.ratings(tenant_id, [row["trace_id"] for row in rows])
    bandit = analytics.bandit(bandit_rows, bandit_truncated)
    rewards = await services.analytics.arm_rewards(
        tenant_id, [item["arm_id"] for item in bandit["items"]]
    )
    for item in bandit["items"]:
        item["estimated_reward"] = rewards.get(item["arm_id"])
    savings = analytics.savings(rows, services.orchestration.shadow_min_pairs, truncated)
    model_results = analytics.models(rows, truncated)
    calibration_results = analytics.calibration(rows, ratings, truncated)
    savings["job_status_counts"] = await services.analytics.shadow_counts(tenant_id, since)
    runs = await services.benchmarks.list_owned(tenant_id, 20)
    benchmark_items: list[dict[str, Any]] = []
    for run in runs:
        results = await services.benchmarks.results(tenant_id, run["run_id"])
        benchmark_items.append(
            {
                "run_id": run["run_id"],
                "status": run.get("status", "unknown"),
                "created_at": run.get("created_at"),
                "summary": summarize(results, services.orchestration.shadow_min_pairs),
            }
        )
    documents = await services.kb.list_documents(tenant_id, 0, 100)
    feature_counts: Counter[str] = Counter()
    for row in rows:
        if row.get("status") not in {"ok", "cached", "degraded"}:
            continue
        versions = row.get("plan_versions") or []
        node_types = (
            {node.get("type") for node in (versions[-1].get("nodes") or [])} if versions else set()
        )
        for name in (
            "generate",
            "retrieve",
            "stt",
            "vision_describe",
            "tool_calc",
            "tool_sympy",
            "verify_llm",
            "cache_lookup",
        ):
            if name in node_types:
                feature_counts[name] += 1
    return {
        "generated_at": generated,
        "period_days": days,
        "sample_truncated": truncated,
        "overview": analytics.overview(rows, truncated),
        "requests_series": analytics.timeseries(rows, "requests", "day", truncated),
        "latency_series": analytics.timeseries(rows, "latency_ms", "day", truncated),
        "models": model_results,
        "pathways": analytics.pathways(rows, truncated),
        "calibration": calibration_results,
        "savings": savings,
        "bandit": bandit,
        "knowledge": {
            "items": [
                {
                    "doc_id": item.get("doc_id"),
                    "filename": item.get("filename") or item.get("name"),
                    "status": item.get("status"),
                    "created_at": item.get("created_at"),
                }
                for item in documents
            ],
            "listed_limit": 100,
        },
        "benchmarks": benchmark_items,
        "recent_traces": [
            {
                "request_label": request_label(row),
                "created_at": row.get("created_at"),
                "status": row.get("status"),
                "latency_ms": (row.get("totals") or {}).get("latency_ms"),
                "tokens_in": (row.get("totals") or {}).get("tokens_in"),
                "tokens_out": (row.get("totals") or {}).get("tokens_out"),
                "reference_cost_usd": (row.get("totals") or {}).get("cost_usd_eq"),
                "confidence": (row.get("confidence") or {}).get("score"),
            }
            for row in rows[:100]
        ],
        "providers": services.registry.health(),
        "feature_results": dict(feature_counts),
        "coverage": {
            "inference": len(rows) > 0,
            "audio_understanding": feature_counts["stt"] > 0,
            "image_understanding": feature_counts["vision_describe"] > 0,
            "retrieval": feature_counts["retrieve"] > 0,
            "calculation_tools": feature_counts["tool_calc"] + feature_counts["tool_sympy"] > 0,
            "llm_verification": feature_counts["verify_llm"] > 0,
            "model_routing": model_results["model_calls"] > 0,
            "confidence_feedback": calibration_results["sample_size"] > 0,
            "shadow_evaluation": savings["paired_samples"] > 0,
            "knowledge_base": bool(documents),
            "benchmarks": any(item["summary"]["judged"] > 0 for item in benchmark_items),
        },
        "methodology": (
            "Based on recorded activity in the selected period. Empty sections have no "
            "recorded result, and unavailable measurements are shown as not measured."
        ),
    }
