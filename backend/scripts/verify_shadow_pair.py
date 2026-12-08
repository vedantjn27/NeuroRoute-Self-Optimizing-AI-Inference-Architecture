"""Run one real sampled pair and report metadata only; consumes provider quota."""

import argparse
import asyncio
import json
from typing import Any

from app.config import Settings
from app.core.inference import InferenceRequest
from app.core.orchestration import run
from app.core.policy import RequestPolicy
from app.core.shadow import evaluate
from app.providers.base import ProviderError
from app.services import Services
from app.utils.ids import new_id


async def verify(question: str) -> dict[str, Any]:
    configuration = Settings()
    services = Services(configuration)
    try:
        await services.initialize_database()
        await services.registry.refresh()
        identity = await services.keys.authenticate(configuration.admin_api_key.get_secret_value())
        if identity is None or identity.role != "admin":
            raise RuntimeError("administrator_identity_unavailable")
        services.orchestration = services.orchestration.model_copy(
            update={"shadow_sample_rate": 1.0}
        )
        settings = services.orchestration
        result = await run(
            services,
            identity,
            new_id(),
            InferenceRequest(
                text=question,
                policy=RequestPolicy(
                    max_tokens=min(256, settings.default_max_tokens),
                    max_total_tokens=min(2048, settings.default_max_total_tokens),
                    max_latency_ms=min(30000, settings.default_max_latency_ms),
                ),
            ),
        )
        row = await services.shadow_jobs.lease_trace(
            identity.tenant_id, result["trace_id"], settings.shadow_lease_seconds
        )
        if row is None:
            return {
                "trace_id": result["trace_id"],
                "inference_status": result["status"],
                "shadow_status": "not_queued",
                "answer_provider": result["provider"],
                "stop_reason": result["stop_reason"],
            }
        try:
            outcome = await evaluate(services, row)
        except ProviderError as exc:
            outcome = {
                "status": "failed",
                "reason": exc.provider + ":" + exc.code,
                "provider_status": exc.status,
            }
        except Exception as exc:
            outcome = {"status": "failed", "reason": type(exc).__name__}
        await services.shadow_jobs.finish(row, outcome)
        return {
            "trace_id": result["trace_id"],
            "inference_status": result["status"],
            "shadow_status": outcome["status"],
            "reason": outcome.get("reason"),
            "adaptive_model": (outcome.get("adaptive") or {}).get("model_id"),
            "baseline_model": (outcome.get("baseline") or {}).get("model_id"),
            "judge_model": (outcome.get("judge") or {}).get("model_id"),
            "quality_delta": outcome.get("quality_delta"),
            "provider_status": outcome.get("provider_status"),
        }
    finally:
        await services.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", help="A real text question for a bounded live check")
    args = parser.parse_args()
    print(json.dumps(asyncio.run(verify(args.question)), indent=2))


if __name__ == "__main__":
    main()
