"""Bounded compatibility and side-by-side evaluation endpoints."""

from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.deps import ServicesDep, UserDep
from app.api.errors import ApiError
from app.core.inference import InferenceRequest
from app.core.orchestration import run
from app.core.policy import RequestPolicy
from app.core.shadow import evaluate, quota_safe, selected_baseline
from app.providers.base import ProviderError

router = APIRouter(prefix="/v1", tags=["compatibility"])


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["system", "developer", "user", "assistant"]
    content: str = Field(min_length=1)


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Literal["neuroroute-auto"]
    messages: list[ChatMessage] = Field(min_length=1, max_length=100)
    max_tokens: int | None = Field(default=None, gt=0)
    temperature: float | None = Field(default=None, ge=0, le=2)
    stream: bool = False
    neuroroute_policy: RequestPolicy = Field(default_factory=RequestPolicy)

    @model_validator(mode="after")
    def supported(self) -> "ChatCompletionRequest":
        if not any(message.role == "user" for message in self.messages):
            raise ValueError("At least one user message is required")
        if self.stream:
            raise ValueError("Streaming is not supported by this compatibility endpoint")
        return self


@router.post("/chat/completions")
async def chat_completions(
    body: ChatCompletionRequest,
    request: Request,
    services: ServicesDep,
    identity: UserDep,
) -> dict[str, Any]:
    policy = body.neuroroute_policy.model_copy(deep=True)
    if body.max_tokens is not None:
        policy.max_tokens = body.max_tokens
    prompt = "\n\n".join(f"{message.role}: {message.content}" for message in body.messages)
    result = await run(
        services,
        identity,
        request.state.trace_id,
        InferenceRequest(text=prompt, policy=policy, temperature=body.temperature),
    )
    totals = result["totals"]
    trace = await services.traces.find_owned(result["trace_id"], identity.tenant_id)
    if trace is None:
        raise ApiError(503, "trace_unavailable", "Inference trace could not be read.")
    return {
        "id": "chatcmpl-" + result["trace_id"],
        "object": "chat.completion",
        "created": int(trace["created_at"].timestamp()),
        "model": body.model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": result["answer"] or ""},
                "finish_reason": "stop" if result["status"] == "ok" else result["stop_reason"],
            }
        ],
        "usage": {
            "prompt_tokens": totals["tokens_in"],
            "completion_tokens": totals["tokens_out"],
            "total_tokens": (
                totals["tokens_in"] + totals["tokens_out"]
                if totals["tokens_in"] is not None and totals["tokens_out"] is not None
                else None
            ),
        },
        "neuroroute": {"trace_id": result["trace_id"], "cost_usd_eq": totals["cost_usd_eq"]},
    }


class CompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1)
    policy: RequestPolicy = Field(default_factory=RequestPolicy)
    temperature: float | None = Field(default=None, ge=0, le=2)


@router.post("/compare")
async def compare(
    body: CompareRequest,
    request: Request,
    services: ServicesDep,
    identity: UserDep,
) -> dict[str, Any]:
    if (
        body.policy.allow_providers is not None
        or body.policy.deny_providers
        or body.policy.max_cost_usd_eq is not None
        or body.policy.device_profile.network == "offline"
    ):
        raise ApiError(
            422,
            "compare_policy_unsupported",
            "Comparison requires unrestricted online provider access and no cost cap.",
        )
    mode = body.policy.mode or services.orchestration.default_mode
    if services.runtime.memory_pressure:
        raise ApiError(
            503,
            "memory_pressure",
            "Comparison is paused under memory pressure.",
            {"Retry-After": str(services.runtime.settings.retry_after_seconds)},
        )
    max_tokens = body.policy.max_tokens or services.orchestration.compare_max_tokens
    baseline = selected_baseline(services, body.text, max_tokens)
    if baseline is None:
        raise ApiError(503, "baseline_unavailable", "Fixed Pipeline is unavailable.")
    if not quota_safe(services, *baseline, services.orchestration.shadow_quota_min_fraction):
        raise ApiError(
            503, "baseline_quota_reserved", "Fixed Pipeline capacity is reserved for live traffic."
        )
    adaptive = await run(
        services,
        identity,
        request.state.trace_id,
        InferenceRequest(
            text=body.text,
            policy=body.policy.model_copy(update={"max_tokens": max_tokens}),
            temperature=body.temperature,
        ),
        request_origin={"type": "compare"},
    )
    if adaptive["status"] != "ok" or not adaptive["answer"] or not adaptive["provider"]:
        outcome = {
            "mode": mode,
            "status": "unjudged",
            "reason": "adaptive_incomplete",
            "adaptive": adaptive,
            "baseline": {"provider": baseline[0], "model_id": baseline[1]},
        }
        await services.shadow_jobs.record_interactive(
            identity.tenant_id, adaptive["trace_id"], outcome
        )
        return {"trace_id": adaptive["trace_id"], **outcome}
    adaptive_summary = {
        "provider": adaptive["provider"],
        "model_id": adaptive["model_id"],
        "answer": adaptive["answer"],
        "latency_ms": adaptive["totals"]["latency_ms"],
        "tokens_in": adaptive["totals"]["tokens_in"],
        "tokens_out": adaptive["totals"]["tokens_out"],
        "cost_usd_eq": adaptive["totals"]["cost_usd_eq"],
    }
    try:
        outcome = await evaluate(
            services,
            {
                "text": body.text,
                "max_tokens": max_tokens,
                "temperature": body.temperature,
                "adaptive_answer": adaptive["answer"],
                "adaptive_provider": adaptive["provider"],
                "adaptive_model": adaptive["model_id"],
                "adaptive_latency_ms": adaptive["totals"]["latency_ms"],
                "adaptive_tokens_in": adaptive["totals"]["tokens_in"],
                "adaptive_tokens_out": adaptive["totals"]["tokens_out"],
                "adaptive_cost_usd_eq": adaptive["totals"]["cost_usd_eq"],
            },
            include_answers=True,
            allow_unjudged_pair=True,
        )
    except ProviderError as exc:
        outcome = {
            "status": "unjudged",
            "reason": "large_model_rate_limited"
            if exc.status == 429
            else "large_model_provider_error",
            "adaptive": adaptive_summary,
        }
    except TimeoutError:
        outcome = {
            "status": "unjudged",
            "reason": "large_model_timed_out",
            "adaptive": adaptive_summary,
        }
    outcome.setdefault("adaptive", adaptive_summary)
    outcome.setdefault("baseline", {"provider": baseline[0], "model_id": baseline[1]})
    outcome["mode"] = mode
    await services.shadow_jobs.record_interactive(identity.tenant_id, adaptive["trace_id"], outcome)
    return {"trace_id": adaptive["trace_id"], **outcome}
