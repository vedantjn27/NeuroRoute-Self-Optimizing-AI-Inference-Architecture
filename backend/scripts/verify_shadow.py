"""Read-only live shadow readiness inspection without exposing keys or prompts."""

import argparse
import asyncio
import json
from datetime import timedelta
from typing import Any

from app.config import Settings
from app.core import analytics
from app.core.confidence import model_family
from app.core.shadow import select_judge, selected_baseline
from app.providers.base import Capability
from app.services import Services
from app.utils.time import utcnow


async def inspect(trace_id: str | None = None, summary: bool = False) -> dict[str, Any]:
    services = Services(Settings())
    try:
        await services.initialize_database()
        await services.registry.refresh()
        eligible = [
            {
                "provider": provider,
                "model_id": model_id,
                "tier": info.get("tier"),
                "family": model_family(info),
            }
            for (provider, model_id), info in services.registry.models.items()
            if provider != "openrouter"
            and services.registry.eligible(provider, model_id, Capability.TEXT)
        ]
        large = [row for row in eligible if row["tier"] == "large"]
        baseline = selected_baseline(services, "", services.orchestration.shadow_max_tokens)
        judge = (
            select_judge(
                services,
                {model_family(services.registry.models[baseline]) or ""},
                services.orchestration.shadow_quota_min_fraction,
            )
            if baseline
            else None
        )
        indexes = await services.db["shadow_jobs"].index_information()
        identity = await services.keys.authenticate(
            services.settings.admin_api_key.get_secret_value()
        )
        stored = (
            await services.traces.find_owned(trace_id, identity.tenant_id)
            if trace_id and identity is not None
            else None
        )
        recent, truncated = (
            await services.analytics.traces_since(
                identity.tenant_id,
                utcnow() - timedelta(days=30),
                services.orchestration.analytics_sample_cap,
            )
            if identity
            else ([], False)
        )
        savings = analytics.savings(recent, services.orchestration.shadow_min_pairs, truncated)
        return {
            "eligible_models": sorted(eligible, key=lambda row: (row["provider"], row["model_id"]))
            if not summary
            else None,
            "large_models": large,
            "selected_baseline": baseline,
            "cross_family_judge_available": judge is not None,
            "selected_judge": judge,
            "selected_judge_stats": {
                key: services.registry.stats.get(services.registry.state_key(*judge), {}).get(key)
                for key in ("ok", "errors", "last_error", "latency_ewma_ms")
            }
            if judge
            else None,
            "shadow_job_indexes": sorted(indexes),
            "sample_rate": services.orchestration.shadow_sample_rate,
            "enabled": services.orchestration.shadow_enabled,
            "trace_shadow_status": (stored or {}).get("shadow", {}).get("status")
            if trace_id
            else None,
            "analytics_paired_samples": savings["paired_samples"],
            "analytics_quality_reason": savings["metrics"]["quality_delta"]["reason"],
            "analytics_cost_samples": savings["metrics"]["cost_saved_usd_eq"]["samples"],
            "trace_cost_reasons": [
                {
                    "type": node.get("type"),
                    "model_id": node.get("model_id"),
                    "reason": node.get("cost_reason"),
                }
                for node in (stored or {}).get("nodes", [])
                if node.get("cost_usd_eq") is None
            ]
            if trace_id
            else None,
            "shadow_cost_reasons": {
                "baseline": ((stored or {}).get("shadow") or {})
                .get("baseline", {})
                .get("cost_reason"),
                "adaptive_cost_missing": ((stored or {}).get("shadow") or {})
                .get("adaptive", {})
                .get("cost_usd_eq")
                is None,
            }
            if trace_id
            else None,
        }
    finally:
        await services.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace-id")
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    print(json.dumps(asyncio.run(inspect(args.trace_id, args.summary)), default=str, indent=2))


if __name__ == "__main__":
    main()
