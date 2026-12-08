"""Idempotent ordinary indexes. Vector indexes wait for discovered embedding dimensions."""

from typing import Any

from pymongo import ASCENDING, DESCENDING, TEXT, IndexModel
from pymongo.operations import SearchIndexModel

from app.core.policy import OrchestrationSettings
from app.db.client import Database
from app.db.models import RuntimeSettings


async def ensure_indexes(db: Database, settings: RuntimeSettings) -> None:
    definitions = {
        "accounts": [IndexModel("email", unique=True), IndexModel("account_id", unique=True)],
        "account_sessions": [
            IndexModel("token_hash", unique=True),
            IndexModel("expires_at", expireAfterSeconds=0),
            IndexModel("account_id"),
        ],
        "auth_attempts": [IndexModel("expires_at", expireAfterSeconds=0)],
        "api_keys": [IndexModel("key_hash", unique=True), IndexModel("key_id", unique=True)],
        "settings": [IndexModel("key", unique=True)],
        "models": [IndexModel([("provider", ASCENDING), ("model_id", ASCENDING)], unique=True)],
        "traces": [
            IndexModel("trace_id", unique=True),
            IndexModel([("tenant_id", ASCENDING), ("created_at", DESCENDING)]),
            IndexModel("api_key_id"),
            IndexModel("status"),
        ],
        "replay_inputs": [
            IndexModel([("tenant_id", ASCENDING), ("trace_id", ASCENDING)], unique=True),
        ],
        "events": [
            IndexModel([("trace_id", ASCENDING), ("ts", ASCENDING)]),
            IndexModel(
                [("tenant_id", ASCENDING), ("trace_id", ASCENDING), ("sequence", ASCENDING)]
            ),
        ],
        "bandit_state": [
            IndexModel([("tenant_id", ASCENDING), ("arm_id", ASCENDING)], unique=True)
        ],
        "calibration": [IndexModel("version", unique=True)],
        "outcomes": [
            IndexModel(
                [
                    ("tenant_id", ASCENDING),
                    ("trace_id", ASCENDING),
                    ("kind", ASCENDING),
                    ("action", ASCENDING),
                ],
                unique=True,
            ),
            IndexModel(
                [
                    ("tenant_id", ASCENDING),
                    ("action", ASCENDING),
                    ("context_bucket", ASCENDING),
                    ("created_at", DESCENDING),
                ]
            ),
            IndexModel(
                [
                    ("tenant_id", ASCENDING),
                    ("kind", ASCENDING),
                    ("arm_id", ASCENDING),
                    ("created_at", DESCENDING),
                ]
            ),
        ],
        "kb_documents": [IndexModel([("owner", ASCENDING), ("doc_id", ASCENDING)], unique=True)],
        "kb_chunks": [
            IndexModel(
                [("owner", ASCENDING), ("doc_id", ASCENDING), ("ordinal", ASCENDING)], unique=True
            ),
            IndexModel([("owner", ASCENDING), ("text", TEXT)], name="kb_keyword"),
        ],
        "semantic_cache": [
            IndexModel(
                [
                    ("tenant_id", ASCENDING),
                    ("policy_hash", ASCENDING),
                    ("query_hash", ASCENDING),
                    ("embedding_model", ASCENDING),
                ],
                unique=True,
            )
        ],
        "query_memory": [
            IndexModel(
                [
                    ("tenant_id", ASCENDING),
                    ("query_hash", ASCENDING),
                    ("embedding_model", ASCENDING),
                ],
                unique=True,
            )
        ],
        "provider_health": [IndexModel([("provider", ASCENDING), ("window_start", DESCENDING)])],
        "benchmarks": [
            IndexModel([("tenant_id", ASCENDING), ("run_id", ASCENDING)], unique=True),
            IndexModel([("status", ASCENDING), ("locked_until", ASCENDING)]),
        ],
        "benchmark_items": [
            IndexModel([("run_id", ASCENDING), ("item_id", ASCENDING)], unique=True)
        ],
        "jobs": [
            IndexModel("job_id", unique=True),
            IndexModel([("status", ASCENDING), ("locked_until", ASCENDING)]),
            IndexModel([("tenant_id", ASCENDING), ("created_at", DESCENDING)]),
        ],
        "feedback": [
            IndexModel(
                [("tenant_id", ASCENDING), ("trace_id", ASCENDING), ("api_key_id", ASCENDING)],
                unique=True,
            )
        ],
        "shadow_jobs": [
            IndexModel([("tenant_id", ASCENDING), ("trace_id", ASCENDING)], unique=True),
            IndexModel([("status", ASCENDING), ("next_attempt_at", ASCENDING)]),
            IndexModel("expires_at", expireAfterSeconds=0),
        ],
        "rate_limits": [IndexModel("expires_at", expireAfterSeconds=0)],
        "tool_cache": [IndexModel("expires_at", expireAfterSeconds=0)],
        "chaos": [
            IndexModel("provider", unique=True),
            IndexModel("expires_at", expireAfterSeconds=0),
        ],
        "telemetry_jobs": [
            IndexModel("trace_id", unique=True),
            IndexModel([("status", ASCENDING), ("next_attempt_at", ASCENDING)]),
            IndexModel("expires_at", expireAfterSeconds=0),
        ],
    }
    for name, indexes in definitions.items():
        await db[name].create_indexes(indexes)
    await ensure_retention(db, settings)


