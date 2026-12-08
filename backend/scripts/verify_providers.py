"""Live discovery and optional tiny primary-provider calls; never print keys or answers."""

import argparse
import asyncio
import json
from typing import Any

from app.config import Settings
from app.providers.base import Capability, GenRequest, ProviderError
from app.services import Services
from app.utils.logging import configure_logging


async def verify(
    generate: bool, only_provider: str | None = None, model_id: str | None = None
) -> dict[str, Any]:
    settings = Settings()
    configure_logging(settings.log_level)
    services = Services(settings)
    try:
        await services.initialize_database()
        await services.registry.refresh()
        registry = services.registry
        probes: list[dict[str, Any]] = []
        if generate:
            for name in registry.providers:
                if only_provider and name != only_provider:
                    continue
                if name == "openrouter":
                    continue  # Never use the fallback provider as a primary smoke test.
                candidates = [
                    row
                    for (provider, model), row in registry.models.items()
                    if provider == name
                    and (model_id is None or model == model_id)
                    and registry.eligible(provider, model, Capability.TEXT)
                ]
                candidates.sort(
                    key=lambda row: (row.get("context_window") or float("inf"), row["model_id"])
                )
                if not candidates:
                    probes.append({"provider": name, "status": "no_eligible_text_model"})
                    continue
                model = candidates[0]["model_id"]
                request = GenRequest(
                    model_id=model,
                    messages=[{"role": "user", "content": "Reply with a short greeting."}],
                    max_tokens=32,
                )
                try:
                    result = await registry.generate(name, request)
                    probes.append(
                        {
                            "provider": name,
                            "model_id": model,
                            "status": "ok",
                            "tokens_in": result.tokens_in,
                            "tokens_out": result.tokens_out,
                            "latency_ms": result.latency_ms,
                        }
                    )
                except ProviderError as exc:
                    probes.append(
                        {
                            "provider": name,
                            "model_id": model,
                            "status": exc.status,
                            "code": exc.code,
                        }
                    )
        return {
            "providers": [
                {
                    "provider": item["provider"],
                    "status": item["status"],
                    "reason": item["reason"],
                    "model_count": item.get("model_count"),
                    "http_status": item.get("http_status"),
                }
                for item in registry.health()
            ],
            "registered_models": len(registry.models),
            "live_providers": sorted(registry.live()),
            "probes": probes,
            "rss_bytes": services.runtime.snapshot()["rss_bytes"],
        }
    finally:
        await services.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--generate",
        action="store_true",
        help="Consume a small primary-provider quota for live validation",
    )
    parser.add_argument(
        "--provider",
        choices=["groq", "gemini", "mistral"],
        help="Limit generation probes to one primary provider",
    )
    parser.add_argument("--model", help="Explicit catalog model ID to probe")
    args = parser.parse_args()
    if args.generate and not (args.provider and args.model):
        parser.error(
            "--generate requires --provider and --model; catalog order is not access proof"
        )
    if args.model and not args.generate:
        parser.error("--model requires --generate")
    try:
        result = asyncio.run(verify(args.generate, args.provider, args.model))
    except Exception as exc:
        print(json.dumps({"verification": "failed", "error_type": type(exc).__name__}))
        return 1
    print(json.dumps(result))
    if args.generate:
        return 0 if result["probes"] and all(p["status"] == "ok" for p in result["probes"]) else 1
    return 0 if result["live_providers"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
