# NeuroRoute architecture diagram

![NeuroRoute system architecture](frontend/public/media/architecture-diagram.png)

The [full-size PNG](frontend/public/media/architecture-diagram.png) is a 3000 × 2680 layered image generated from the implementation structure. Its source renderer is `frontend/scripts/generate_architecture_diagram.py`. The left column shows request inputs and evidence, the center groups backend layers, the right column shows frontend surfaces, and the lower strip shows background work, deployment separation, and optional observability. Colored arrows indicate major connections and layer order; they do not mean every request executes every listed service.

## 1. Browser and API boundary

The `frontend/` application is React with TypeScript and Vite. It serves the public landing page and signup/login screens. Protected `/app` routes cover Overview, Playground, execution traces, analytics, reports, knowledge, benchmarks, provider status, and administration. The frontend uses a revocable account session in browser tab storage and calls the FastAPI API through Vite's `/api` proxy in local development. The public frontend build contains no provider or database secrets.

`backend/app/main.py` creates the FastAPI application, wires routers and middleware, and starts background workers. Auth routes create and validate accounts and sessions. Other API routes handle inference, dry-run plans, trace history, knowledge, analytics, benchmarks, reports, and administrative settings. Tenant identity is attached to user operations, while system controls require the separate admin key. `/health` checks process liveness; `/ready` checks MongoDB and live provider discovery.

## 2. Routing and execution

The request router in `backend/app/core/` combines request text, selected mode, policy limits, device profile, live model eligibility, and versioned orchestration settings. A **preview** (`POST /v1/plan`) builds a planned route and estimate without a provider call or completed trace. A **run** (`POST /v1/infer` or streaming variant) builds and executes the selected graph, records actual attempts, and can retry or use an eligible fallback under policy and budget limits.

Ordinary short text requests may take a one-generation fast path, skipping optional LLM analysis, semantic cache embedding, query-memory embedding, and verification. More involved requests can add retrieval, tools or media preprocessing, and independent checking when required. Realtime is a configured single text-model call; it skips the adaptive stages and rejects workflows requiring those stages. OpenRouter is an optional free-model fallback after eligible primary providers fail. Models and availability are discovered at runtime; model tiers, price references, and routing settings are stored as configuration or versioned settings, rather than hardcoded answers.

The provider adapters in `backend/app/providers/` call Groq, Gemini, and any enabled optional provider. The registry tracks discovered capabilities, health, quota signals, and circuit breakers. A candidate must satisfy request policy and current eligibility before selection. Observed latency and provider-reported usage are recorded where available; absent values stay unknown.

## 3. Evidence, media, and tools

The knowledge flow in `backend/app/rag/` accepts TXT, PDF, and DOCX documents. A durable job parses, chunks, and embeds the text. Retrieval combines tenant-scoped keyword and vector matches, merges ranked results, and verifies that each source is still ready. A request may search all ready tenant documents when its text indicates knowledge is needed. Selecting document IDs limits retrieval to those documents; an explicit knowledge search can require the path. Citations identify retrieved sources. Retrieved and web content is treated as untrusted data before it reaches generation.

`backend/app/tools/` contains bounded calculator, SymPy, web, URL, and Wikipedia integrations. Image understanding and audio transcription use eligible external model capabilities. These nodes run only when the request and policy call for them; a plain text request does not traverse them merely because they appear in the architecture diagram.

The generated response may be independently checked, and confidence is reported only when a measured verification path supports it. A direct call without an independent check can return a useful answer but must not claim measured confidence. The trace records the planned graph, node attempts, provider outcomes, budgets, and observed signals for the dashboard.

## 4. Persistence and background work

MongoDB Atlas stores accounts and session hashes, tenant-scoped API keys, versioned settings, model catalog data, traces and events, feedback, analytics, cache and learning data, knowledge documents and chunks, and durable job records. Ordinary indexes are created by the backend at startup. Atlas Vector Search needs a separately configured index matching the current embedding model's dimensions and filter fields.

The FastAPI lifespan starts workers for database maintenance, provider discovery, knowledge ingestion, shadow comparisons, benchmarks, calibration, and optional Langfuse delivery. Background jobs are persisted in MongoDB so work can recover after a process restart. The dashboard's Analytics and Review reports read recorded data from the backend; the PDF and Excel exports are generated from the same tenant-scoped snapshot. The optional Langfuse mirror sends bounded completed-trace data asynchronously; MongoDB remains the source of truth if mirroring is disabled or delayed.

## 5. One request, step by step

1. The signed-in user submits a request in Playground. The browser sends it to FastAPI with the account session.
2. FastAPI validates authentication, limits, input type, and request policy.
3. The router checks eligible live models and builds a request-specific plan. It adds knowledge, media, tools, or verification nodes only when needed.
4. Each execution node calls an eligible provider or local bounded tool, respecting deadlines and token/cost reservations. Actual attempts and provider responses are recorded.
5. The service returns an answer or a clear abstention/failure state. Streaming may send events as execution proceeds.
6. The trace and observations are stored in MongoDB. Execution traces, analytics, benchmarks, and reports can later read these recorded results. If configured, a background worker mirrors bounded telemetry to Langfuse.

For installation and configuration, follow [SETUP_GUIDE.md](SETUP_GUIDE.md). For route details, see [backend/docs/ORCHESTRATION.md](backend/docs/ORCHESTRATION.md); for document setup, see [backend/docs/KNOWLEDGE_BASE.md](backend/docs/KNOWLEDGE_BASE.md).
