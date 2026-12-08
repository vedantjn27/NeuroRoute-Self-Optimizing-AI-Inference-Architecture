# Backend implementation audit — 2026-12-05

This is a code and test audit against `NEUROROUTE_BACKEND_IMPLEMENTATION.md`,
including its Section 7 API and Section 14 honesty checklist. It distinguishes
implemented behavior from optional design ideas and unverified deployment claims.

## Implemented and verified locally

| Area | Evidence |
|---|---|
| Foundation | FastAPI lifespan, Atlas indexes, tenant API-key auth, error envelope, CORS, `/health`, `/ready`, memory watchdog and runtime settings. |
| Providers | Live discovery for Groq/Gemini, disabled Mistral when its account requires billing, OpenRouter free models restricted to fallback; model identifiers are discovered or stored in config, not embedded in routing source. |
| Inference | JSON/multipart inference, SSE, persistent traces/events, bounded fallback, usage and equivalent reference cost. `/v1/plan` now previews a graph without provider calls and labels runtime evidence as pending. |
| Orchestration | Rule/optional LLM analysis, policy validation, request-built LangGraph graphs, budgets, cancellation, and explicit abstention. |
| Knowledge and tools | Tenant-filtered MongoDB text plus Atlas vector retrieval with reciprocal-rank fusion, cited generation, guarded calculator/SymPy/web/fetch/Wikipedia, speech transcription and image understanding. |
| Confidence and learning | Independent verification, observed-signal prior, budgeted escalation, delayed feedback, LinUCB observations, confidence-gated cache and query memory. Unavailable signals remain null. |
| Evaluation and analytics | Background shadow comparison, seven analytics routes, benchmark import/upload, paired statistics and per-category measures, pause/resume, calibration retraining, replay, comparison, chaos simulation and API-key metering. |
| Telemetry | MongoDB is the source of truth. Paired Langfuse keys enable a durable, bounded OTLP/HTTP trace mirror. A live request to the configured Langfuse endpoint was accepted; no separate collector is needed. |
| Quality | Ruff lint/format and strict mypy passed across 128 source files; 145 tests passed and one dedicated Atlas integration test was skipped. The bounded live three-request check completed with 116.86 MiB idle and 119.09 MiB sampled peak RSS on Windows/Python 3.12. Render YAML parsed and new routes appeared in OpenAPI. The hybrid text index exists in Atlas, but there are no ready KB documents for a live ranked-result measurement. |

No docstring-only placeholder modules remain. The only bare `pass` in application
source is an exception class body. Code does not return hardcoded success metrics,
model answers, model IDs or provider prices. Test fixtures contain synthetic values
by design. Operational defaults and safety ceilings are configuration, not
measurements.

## Explicit limits and open items

| Item | Current state |
|---|---|
| Render deployment | `render.yaml`, version pin and deployment guide are prepared. This workspace has no `.git` repository or remote and no connected Render service, so no Render build, startup, Linux RSS or public `/ready` check has occurred. Phase 12 deployment acceptance remains open. |
| Optional LLM meta-planner | The validated LLM **estimator** is implemented. A separate model-generated graph proposal for unusual combinations (spec 6.6) is not implemented; rule composition handles the supported combinations. |
| Optional reranking | Hybrid keyword plus vector retrieval is implemented using the existing Atlas vector index and an ordinary MongoDB text index. A separate Cohere/LLM reranker remains unimplemented; the unused `COHERE_API_KEY` setting was removed. Atlas Search BM25 is not used because this Free cluster already allocates its three Search/Vector index slots. |
| Confidence signal breadth | Verifier agreement and citation grounding are observed. Self-consistency, tool verification, log-probability confidence, cross-model agreement and self-rating are currently null. The response does not fabricate them. |
| Escalation breadth | Independent verifier, alternate model and bounded ensemble/upgrade paths are implemented. The proposed retrieval/tool/decomposition retries are not implemented. |
| Input prompt injection | Retrieved KB and web excerpts are screened for common role-spoofing and instruction attempts, then passed as lower-priority data separate from the system instruction. This heuristic does not guarantee immunity against novel or indirect attacks. PII detection and opt-in text redaction are implemented. |
| OpenAI compatibility | `/v1/chat/completions` is a documented text-only, non-streaming subset. It rejects multimodal content and client tool calls; it is not a complete drop-in replacement. |
| Provider quota consumed | Provider health exposes the available quota state, but exact account-wide quota consumption is not reliably exposed by all providers. Unknown values are returned as null rather than inferred. |
| Calibration | Retraining uses real explicit feedback and can publish only after validation. There is no validated calibration model until enough balanced labels arrive; the confidence output says uncalibrated. |
| Frontend | The separate `frontend/` application implements the landing page and dashboard routes, including trace JSON and benchmark CSV/JSON exports. See `frontend/PHASES.md` for the current interface audit and owner-led acceptance status. |

Optional items above are real gaps relative to the broad design document, even
though they are not needed for the currently supported backend request paths.
The deployment item is a Phase 12 gate. Do not describe the backend as deployed or
the full specification as complete until those items are resolved or explicitly
removed from the agreed scope.
