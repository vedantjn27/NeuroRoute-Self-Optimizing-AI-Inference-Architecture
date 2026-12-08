"""Quota guarded, paired shadow evaluation of completed text requests."""

import asyncio
import hashlib
import json
import math
import secrets
import time
from typing import Any

import structlog
from pydantic import Field, ValidationError, model_validator

from app.core.confidence import model_family
from app.core.inference import reference_cost
from app.core.policy import OrchestrationSettings, StrictModel
from app.providers.base import Capability, GenRequest, ProviderError
from app.services import Services

log = structlog.get_logger()


class PairVerdict(StrictModel):
    score_a: float = Field(ge=0, le=1)
    score_b: float = Field(ge=0, le=1)
    winner: str = Field(pattern="^(a|b|tie)$")
    rationale: str = Field(max_length=500)

    @model_validator(mode="after")
    def consistent(self) -> "PairVerdict":
        expected = (
            "a" if self.score_a > self.score_b else "b" if self.score_b > self.score_a else "tie"
        )
        if self.winner != expected:
            raise ValueError("judge_winner_score_mismatch")
        return self


def selected_baseline(services: Services, text: str, max_tokens: int) -> tuple[str, str] | None:
    """The configured large direct-call comparator; never silently substitute another model."""
    provider = services.orchestration.comparison_baseline_provider
    model_id = services.orchestration.comparison_baseline_model
    if provider == "openrouter":
        return None
    info = services.registry.models.get((provider, model_id))
    if not info:
        return None
    estimated = max_tokens + math.ceil(
        len(text) / services.registry.policy.input_characters_per_token
    )
    if info.get("context_window") and estimated > info["context_window"]:
        return None
    return (provider, model_id) if services.registry.eligible(
        provider, model_id, Capability.TEXT, estimated
    ) else None


def should_sample(trace_id: str, rate: float) -> bool:
    value = int.from_bytes(hashlib.sha256(trace_id.encode()).digest()[:8], "big") / 2**64
    return value < rate


def eligible_request(body: Any, trace: dict[str, Any], settings: OrchestrationSettings) -> bool:
    return bool(
        settings.shadow_enabled
        and settings.shadow_sample_rate > 0
        and trace.get("status") == "ok"
        and not trace.get("output", {}).get("partial")
        and trace.get("output", {}).get("text")
        and not body.doc_ids
        and not body.search_knowledge
        and not trace.get("features", {}).get("retrieval_requested")
        and not body.tool
        and not body.provider
        and body.policy.max_cost_usd_eq is None
        and body.policy.allow_providers is None
        and not body.policy.deny_providers
        and body.policy.min_confidence is None
        and body.policy.abstain_below is None
        and not body.policy.require_citations
        and not trace.get("input", {}).get("has_image")
        and not trace.get("input", {}).get("has_audio")
        and not trace.get("features", {}).get("risk_domains")
        and not trace.get("features", {}).get("time_sensitive")
        and not trace.get("features", {}).get("needs_retrieval")
        and body.policy.device_profile.network != "offline"
    )


async def enqueue(
    services: Services, body: Any, trace: dict[str, Any], settings: OrchestrationSettings
) -> None:
    if not eligible_request(body, trace, settings) or not should_sample(
        trace["trace_id"], settings.shadow_sample_rate
    ):
        return
    max_tokens = min(body.policy.resolve(settings).max_tokens, settings.shadow_max_tokens)
    baseline = selected_baseline(services, body.text, max_tokens)
    if baseline is None or not body.policy.resolve(settings).permits(baseline[0]):
        return
    answer_node = next(
        (
            node
            for node in reversed(trace["nodes"])
            if node.get("node_id") == trace["output"].get("answer_node_id")
        ),
        None,
    )
    if answer_node is None or answer_node.get("provider") == "internal":
        return
    await services.shadow_jobs.enqueue(
        trace,
        body.text,
        max_tokens,
        body.temperature,
        answer_node,
        services.runtime.settings.shadow_job_retention_seconds,
    )


def quota_safe(services: Services, provider: str, model_id: str, threshold: float) -> bool:
    for name in (model_id, "__provider__"):
        _, quota = services.registry.state(services.registry.state_key(provider, name))
        fraction = quota.snapshot()["remaining_fraction"]
        if fraction is not None and fraction < threshold:
            return False
    return True


