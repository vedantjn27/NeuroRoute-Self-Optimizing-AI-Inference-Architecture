# Phase 6: knowledge base and retrieval

The backend accepts UTF-8 plain text, PDF, and DOCX uploads. A document is stored in
MongoDB with its source bytes, then a leased background job parses, chunks, and embeds
it. Progress and leases survive process restarts. A completed job releases the source
bytes and makes its chunks searchable. Deleted documents are hidden immediately and
their chunks are removed; a tombstone prevents a concurrent worker from publishing
the document again.

## Configuration

RAG settings live in the versioned MongoDB `settings` document with key `rag`. The
fresh-database seed in `config/defaults.yaml` leaves the embedding provider, model,
and vector dimensions unset. Set them through the administrator settings endpoint
after verifying a discovered embedding model and its output dimensions. The current
project configuration uses the discovered Gemini embedding model and its observed
3072-dimensional vectors. This selection is stored in MongoDB, not in application
code or `.env`; the existing Gemini key supplies it. No new secret is required.

`GET /v1/kb/admin/settings` returns `{key, version, value}`. Send the complete value
and current version to `PUT /v1/kb/admin/settings`; stale versions return 409.
Limits include upload bytes, extracted text, PDF pages, DOCX archive size, chunks,
batch size, search candidates, and generation context. Changing embedding model or
dimensions requires a matching vector index and re-embedding existing documents.

Create an Atlas Vector Search index named by `vector_index` on `kb_chunks` with a
`vector` field of the configured dimensions and cosine similarity. Add filter fields
`owner`, `doc_id`, `ready`, and `embedding_model`. Atlas Vector Search index creation
is an operational setup step; ordinary MongoDB indexes are created by the backend.
The index must report queryable before search can return results.

The backend also creates an ordinary compound MongoDB text index named `kb_keyword`
on `(owner, text)`. A search runs tenant-filtered `$text` and `$vectorSearch` queries,
then merges their bounded result lists using reciprocal-rank fusion. The result's
`score_type` is `reciprocal_rank_fusion` and `retrieval_sources` reports `keyword`,
`vector`, or both. Raw text and vector scores are not added because their scales
differ. The keyword candidate count, query-length bound, RRF constant and source weights live in
versioned RAG settings. If one retrieval source is unavailable, the other can still
serve results; if neither works, search returns 503. The ordinary text index does
not consume another Atlas Search index slot. Atlas currently permits only three
[Search/Vector indexes on Free clusters](https://www.mongodb.com/docs/search/deployment/feature-compatibility/).

## API flow

All endpoints require a bearer API key. Document, job, and search operations use
the authenticated tenant identity. The admin settings routes require an admin key.

1. `POST /v1/kb/documents` with multipart field `file` returns 202 with `document`
   and `job`. Supported MIME types are `text/plain`, `application/pdf`, and
   `application/vnd.openxmlformats-officedocument.wordprocessingml.document`.
2. Poll `GET /v1/jobs/{job_id}` until `done`, `failed`, or `cancelled`.
3. `GET /v1/kb/documents` lists nondeleted documents with `offset` and `limit`.
4. `POST /v1/kb/search` accepts `{ "query": "...", "doc_ids": ["..."] }` and
   returns fused scored chunks. Omit `doc_ids` to search all ready documents in your tenant.
5. `POST /v1/infer` accepts `doc_ids`, `search_knowledge`, and optional
   `policy.require_citations`. In the automatic route, tenant-scoped indexed text
   matches or an explicit source reference trigger knowledge search. Set
   `search_knowledge: true` to force a search of all ready
   tenant documents automatically; nonempty `doc_ids` restrict both keyword
   and vector retrieval to those documents.
   Retrieval filters the tenant in both keyword and vector queries, then verifies each
   document is still ready before returning its text. A retrieval node is recorded
   in the request graph. Responses include citations with chunk IDs, document IDs,
   retrieval scores, and the source filename when available.
6. `DELETE /v1/kb/documents/{doc_id}` hides the document, cancels its active job,
   and removes chunks.

An explicit document scope or `require_citations` with no retrieved evidence causes
abstention. Generated citation IDs are checked against the retrieved chunks;
unknown IDs cause abstention when citations are required. Source excerpts are sent
as an untrusted data section in a user message; only the handling rule is in the system
message. Suspicious role-spoofing, instruction-override, secret-request and agent-
redirection excerpts are dropped before generation, with rejection counts in the
trace. This is a bounded heuristic, not a guarantee against every injection. This
phase validates citation references, but it does not prove that every claim is
semantically entailed by a cited excerpt. Claim-level independent verification and
calibrated confidence are scheduled for Phase 8.

Search depends on a configured embedding model and at least one working retrieval
source. If both fail, the debug search endpoint returns 503; inference that requires
evidence abstains. The background worker records failures on the job and
document. Upload validation is bounded by size and PDF/DOCX extraction limits.
