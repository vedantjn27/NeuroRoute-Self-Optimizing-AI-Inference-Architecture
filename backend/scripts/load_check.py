"""Bounded live core load check; consumes provider quota and prints no answer text."""

import argparse
import asyncio
import json
from collections import Counter
from typing import Any

from app.api.errors import ApiError
from app.config import Settings
from app.core.inference import InferenceRequest
from app.core.orchestration import run
from app.core.policy import RequestPolicy
from app.core.runtime import read_rss_bytes
from app.services import Services
from app.utils.ids import new_id


async def check(prompt: str, requests: int) -> dict[str, Any]:
    configuration = Settings()
    services = Services(configuration)
    try:
        await services.initialize_database()
        await services.registry.refresh()
        await services.registry.reload_chaos()
        if services.registry.chaos_active():
            raise RuntimeError("chaos_simulation_active")
        identity = await services.keys.authenticate(configuration.admin_api_key.get_secret_value())
        if identity is None:
            raise RuntimeError("administrator_identity_unavailable")
        idle = read_rss_bytes()
        peak = idle or 0
        done = asyncio.Event()

        async def sample() -> None:
            nonlocal peak
            while not done.is_set():
                peak = max(peak, read_rss_bytes() or 0)
                await asyncio.sleep(0.05)

        sampler = asyncio.create_task(sample())
        try:
            policy = RequestPolicy(
                max_tokens=128,
                max_total_tokens=min(8192, services.orchestration.default_max_total_tokens),
                max_latency_ms=min(30000, services.orchestration.default_max_latency_ms),
            )
            results = await asyncio.gather(
                *(
                    run(
                        services,
                        identity,
                        new_id(),
                        InferenceRequest(
                            text="Request ID: " + new_id() + "\n" + prompt, policy=policy
                        ),
                        request_origin={"type": "load_check"},
                    )
                    for _ in range(requests)
                ),
                return_exceptions=True,
            )
        finally:
            done.set()
            await sampler
        peak = max(peak, read_rss_bytes() or 0)
        statuses = Counter(
            "error:" + (result.code if isinstance(result, ApiError) else type(result).__name__)
            if isinstance(result, BaseException)
            else result["status"]
            for result in results
        )
        return {
            "requests": requests,
            "statuses": dict(statuses),
            "idle_rss_mib": round(idle / 1024**2, 2) if idle is not None else None,
            "peak_rss_mib": round(peak / 1024**2, 2) if peak else None,
            "idle_target_met": idle is not None and idle < 250 * 1024**2,
            "peak_target_met": peak < 400 * 1024**2,
            "platform": "local_process",
        }
    finally:
        await services.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", help="A real text request for each concurrent call")
    parser.add_argument("--requests", type=int, choices=(2, 3, 4), default=3)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(check(args.prompt, args.requests)), indent=2))


if __name__ == "__main__":
    main()