def select_judge(
    services: Services, excluded_families: set[str], threshold: float
) -> tuple[str, str] | None:
    candidates: list[tuple[int, int, int, str, str]] = []
    for (provider, model_id), info in services.registry.models.items():
        family = model_family(info)
        if provider == "openrouter" or family is None or family in excluded_families:
            continue
        if not services.registry.eligible(provider, model_id, Capability.TEXT):
            continue
        if not quota_safe(services, provider, model_id, threshold):
            continue
        stats = services.registry.stats.get(services.registry.state_key(provider, model_id), {})
        candidates.append(
            (
                -int(stats.get("ok") or 0),
                int(stats.get("errors") or 0),
                0 if Capability.JSON_MODE.value in info.get("capabilities", []) else 1,
                provider,
                model_id,
            )
        )
    if not candidates:
        return None
    _, _, _, provider, model_id = min(candidates)
    return provider, model_id


async def evaluate(
    services: Services, job: dict[str, Any], *, include_answers: bool = False,
    allow_unjudged_pair: bool = False,
) -> dict[str, Any]:
    settings = services.orchestration
    baseline = selected_baseline(services, job["text"], job["max_tokens"])
    if baseline is None:
        return {"status": "skipped", "reason": "large_baseline_unavailable"}
    provider, model_id = baseline
    if not quota_safe(services, provider, model_id, settings.shadow_quota_min_fraction):
        return {"status": "paused", "reason": "baseline_quota_reserved_for_live_traffic"}
    origin = services.registry.models.get((job["adaptive_provider"], job["adaptive_model"]))
    baseline_info = services.registry.models[(provider, model_id)]
    families = {
        value for value in (model_family(origin or {}), model_family(baseline_info)) if value
    }
    if not families:
        return {"status": "skipped", "reason": "generator_family_unknown"}
    judge = select_judge(services, families, settings.shadow_quota_min_fraction)
    if judge is None and not allow_unjudged_pair:
        return {"status": "paused", "reason": "independent_judge_or_quota_unavailable"}
    adaptive_record = {
        "provider": job["adaptive_provider"],
        "model_id": job["adaptive_model"],
        "latency_ms": job["adaptive_latency_ms"],
        "tokens_in": job["adaptive_tokens_in"],
        "tokens_out": job["adaptive_tokens_out"],
        "cost_usd_eq": job["adaptive_cost_usd_eq"],
        "quality": None,
    }
    if include_answers:
        adaptive_record["answer"] = job["adaptive_answer"]
    request = GenRequest(
        model_id=model_id,
        messages=[{"role": "user", "content": job["text"]}],
        max_tokens=job["max_tokens"],
        temperature=job["temperature"],
    )
    async with asyncio.timeout(settings.shadow_timeout_seconds):
        result = await services.registry.generate(provider, request)
        cost = reference_cost(baseline_info, result.tokens_in, result.tokens_out)
        baseline_record = {
            "provider": provider,
            "model_id": model_id,
            "family": model_family(baseline_info),
            "latency_ms": result.latency_ms,
            "tokens_in": result.tokens_in,
            "tokens_out": result.tokens_out,
            "cost_usd_eq": cost["cost_usd_eq"],
            "cost_reason": cost["cost_reason"],
            "quality": None,
        }
        if include_answers:
            baseline_record["answer"] = result.text
        if not result.text.strip() or result.finish_reason in {"length", "MAX_TOKENS"}:
            return {"status": "unjudged", "reason": "baseline_incomplete", "adaptive": adaptive_record, "baseline": baseline_record}
        if judge is None:
            return {"status": "unjudged", "reason": "independent_judge_or_quota_unavailable", "adaptive": adaptive_record, "baseline": baseline_record}
        if not quota_safe(services, judge[0], judge[1], settings.shadow_quota_min_fraction):
            return {"status": "unjudged", "reason": "judge_quota_reserved_for_live_traffic", "adaptive": adaptive_record, "baseline": baseline_record}
        flip = bool(secrets.randbelow(2))
        answers = (
            [result.text, job["adaptive_answer"]] if flip else [job["adaptive_answer"], result.text]
        )
        judge_info = services.registry.models[judge]
        estimated_judge_tokens = settings.shadow_judge_max_tokens + math.ceil(
            (len(job["text"]) + sum(len(answer) for answer in answers))
            / services.registry.policy.input_characters_per_token
        )
        if (
            judge_info.get("context_window")
            and estimated_judge_tokens > judge_info["context_window"]
        ):
            return {"status": "unjudged", "reason": "judge_context_window_exceeded", "adaptive": adaptive_record, "baseline": baseline_record}
        judge_request = GenRequest(
            model_id=judge[1],
            messages=[
                {"role": "system", "content": settings.shadow_judge_rubric},
                {
                    "role": "user",
                    "content": json.dumps(
                        {"question": job["text"], "answer_a": answers[0], "answer_b": answers[1]}
                    ),
                },
            ],
            max_tokens=settings.shadow_judge_max_tokens,
            json_mode=Capability.JSON_MODE.value in judge_info.get("capabilities", []),
        )
        try:
            judged = await services.registry.generate(judge[0], judge_request)
        except (ProviderError, TimeoutError):
            if not allow_unjudged_pair:
                raise
            return {"status": "unjudged", "reason": "independent_judge_unavailable", "adaptive": adaptive_record, "baseline": baseline_record}
        try:
            verdict = PairVerdict.model_validate_json(judged.text)
        except ValidationError:
            return {"status": "unjudged", "reason": "invalid_or_inconsistent_judge_verdict", "adaptive": adaptive_record, "baseline": baseline_record}
    judge_cost = reference_cost(judge_info, judged.tokens_in, judged.tokens_out)
    baseline_quality = verdict.score_a if flip else verdict.score_b
    adaptive_quality = verdict.score_b if flip else verdict.score_a
    outcome: dict[str, Any] = {
        "status": "judged",
        "judge": {
            "provider": judge[0],
            "model_id": judge[1],
            "family": model_family(judge_info),
            "cost_usd_eq": judge_cost["cost_usd_eq"],
        },
        "baseline": {
            "provider": provider,
            "model_id": model_id,
            "family": model_family(baseline_info),
            "latency_ms": result.latency_ms,
            "tokens_in": result.tokens_in,
            "tokens_out": result.tokens_out,
            "cost_usd_eq": cost["cost_usd_eq"],
            "cost_reason": cost["cost_reason"],
            "quality": baseline_quality,
        },
        "adaptive": {
            "provider": job["adaptive_provider"],
            "model_id": job["adaptive_model"],
            "latency_ms": job["adaptive_latency_ms"],
            "tokens_in": job["adaptive_tokens_in"],
            "tokens_out": job["adaptive_tokens_out"],
            "cost_usd_eq": job["adaptive_cost_usd_eq"],
            "quality": adaptive_quality,
        },
        "verdict": {
            "winner": "baseline"
            if verdict.winner == ("a" if flip else "b")
            else "adaptive"
            if verdict.winner != "tie"
            else "tie",
            "rationale": verdict.rationale,
            "order_randomized": True,
        },
        "quality_delta": adaptive_quality - baseline_quality,
    }
    if include_answers:
        outcome["baseline"]["answer"] = result.text
        outcome["adaptive"]["answer"] = job["adaptive_answer"]
    return outcome


async def run(services: Services) -> None:
    while True:
        settings = services.orchestration
        if (
            services.database_ready
            and services.runtime.jobs_allowed.is_set()
            and services.runtime.inflight == 0
        ):
            try:
                row = await services.shadow_jobs.lease(
                    settings.shadow_lease_seconds, settings.shadow_max_attempts
                )
                if row is not None:
                    async with services.runtime.job_slot():
                        started = time.perf_counter()
                        try:
                            outcome = row.get("outcome") or await evaluate(services, row)
                        except asyncio.CancelledError:
                            raise
                        except ProviderError as exc:
                            outcome = {"status": "failed", "reason": exc.provider + ":" + exc.code}
                        except Exception as exc:
                            outcome = {"status": "failed", "reason": type(exc).__name__}
                        outcome["shadow_elapsed_ms"] = (time.perf_counter() - started) * 1000
                        await services.shadow_jobs.finish(row, outcome)
                    continue
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("shadow_worker_error", error_type=type(exc).__name__)
        await asyncio.sleep(settings.shadow_poll_seconds)
