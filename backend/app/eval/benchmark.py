"""Measured fixed-baseline comparisons with explicit ground-truth or judge provenance."""

import asyncio
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from statistics import mean
from typing import Any

import structlog

from app.core import analytics
from app.core.inference import InferenceRequest, reference_cost
from app.core.orchestration import run as infer
from app.core.policy import RequestPolicy
from app.core.shadow import evaluate, quota_safe, selected_baseline
from app.db.models import Identity
from app.providers.base import GenRequest, ProviderError
from app.services import Services
from app.utils.ids import new_id
from app.utils.time import utcnow

log = structlog.get_logger()


def truth_score(answer: str, expected: str) -> float:
    actual = " ".join(answer.casefold().split())
    target = " ".join(expected.casefold().split())
    try:
        return float(Decimal(actual) == Decimal(target))
    except InvalidOperation:
        return float(actual == target)


async def evaluate_item(
    services: Services, benchmark: dict[str, Any], item: dict[str, Any]
) -> dict[str, Any]:
    settings = services.orchestration
    text = item["text"]
    max_tokens = min(settings.benchmark_max_tokens, settings.shadow_max_tokens)
    baseline = selected_baseline(services, text, max_tokens)
    if baseline is None:
        return {"status": "unjudged", "reason": "large_baseline_unavailable"}
    if not quota_safe(services, *baseline, settings.shadow_quota_min_fraction):
        return {"status": "unjudged", "reason": "baseline_quota_reserved_for_live_traffic"}
    identity = Identity(
        key_id=benchmark["api_key_id"],
        tenant_id=benchmark["tenant_id"],
        name="Benchmark worker",
        role="user",
        created_at=utcnow(),
    )
    adaptive = await infer(
        services,
        identity,
        new_id(),
        InferenceRequest(text=text, policy=RequestPolicy(mode=item["mode"], max_tokens=max_tokens)),
        request_origin={
            "type": "benchmark",
            "run_id": benchmark["run_id"],
            "item_id": item["item_id"],
        },
    )
    if adaptive["status"] != "ok" or not adaptive["answer"] or not adaptive["provider"]:
        return {
            "status": "unjudged",
            "reason": "adaptive_incomplete",
            "adaptive_trace_id": adaptive["trace_id"],
        }
    if item.get("expected") is None or item.get("judge_strategy") == "independent":
        result = await evaluate(
            services,
            {
                "text": text,
                "max_tokens": max_tokens,
                "temperature": None,
                "adaptive_answer": adaptive["answer"],
                "adaptive_provider": adaptive["provider"],
                "adaptive_model": adaptive["model_id"],
                "adaptive_latency_ms": adaptive["totals"]["latency_ms"],
                "adaptive_tokens_in": adaptive["totals"]["tokens_in"],
                "adaptive_tokens_out": adaptive["totals"]["tokens_out"],
                "adaptive_cost_usd_eq": adaptive["totals"]["cost_usd_eq"],
            },
            include_answers=True,
        )
        result["scoring"] = (
            "independent_cross_family_judge" if result["status"] == "judged" else None
        )
    else:
        provider, model_id = baseline
        baseline_result = await services.registry.generate(
            provider,
            GenRequest(
                model_id=model_id,
                messages=[{"role": "user", "content": text}],
                max_tokens=max_tokens,
            ),
        )
        if not baseline_result.text.strip() or baseline_result.finish_reason in {
            "length",
            "MAX_TOKENS",
        }:
            return {
                "status": "unjudged",
                "reason": "baseline_incomplete",
                "adaptive_trace_id": adaptive["trace_id"],
            }
        info = services.registry.models[baseline]
        cost = reference_cost(info, baseline_result.tokens_in, baseline_result.tokens_out)
        a_score = truth_score(adaptive["answer"], item["expected"])
        b_score = truth_score(baseline_result.text, item["expected"])
        result = {
            "status": "judged",
            "scoring": "ground_truth_exact_or_numeric",
            "adaptive": {
                "answer": adaptive["answer"],
                "provider": adaptive["provider"],
                "model_id": adaptive["model_id"],
                "latency_ms": adaptive["totals"]["latency_ms"],
                "tokens_in": adaptive["totals"]["tokens_in"],
                "tokens_out": adaptive["totals"]["tokens_out"],
                "cost_usd_eq": adaptive["totals"]["cost_usd_eq"],
                "quality": a_score,
            },
            "baseline": {
                "answer": baseline_result.text,
                "provider": provider,
                "model_id": model_id,
                "latency_ms": baseline_result.latency_ms,
                "tokens_in": baseline_result.tokens_in,
                "tokens_out": baseline_result.tokens_out,
                "cost_usd_eq": cost["cost_usd_eq"],
                "cost_reason": cost["cost_reason"],
                "quality": b_score,
            },
            "quality_delta": a_score - b_score,
        }
    result["adaptive_trace_id"] = adaptive["trace_id"]
    return result


