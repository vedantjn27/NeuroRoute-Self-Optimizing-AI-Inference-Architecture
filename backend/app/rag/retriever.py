"""Tenant-prefiltered hybrid retrieval with bounded reciprocal-rank fusion."""

from typing import Any

import structlog
from pymongo.errors import PyMongoError

from app.api.errors import ApiError
from app.providers.base import Capability, ProviderError
from app.rag.settings import RagSettings
from app.services import Services

log = structlog.get_logger()


def fuse_ranked(
    vector_rows: list[dict[str, Any]],
    keyword_rows: list[dict[str, Any]],
    limit: int,
    rank_constant: int,
    vector_weight: float,
    keyword_weight: float,
) -> list[dict[str, Any]]:
    """Fuse ranks, not incomparable vector and text relevance scores."""
    combined: dict[str, dict[str, Any]] = {}
    weights = {
        "vector": vector_weight if vector_rows else 0.0,
        "keyword": keyword_weight if keyword_rows else 0.0,
    }
    weight_total = sum(weights.values())
    for source, rows in (("vector", vector_rows), ("keyword", keyword_rows)):
        for rank, row in enumerate(rows, start=1):
            identifier = row.get("chunk_id")
            if not isinstance(identifier, str) or not identifier:
                continue
            if identifier not in combined:
                combined[identifier] = {
                    **{key: value for key, value in row.items() if key != "score"},
                    "score": 0.0,
                    "score_type": "reciprocal_rank_fusion",
                    "retrieval_sources": [],
                }
            if source not in combined[identifier]["retrieval_sources"]:
                combined[identifier]["score"] += (
                    weights[source] / weight_total / (rank_constant + rank)
                )
                combined[identifier]["retrieval_sources"].append(source)
    return sorted(combined.values(), key=lambda item: (-item["score"], item["chunk_id"]))[:limit]


async def search(
    services: Services,
    owner: str,
    query: str,
    settings: RagSettings,
    doc_ids: list[str] | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    provider, model = settings.embedding_provider, settings.embedding_model
    if not provider or not model or settings.vector_dimensions is None:
        raise ApiError(503, "retrieval_unconfigured", "Knowledge-base search is not configured.")
    if not query.strip():
        raise ApiError(422, "invalid_query", "Search query cannot be blank.")
    size = limit or settings.search_limit
    if size < 1 or size > settings.search_limit:
        raise ApiError(422, "invalid_search_limit", "Search limit is out of range.")
    candidate_limit = max(size, settings.keyword_candidates)
    filters: dict[str, Any] = {"owner": owner, "ready": True, "embedding_model": model}
    if doc_ids:
        filters["doc_id"] = {"$in": doc_ids}

    keyword_pipeline: list[dict[str, Any]] = [
        {"$match": {**filters, "$text": {"$search": query[: settings.keyword_query_characters]}}},
        {"$sort": {"score": {"$meta": "textScore"}}},
        {"$limit": candidate_limit},
        {"$project": {"_id": 0, "vector": 0, "owner": 0, "score": {"$meta": "textScore"}}},
    ]
    keyword_rows: list[dict[str, Any]] = []
    keyword_available = False
    try:
        cursor = await services.db.kb_chunks.aggregate(keyword_pipeline)
        keyword_rows = [row async for row in cursor]
        keyword_available = True
    except PyMongoError as exc:
        keyword_available = False
        log.warning("keyword_retrieval_unavailable", error_type=type(exc).__name__)

    vector_rows: list[dict[str, Any]] = []
    vector_available = False
    if services.registry.eligible(provider, model, Capability.EMBED):
        try:
            vector = (await services.registry.embed(provider, model, [query])).vectors[0]
            if len(vector) != settings.vector_dimensions:
                raise ApiError(503, "embedding_dimension_changed", "Embedding dimensions changed.")
            vector_pipeline = [
                {
                    "$vectorSearch": {
                        "index": settings.vector_index,
                        "path": "vector",
                        "queryVector": vector,
                        "numCandidates": max(candidate_limit, settings.search_candidates),
                        "limit": candidate_limit,
                        "filter": filters,
                    }
                },
                {
                    "$project": {
                        "_id": 0,
                        "vector": 0,
                        "owner": 0,
                        "score": {"$meta": "vectorSearchScore"},
                    }
                },
            ]
            cursor = await services.db.kb_chunks.aggregate(vector_pipeline)
            vector_rows = [row async for row in cursor]
            vector_available = True
        except (ProviderError, PyMongoError) as exc:
            vector_available = False
            log.warning("vector_retrieval_unavailable", error_type=type(exc).__name__)
    if not keyword_available and not vector_available:
        raise ApiError(503, "retrieval_unavailable", "Knowledge-base indexes are unavailable.")

    # Index updates are eventually consistent; verify document state before disclosure.
    result = []
    for row in fuse_ranked(
        vector_rows,
        keyword_rows,
        size,
        settings.rrf_rank_constant,
        settings.vector_weight,
        settings.keyword_weight,
    ):
        doc = await services.kb.get(owner, row["doc_id"])
        if doc and doc["status"] == "ready":
            item = {key: value for key, value in row.items() if key != "ready"}
            if doc.get("name"):
                item["source_name"] = doc["name"]
            result.append(item)
    return result
