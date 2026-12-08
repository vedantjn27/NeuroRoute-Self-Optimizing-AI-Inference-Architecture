"""Budgeted query embeddings and conservative tenant-scoped answer reuse."""

import asyncio
import hashlib
import json
import math
import re
import time
import unicodedata
from typing import Any

from app.core.budget import Budget
from app.core.events import EventSink
from app.core.inference import InferenceRequest
from app.core.policy import OrchestrationSettings, ResolvedPolicy
from app.providers.base import Capability, ProviderError
from app.services import Services
from app.utils.time import utcnow


def query_hash(text: str) -> str:
    normalized = " ".join(unicodedata.normalize("NFKC", text).casefold().split())
    return hashlib.sha256(normalized.encode()).hexdigest()


def numeric_tokens(text: str) -> list[str]:
    return sorted(re.findall(r"(?<!\w)-?\d+(?:\.\d+)?", text))


def policy_hash(policy: ResolvedPolicy, version: int, temperature: float | None) -> str:
    payload = {
        "policy": policy.model_dump(mode="json"),
        "orchestration_version": version,
        "temperature": temperature,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def eligible(
    body: InferenceRequest,
    policy: ResolvedPolicy,
    features: dict[str, Any],
    has_media: bool,
    settings: OrchestrationSettings,
) -> bool:
    return bool(
        (settings.cache_enabled or settings.query_memory_enabled)
        and not has_media
        and body.tool is None
        and not body.doc_ids
        and not features.get("retrieval_requested")
        and body.provider is None
        and not policy.require_citations
        and policy.min_confidence is None
        and policy.abstain_below is None
        and policy.device_profile.network != "offline"
        and not features["risk_domains"]
        and not features["time_sensitive"]
        and not features["needs_retrieval"]
        and len(body.text) <= settings.cache_max_query_characters
    )


def acceptable(
    row: dict[str, Any],
    query: str,
    settings: OrchestrationSettings,
    *,
    semantic: bool,
) -> bool:
    confidence = row.get("confidence") or {}
    raw = confidence.get("raw_signals") or {}
    if (
        not isinstance(row.get("answer"), str)
        or not row["answer"].strip()
        or len(row["answer"]) > settings.max_output_characters
        or raw.get("verifier_agreement") != 1
        or confidence.get("score") is None
        or confidence["score"] < settings.cache_confidence_min
    ):
        return False
    if semantic:
        if row.get("score", 0) < settings.cache_similarity_min:
            return False
        if settings.cache_semantic_requires_calibration and not confidence.get("calibrated"):
            return False
        if row.get("numeric_tokens") != numeric_tokens(query):
            return False
    else:
        if row.get("query_hash") != query_hash(query):
            return False
    return True


async def lookup_exact(
    services: Services,
    tenant_id: str,
    policy_key: str,
    query: str,
    model_id: str,
    settings: OrchestrationSettings,
) -> dict[str, Any] | None:
    row = await services.cache.exact(tenant_id, policy_key, query_hash(query), model_id)
    if row and acceptable(row, query, settings, semantic=False):
        await services.cache.hit(tenant_id, row["_id"])
        return {
            "answer": row["answer"],
            "confidence": row["confidence"],
            "source_trace_id": row["source_trace_id"],
            "match_type": "exact",
            "similarity": None,
        }
    return None


async def lookup_semantic(
    services: Services,
    tenant_id: str,
    policy_key: str,
    query: str,
    model_id: str,
    vector: list[float],
    settings: OrchestrationSettings,
) -> dict[str, Any] | None:
    rows = await services.cache.semantic(
        tenant_id,
        policy_key,
        model_id,
        vector,
        settings.cache_vector_index,
        settings.cache_vector_candidates,
    )
    for row in rows:
        if row.get("expires_at") is None or row["expires_at"] <= utcnow():
            continue
        if acceptable(row, query, settings, semantic=True):
            await services.cache.hit(tenant_id, row["_id"])
            return {
                "answer": row["answer"],
                "confidence": row["confidence"],
                "source_trace_id": row["source_trace_id"],
                "match_type": "semantic",
                "similarity": row["score"],
            }
    return None


async def embed_query(
    services: Services,
    query: str,
    budget: Budget,
    events: EventSink,
    records: list[dict[str, Any]],
    settings: OrchestrationSettings,
) -> list[float]:
    provider, model_id = services.rag.embedding_provider, services.rag.embedding_model
    if (
        not provider
        or not model_id
        or services.rag.vector_dimensions is None
        or not services.registry.eligible(provider, model_id, Capability.EMBED)
    ):
        raise ProviderError("registry", "query_embedding_unavailable")
    model = services.registry.models[(provider, model_id)]
    estimated_tokens = math.ceil(len(json.dumps(query)) / settings.cold_input_characters_per_token)
    price = model.get("price_in_per_mtok") if model.get("price_source") else None
    estimated_cost = estimated_tokens * price / 1_000_000 if price is not None else None
    stats = services.registry.stats.get(services.registry.state_key(provider, model_id), {})
    latency_prior = stats.get("latency_ewma_ms") or settings.cold_latency_ms
    await budget.reserve(estimated_tokens, estimated_cost, latency_prior)
    record: dict[str, Any] = {
        "node_id": "query_embedding",
        "type": "embed_query",
        "provider": provider,
        "model_id": model_id,
        "status": "running",
        "tokens_in": None,
        "tokens_out": 0,
        "cost_usd_eq": None,
        "actual_billed_usd": None,
        "estimate": {
            "tokens": estimated_tokens,
            "cost_usd_eq": estimated_cost,
            "latency_ms": latency_prior,
            "source": "character_prior",
        },
    }
    records.append(record)
    await events.emit(
        "node_started",
        {
            "node_id": "query_embedding",
            "type": "embed_query",
            "provider": provider,
            "model_id": model_id,
        },
    )
    started = time.perf_counter()
    try:
        async with asyncio.timeout(min(settings.node_timeout_ms, budget.remaining_ms()) / 1000):
            result = await services.registry.embed(provider, model_id, [query])
        vector = result.vectors[0]
        if len(vector) != services.rag.vector_dimensions:
            raise ProviderError(provider, "embedding_dimension_changed")
        record["status"] = "ok"
        record["tokens_in"] = result.tokens_in
        record["usage_source"] = result.usage_source
        record["cost_reason"] = (
            "usage_unreported"
            if result.tokens_in is None
            else "reference_price_unknown"
            if price is None
            else None
        )
        if price is not None and result.tokens_in is not None:
            record["cost_usd_eq"] = result.tokens_in * price / 1_000_000
        return vector
    except Exception as exc:
        record["status"] = "failed"
        record["error"] = {
            "code": exc.code if isinstance(exc, ProviderError) else "query_embedding_failed"
        }
        raise
    finally:
        record["latency_ms"] = (time.perf_counter() - started) * 1000
        await budget.settle(
            estimated_tokens, estimated_cost, record["tokens_in"], record["cost_usd_eq"]
        )
        await events.emit(
            "node_finished", {"node_id": "query_embedding", "status": record["status"]}
        )
