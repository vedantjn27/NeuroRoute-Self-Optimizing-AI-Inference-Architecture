"""Recoverable ingestion worker; all source bytes and progress live in MongoDB."""

import asyncio
from typing import Any

import structlog

from app.providers.base import Capability
from app.rag.chunker import chunk_text
from app.rag.ingest import parse
from app.services import Services
from app.utils.time import utcnow

log = structlog.get_logger()


async def process_one(services: Services, row: dict[str, Any]) -> None:
    cfg = services.rag
    owner, doc_id = row["tenant_id"], row["doc_id"]
    try:
        doc = await services.kb.get(owner, doc_id)
        if doc is None or doc["status"] == "deleted":
            await services.jobs.finish(row, "cancelled", "document_deleted")
            await services.kb.chunks.delete_many({"owner": owner, "doc_id": doc_id})
            return
        if doc["status"] == "ready":
            await services.jobs.finish(row, "done")
            return
        text = parse(bytes(doc["source"]), doc["media_type"], cfg)
        chunks = chunk_text(text, cfg)
        if not cfg.embedding_provider or not cfg.embedding_model:
            raise ValueError("embedding_not_configured")
        if not await services.kb.status(owner, doc_id, "processing", chunk_count=len(chunks)):
            await services.jobs.finish(row, "cancelled", "document_deleted")
            return
        if not await services.jobs.advance(row, 0, cfg.job_lease_seconds, len(chunks)):
            return
        for start in range(0, len(chunks), cfg.embedding_batch_size):
            batch = chunks[start : start + cfg.embedding_batch_size]
            embeddings = await services.registry.embed(
                cfg.embedding_provider, cfg.embedding_model, batch
            )
            if len(embeddings.vectors) != len(batch):
                raise ValueError("embedding_count_mismatch")
            dimension = len(embeddings.vectors[0])
            if cfg.vector_dimensions != dimension or any(
                len(v) != dimension for v in embeddings.vectors
            ):
                raise ValueError("embedding_dimension_mismatch")
            if not await services.jobs.advance(row, start, cfg.job_lease_seconds):
                return
            current = await services.kb.get(owner, doc_id)
            if current is None or current["status"] == "deleted":
                await services.jobs.finish(row, "cancelled", "document_deleted")
                await services.kb.chunks.delete_many({"owner": owner, "doc_id": doc_id})
                return
            rows = [
                {
                    "owner": owner,
                    "doc_id": doc_id,
                    "ordinal": start + i,
                    "chunk_id": f"{doc_id}:{start + i}",
                    "text": part,
                    "vector": vector,
                    "embedding_model": cfg.embedding_model,
                    "ready": False,
                    "created_at": utcnow(),
                }
                for i, (part, vector) in enumerate(zip(batch, embeddings.vectors, strict=True))
            ]
            await services.kb.put_chunks(owner, doc_id, rows)
            await services.jobs.advance(row, start + len(batch), cfg.job_lease_seconds)
        if not await services.jobs.advance(row, len(chunks), cfg.job_lease_seconds):
            return
        current = await services.kb.get(owner, doc_id)
        if current is None or current["status"] == "deleted":
            await services.jobs.finish(row, "cancelled", "document_deleted")
            await services.kb.chunks.delete_many({"owner": owner, "doc_id": doc_id})
            return
        await services.kb.chunks.update_many(
            {"owner": owner, "doc_id": doc_id}, {"$set": {"ready": True}}
        )
        if not await services.kb.status(owner, doc_id, "ready", source=None):
            await services.kb.chunks.delete_many({"owner": owner, "doc_id": doc_id})
            return
        await services.jobs.finish(row, "done")
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.warning("kb_ingestion_failed", error_type=type(exc).__name__, job_id=row["job_id"])
        await services.jobs.finish(row, "failed", type(exc).__name__)
        await services.kb.status(owner, doc_id, "failed", reason=type(exc).__name__)


async def run(services: Services) -> None:
    while True:
        cfg = services.rag
        embedding_ready = bool(
            cfg.embedding_provider
            and cfg.embedding_model
            and services.registry.eligible(
                cfg.embedding_provider, cfg.embedding_model, Capability.EMBED
            )
        )
        if services.database_ready and services.runtime.jobs_allowed.is_set() and embedding_ready:
            try:
                row = await services.jobs.lease(services.rag.job_lease_seconds)
                if row:
                    services.runtime.running_jobs += 1
                    try:
                        await process_one(services, row)
                    finally:
                        services.runtime.running_jobs -= 1
                    continue
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("kb_worker_error", error_type=type(exc).__name__)
        await asyncio.sleep(services.rag.job_poll_seconds)
