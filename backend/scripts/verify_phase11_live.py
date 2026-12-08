"""Exercise one real ground-truth benchmark item and replay; consumes provider quota."""

import argparse
import asyncio
import json
from typing import Any

from app.config import Settings
from app.core.inference import InferenceRequest
from app.core.orchestration import run
from app.core.policy import RequestPolicy
from app.eval.benchmark import evaluate_item
from app.services import Services
from app.utils.ids import new_id


async def verify(question: str, expected: str) -> dict[str, Any]:
    configuration = Settings()
    services = Services(configuration)
    try:
        await services.initialize_database()
        await services.registry.refresh()
        await services.registry.reload_chaos()
        identity = await services.keys.authenticate(configuration.admin_api_key.get_secret_value())
        if identity is None or identity.role != "admin":
            raise RuntimeError("administrator_identity_unavailable")
        if services.registry.chaos_active():
            raise RuntimeError("chaos_simulation_active")
        item = {
            "item_id": new_id(),
            "mode": "balanced",
            "text": question,
            "expected": expected,
            "judge_strategy": "ground_truth",
        }
        result = await evaluate_item(
            services,
            {
                "run_id": new_id(),
                "tenant_id": identity.tenant_id,
                "api_key_id": identity.key_id,
            },
            item,
        )
        replay_status = "not_available"
        source = result.get("adaptive_trace_id")
        if source:
            saved = await services.traces.replay_input(source, identity.tenant_id)
            if saved:
                body = InferenceRequest.model_validate(saved)
                body.policy = RequestPolicy(mode="eco", max_tokens=128)
                body.stream = False
                replay = await run(
                    services,
                    identity,
                    new_id(),
                    body,
                    request_origin={"type": "replay", "source_trace_id": source},
                )
                replay_status = replay["status"]
        return {
            "benchmark_status": result["status"],
            "scoring": result.get("scoring"),
            "reason": result.get("reason"),
            "adaptive_provider": (result.get("adaptive") or {}).get("provider"),
            "baseline_provider": (result.get("baseline") or {}).get("provider"),
            "replay_status": replay_status,
        }
    finally:
        await services.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", help="Real text question with a short exact answer")
    parser.add_argument("expected", help="Expected exact or numeric answer")
    args = parser.parse_args()
    print(json.dumps(asyncio.run(verify(args.question, args.expected)), indent=2))


if __name__ == "__main__":
    main()
