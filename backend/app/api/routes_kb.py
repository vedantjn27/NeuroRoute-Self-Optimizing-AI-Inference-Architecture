"""Tenant-scoped source uploads, document state and hybrid search."""

from typing import Annotated, Any

from fastapi import APIRouter, File, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import AdminDep, ServicesDep, UserDep
from app.api.errors import ApiError
from app.rag.ingest import parse
from app.rag.retriever import search
from app.rag.settings import RagSettings

router = APIRouter(prefix="/v1/kb", tags=["knowledge-base"])


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=8000)
    doc_ids: list[str] | None = Field(default=None, max_length=50)
    limit: int | None = Field(default=None, ge=1, le=20)


@router.post("/documents", status_code=202)
async def upload(
    services: ServicesDep, identity: UserDep, file: Annotated[UploadFile, File()]
) -> dict[str, Any]:
    data = await file.read(services.rag.max_upload_bytes + 1)
    if len(data) > services.rag.max_upload_bytes:
        raise ApiError(413, "document_too_large", "Document exceeds upload limit.")
    media = file.content_type or ""
    try:
        parse(data, media, services.rag)
    except Exception:
        raise ApiError(
            422, "invalid_document", "Document content is unsupported or invalid."
        ) from None
    doc = await services.kb.create(identity.tenant_id, file.filename or "document", media, data)
    try:
        job = await services.jobs.create(identity.tenant_id, doc["doc_id"])
    except Exception:
        await services.kb.delete(identity.tenant_id, doc["doc_id"])
        raise
    return {"document": doc, "job": job}


@router.get("/documents")
async def documents(
    services: ServicesDep, identity: UserDep, offset: int = 0, limit: int = 50
) -> list[dict[str, Any]]:
    if offset < 0 or limit < 1 or limit > 100:
        raise ApiError(422, "invalid_pagination", "Pagination is out of range.")
    return await services.kb.list_documents(identity.tenant_id, offset, limit)


@router.delete("/documents/{doc_id}")
async def delete_document(doc_id: str, services: ServicesDep, identity: UserDep) -> dict[str, bool]:
    if not await services.kb.delete(identity.tenant_id, doc_id):
        raise ApiError(404, "document_not_found", "Document not found.")
    await services.jobs.cancel_document(identity.tenant_id, doc_id)
    return {"deleted": True}


@router.post("/search")
async def search_kb(
    body: SearchRequest, services: ServicesDep, identity: UserDep
) -> dict[str, Any]:
    return {
        "chunks": await search(
            services, identity.tenant_id, body.query, services.rag, body.doc_ids, body.limit
        )
    }


@router.get("/admin/settings")
async def get_settings(services: ServicesDep, identity: AdminDep) -> dict[str, Any]:
    doc = await services.db.settings.find_one({"key": "rag"}, {"_id": 0})
    return doc or {}


class Update(BaseModel):
    version: int = Field(gt=0)
    value: RagSettings


@router.put("/admin/settings")
async def set_settings(body: Update, services: ServicesDep, identity: AdminDep) -> dict[str, Any]:
    from pymongo import ReturnDocument

    doc = await services.db.settings.find_one_and_update(
        {"key": "rag", "version": body.version},
        {"$set": {"value": body.value.model_dump()}, "$inc": {"version": 1}},
        return_document=ReturnDocument.AFTER,
        projection={"_id": 0},
    )
    if not doc:
        raise ApiError(409, "settings_conflict", "Fetch current knowledge-base settings.")
    await services.reload_rag()
    return doc