async def ensure_retention(db: Database, settings: RuntimeSettings) -> None:
    for collection, field, retention in [
        ("traces", "created_at", settings.trace_retention_seconds),
        ("replay_inputs", "created_at", settings.trace_retention_seconds),
        ("events", "ts", settings.trace_retention_seconds),
        ("semantic_cache", "created_at", settings.cache_retention_seconds),
        ("query_memory", "created_at", settings.cache_retention_seconds),
        ("outcomes", "created_at", settings.outcome_retention_seconds),
        ("feedback", "created_at", settings.outcome_retention_seconds),
        ("provider_health", "window_start", settings.provider_health_retention_seconds),
    ]:
        indexes = await db[collection].index_information()
        existing = indexes.get("retention")
        if existing is None:
            await db[collection].create_index(field, name="retention", expireAfterSeconds=retention)
        elif existing.get("expireAfterSeconds") != retention:
            await db.command(
                {
                    "collMod": collection,
                    "index": {"name": "retention", "expireAfterSeconds": retention},
                }
            )


async def ensure_learning_vector_indexes(
    db: Database,
    settings: OrchestrationSettings,
    dimensions: int | None,
) -> dict[str, str]:
    if dimensions is None:
        return {
            "semantic_cache": "embedding_dimensions_unconfigured",
            "query_memory": "embedding_dimensions_unconfigured",
        }
    result: dict[str, str] = {}
    for collection_name, index_name, filters in (
        (
            "semantic_cache",
            settings.cache_vector_index,
            ("tenant_id", "policy_hash", "embedding_model"),
        ),
        ("query_memory", settings.query_memory_vector_index, ("tenant_id", "embedding_model")),
    ):
        collection = db[collection_name]
        existing = [row async for row in await collection.list_search_indexes()]
        current = next((row for row in existing if row.get("name") == index_name), None)
        if current:
            fields = (current.get("latestDefinition") or current.get("definition") or {}).get(
                "fields", []
            )
            vector: dict[str, Any] = next(
                (field for field in fields if field.get("type") == "vector"), {}
            )
            result[collection_name] = (
                "queryable"
                if vector.get("numDimensions") == dimensions and current.get("queryable")
                else "building"
                if vector.get("numDimensions") == dimensions
                else "dimension_mismatch"
            )
            continue
        definition: dict[str, Any] = {
            "fields": [
                {
                    "type": "vector",
                    "path": "query_embedding",
                    "numDimensions": dimensions,
                    "similarity": "cosine",
                },
                *({"type": "filter", "path": name} for name in filters),
            ]
        }
        await collection.create_search_index(
            model=SearchIndexModel(definition=definition, name=index_name, type="vectorSearch")
        )
        result[collection_name] = "building"
    return result
