"""Inspect persisted model tiers, media settings, and hybrid index without secrets."""

import argparse
import asyncio
import json
from typing import Any

from app.config import Settings
from app.providers.base import Capability
from app.rag.retriever import search
from app.services import Services


async def inspect(query: str | None) -> dict[str, Any]:
    services = Services(Settings())
    try:
        await services.initialize_database()
        await services.registry.refresh()
        tiers: dict[str, list[dict[str, str]]] = {"small": [], "medium": [], "large": []}
        unclassified: list[dict[str, str]] = []
        for (provider, model_id), model in services.registry.models.items():
            tier = model.get("tier")
            if provider == "openrouter" or not services.registry.eligible(
                provider, model_id, Capability.TEXT
            ):
                continue
            item = {"provider": provider, "model_id": model_id}
            if tier in tiers:
                tiers[tier].append(item)
            else:
                unclassified.append(item)
        for rows in tiers.values():
            rows.sort(key=lambda row: (row["provider"], row["model_id"]))
        unclassified.sort(key=lambda row: (row["provider"], row["model_id"]))
        indexes = await services.db.kb_chunks.index_information()
        result: dict[str, Any] = {
            "text_tiers": tiers,
            "eligible_text_without_tier": unclassified,
            "vision": {
                "provider": services.tools.vision_provider,
                "model_id": services.tools.vision_model,
            },
            "audio_stt": {
                "provider": services.tools.stt_provider,
                "model_id": services.tools.stt_model,
            },
            "embedding": {
                "provider": services.rag.embedding_provider,
                "model_id": services.rag.embedding_model,
            },
            "request_estimator": {
                "enabled": services.orchestration.estimator_enabled,
                "provider": services.orchestration.estimator_provider,
                "model_id": services.orchestration.estimator_model,
            },
            "keyword_index_present": "kb_keyword" in indexes,
            "ready_knowledge_documents": await services.db.kb_documents.count_documents(
                {"status": "ready"}
            ),
        }
        if query:
            identity = await services.keys.authenticate(
                services.settings.admin_api_key.get_secret_value()
            )
            if identity is None:
                result["hybrid_check"] = "admin_identity_unavailable"
            else:
                rows = await search(services, identity.tenant_id, query, services.rag)
                result["hybrid_check"] = {
                    "result_count": len(rows),
                    "sources": {
                        source: sum(source in row["retrieval_sources"] for row in rows)
                        for source in ("keyword", "vector")
                    },
                }
        return result
    finally:
        await services.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", help="Optional live retrieval query; never printed")
    args = parser.parse_args()
    try:
        print(json.dumps(asyncio.run(inspect(args.query)), indent=2))
    except Exception as exc:
        print(json.dumps({"inspection": "failed", "error_type": type(exc).__name__}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