def summarize(rows: list[dict[str, Any]], minimum: int) -> dict[str, Any]:
    judged = [row for row in rows if row.get("result", {}).get("status") == "judged"]
    a = [float(row["result"]["adaptive"]["quality"]) for row in judged]
    b = [float(row["result"]["baseline"]["quality"]) for row in judged]
    wrapped = [{"shadow": row["result"]} for row in judged]
    savings = analytics.savings(wrapped, minimum, False)
    categories: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        categories[str(row.get("category") or "uncategorized")].append(row)

    def category_summary(group: list[dict[str, Any]]) -> dict[str, Any]:
        paired = [item for item in group if item.get("result", {}).get("status") == "judged"]
        adaptive = [float(item["result"]["adaptive"]["quality"]) for item in paired]
        baseline = [float(item["result"]["baseline"]["quality"]) for item in paired]
        paired_savings = analytics.savings(
            [{"shadow": item["result"]} for item in paired], minimum, False
        )
        return {
            "total": len(group),
            "judged": len(paired),
            "unjudged": len(group) - len(paired),
            "adaptive_mean_quality": mean(adaptive) if adaptive else None,
            "baseline_mean_quality": mean(baseline) if baseline else None,
            "quality_retained_pct": (
                100 * mean(adaptive) / mean(baseline) if baseline and mean(baseline) > 0 else None
            ),
            "paired_metrics": paired_savings["metrics"],
            "cost_label": paired_savings["cost_label"],
            "latency_basis": paired_savings["latency_basis"],
        }

    return {
        "total": len(rows),
        "judged": len(judged),
        "unjudged": len(rows) - len(judged),
        "adaptive_mean_quality": mean(a) if a else None,
        "baseline_mean_quality": mean(b) if b else None,
        "quality_retained_pct": 100 * mean(a) / mean(b) if b and mean(b) > 0 else None,
        "paired_metrics": savings["metrics"],
        "cost_label": savings["cost_label"],
        "latency_basis": savings["latency_basis"],
        "categories": {name: category_summary(group) for name, group in sorted(categories.items())},
    }


async def worker(services: Services) -> None:
    while True:
        settings = services.orchestration
        if (
            services.database_ready
            and services.runtime.jobs_allowed.is_set()
            and services.runtime.inflight == 0
        ):
            try:
                row = await services.benchmarks.lease(settings.benchmark_lease_seconds)
                if row:
                    async with services.runtime.job_slot():
                        while True:
                            await services.runtime.job_checkpoint()
                            item = await services.benchmarks.next_item(row)
                            if item is None:
                                await services.benchmarks.finish(row)
                                break
                            try:
                                outcome = await evaluate_item(services, row, item)
                            except asyncio.CancelledError:
                                raise
                            except ProviderError as exc:
                                outcome = {
                                    "status": "unjudged",
                                    "reason": exc.provider + ":" + exc.code,
                                }
                            except Exception as exc:
                                log.warning("benchmark_item_failed", error_type=type(exc).__name__)
                                outcome = {"status": "unjudged", "reason": type(exc).__name__}
                            if not await services.benchmarks.finish_item(
                                row, item, outcome, settings.benchmark_lease_seconds
                            ):
                                break
                    continue
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("benchmark_worker_error", error_type=type(exc).__name__)
        await asyncio.sleep(settings.benchmark_poll_seconds)
