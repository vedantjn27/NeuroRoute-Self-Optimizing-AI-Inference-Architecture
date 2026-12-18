# NeuroRoute

### Self-Optimizing AI Inference Architecture

**Adaptive routing · Multimodal inference · Grounded answers · Observable execution**

![NeuroRoute neural routing visualization](frontend/public/media/readme-neural-routing.webp)

NeuroRoute is a full-stack AI inference platform that decides **how much computation a request deserves**. It can take a short text request through a lean generation path, bring in indexed knowledge or tools when evidence is needed, and add independent checking when policy or risk calls for it. Every completed run can leave a graph and trace that make its route, provider calls, latency, usage, and decision points inspectable.

**Explore:** [Problem](#the-problem) · [Workflow](#how-neuroroute-works) · [Features](#feature-set) · [Stack](#technology-stack) · [Architecture](#architecture) · [Setup](#get-started) · [Documentation map](#where-to-find-everything)

## The problem

Most AI applications send every request through essentially the same pipeline. That makes a simple definition, a document-grounded question, and a multimodal high-risk task compete for the same models and processing steps. The result can be unnecessary calls, avoidable cost, inconsistent latency, weak evidence handling, and little insight into **why** a particular answer was produced.

An adaptive system has a second challenge: choosing a route is useful only if its quality, cost, and latency are measured honestly. A small model is not automatically faster in real deployments, and extra retrieval or verification can be justified for one request while wasteful for another. NeuroRoute treats these as request-specific decisions with recorded outcomes rather than fixed claims of improvement.

## The solution

NeuroRoute analyzes the incoming request and current policy, filters models by live eligibility, and builds an execution path within token, latency, cost, and provider constraints. The path can be a single model call, a knowledge-grounded route, or a graph with media processing, tools, and verification. Failed eligible providers can trigger bounded retries or fallback. The system stores the resulting trace and exposes it through a user-facing dashboard.

The routing loop also learns from observed outcomes and delayed feedback. Candidate ranking can use measured latency, sourced reference prices, reliability, and available quality labels. Missing measurements remain unknown; they are not silently turned into zero cost, zero latency, or false confidence.

## How NeuroRoute works

![Animated NeuroRoute request workflow](frontend/public/media/readme-workflow.gif)

*[Open the high-resolution workflow diagram](frontend/public/media/readme-workflow.png).* The animation illustrates **possible** paths; one request does not run every branch.

| Request shape | Typical path | What is recorded |
| --- | --- | --- |
| Straightforward text | Policy and eligibility checks → a lean generation route with a ranked eligible model | Provider/model, attempts, output, usage, latency, trace |
| Knowledge-intensive | Tenant-scoped keyword and vector retrieval → selected model → cited answer | Retrieved sources, graph steps, citations, measured calls |
| Image, audio, tools, or elevated risk | Relevant preprocessing or guarded tool → generation → optional independent verification | Actual node sequence, model/tool outcomes, confidence signals when observed |
| Realtime text mode | Configured direct text call → answer and single-call trace | The direct provider response and observed measurements |

A **route preview** builds the planned graph without calling a model. An actual run may change after retrieval, media processing, verification, or live provider checks. The native inference API supports text, image, and audio; the OpenAI-style compatibility endpoint is a documented **text-only, non-streaming subset**.

## Feature set

| Capability | What NeuroRoute implements |
| --- | --- |
| **Adaptive model routing** | Eco, Balanced, Accuracy, and Realtime modes; live model discovery; provider allow/deny rules; model eligibility, quota and budget checks; Groq-first eligible generation by default with mode-weighted ranking; OpenRouter free-model fallback after primary providers fail. |
| **Request-built execution graphs** | LangGraph plans for generation and conditional stages, bounded retries and deadlines, streaming events, cancellation, graph visualization, and recorded plan versions. |
| **Text, image, and audio** | JSON and multipart inference; image description, speech transcription, browser microphone input, and modality-aware generation using eligible provider capabilities. |
| **Knowledge-grounded answers** | Tenant-owned TXT/PDF/DOCX ingestion, durable jobs, Atlas Vector Search plus MongoDB keyword search, reciprocal-rank fusion, optional document scoping, source citations, and prompt-injection screening for retrieved content. |
| **Guarded tools and web evidence** | Calculator, bounded SymPy operations, web search, HTTPS URL fetching, and Wikipedia summaries with validated inputs and resource limits. |
| **Confidence and escalation** | Independent model checking when required, observed confidence signals, policy thresholds, abstention, and bounded alternate-answer paths. Unobserved signals remain absent; an uncalibrated index is not presented as a probability of correctness. |
| **Learning and reuse** | Outcome-aware LinUCB selection, delayed feedback, verified-answer caching, and query memory scoped to the tenant and policy. |
| **Evaluation and comparison** | Interactive paired evaluation against a configured **Fixed Pipeline**, trace comparison, background shadow evaluation, durable benchmark runs, category outcomes, and calibration retraining from explicit labels. |
| **Analytics and exports** | Recorded request trends, model calls, route shapes, cache/escalation activity, paired results, and structured PDF and Excel review reports. Equivalent reference cost is distinguished from billed spend. |
| **Secure workspace and operations** | Email/password signup, revocable sessions, tenant isolation, separate administrator key, versioned settings, provider health, circuit breakers, quota observations, and optional Langfuse trace mirroring. |

The dashboard provides dedicated views for Overview, Playground, Execution traces, Analytics, Review reports, Knowledge base, Benchmarks, Providers & models, and Administration. The landing experience uses the supplied neural GLB, video, and artwork with desktop/mobile assets and a reduced-motion fallback.

## Architecture

![Layered NeuroRoute architecture](frontend/public/media/architecture-diagram.png)

The **React/TypeScript frontend** communicates with the **FastAPI backend** through authenticated API routes. The backend's routing core selects a request-specific path through retrieval, media/tools, model adapters, and verification. **MongoDB Atlas** holds accounts, settings, model catalog data, documents, jobs, traces, and analytics. Background workers handle ingestion, provider discovery, benchmarks, shadow evaluation, calibration, and optional telemetry delivery. Provider credentials stay on the backend.

[Read the architecture explanation](ARCHITECTURE_DIAGRAM.md) for trust boundaries, conditional branches, and a step-by-step request journey.

## Technology stack

| Layer | Technologies | Role |
| --- | --- | --- |
| **Frontend** | React, TypeScript, Vite, Tailwind CSS, React Router, TanStack Query, local shadcn-style UI primitives | Responsive landing experience and authenticated dashboard |
| **3D, motion, and charts** | Three.js, React Three Fiber, Drei, Motion, Recharts, prepared GLB/video assets | Interactive neural scene, execution views, and data visualizations |
| **Backend/API** | Python 3.12, FastAPI, Pydantic, Uvicorn, Server-Sent Events, HTTPX | Validated API, streaming, provider adapters, and service lifecycle |
| **Orchestration and learning** | LangGraph, NumPy, policy-driven routing, LinUCB | Request-built graphs, bounded execution, and learned ranking |
| **Data and retrieval** | MongoDB Atlas, Atlas Vector Search, MongoDB text search, PyMongo | Tenant-scoped persistence, hybrid retrieval, and durable jobs |
| **Document, media, and reports** | pypdf, python-docx, Pillow, SymPy, ReportLab, OpenPyXL | Source ingestion, symbolic work, image validation, PDF and Excel output |
| **Models and external evidence** | Groq, Gemini, optional Mistral, OpenRouter fallback, optional Tavily | Live model inference, embeddings, speech/vision, and web search |
| **Observability and quality** | Structlog, MongoDB traces, optional Langfuse OTLP mirror, Pytest, Ruff, mypy, Vitest, ESLint | Traceability, checks, and repeatable evaluation |
| **Dependency and deployment preparation** | uv lock/exports, npm lockfile, Render backend blueprint | Reproducible local installs and separate service deployment |

## Impact and benefits

NeuroRoute's main contribution is **controlled, inspectable allocation of inference work**. Instead of claiming a universal win, it exposes the decision and the measured result:

| Benefit | Mechanism | Evidence available to the user |
| --- | --- | --- |
| Less unnecessary processing on suitable requests | A short text fast path and a dedicated Realtime direct path avoid optional stages | Planned graph, completed graph, observed node calls |
| Better grounding when a question needs source material | Hybrid retrieval and cited generation across ready tenant documents | Source names, citations, retrieval step in the trace |
| Higher assurance when policy demands it | Independent verification, abstention, and bounded escalation | Recorded verifier outcome and observed confidence signals |
| Resilience across providers | Health-aware eligibility, circuit breakers, bounded retry, and fallback rules | Provider health, attempt log, failure and reassignment evidence |
| Decisions that can improve with experience | Feedback, measured outcomes, and learned model ranking | Learning and routing evidence, benchmark and paired evaluation results |
| Auditable product behavior | Tenant-scoped traces, analytics, review reports, and downloads | Measured latency, tokens, equivalent reference cost, quality-scored pairs |

**Measurement matters:** paired comparisons can favor either NeuroRoute or the Fixed Pipeline. Available local experiments have shown lower reference cost on some prompts and higher end-to-end latency on others; they do not establish a general cost-and-latency win. The [routing evaluation record](backend/docs/ROUTING_EVALUATION.md) preserves those outcomes and explains the comparison method. Provider-reported usage, sourced reference prices, and independent quality scores are used only when available.

## Get started

Follow the [full setup guide](SETUP_GUIDE.md) for platform-specific instructions, Atlas access, secrets, the knowledge index, verification, and deployment preparation. The short path is:

1. Install Python 3.12, uv, a Node version compatible with the lockfile, and npm. Create an Atlas cluster and obtain Groq/Gemini keys.
2. From `backend/`, create the virtual environment **before** installing packages:

   ```text
   uv venv .venv --python 3.12
   uv sync --frozen
   uv run python -m scripts.bootstrap_env
   ```

3. Fill the required values in `backend/.env` and run `uv run python -m scripts.check_config`.
4. From `frontend/`, copy `.env.example` to `.env` if needed and run `npm ci`.
5. Start the backend and frontend in separate terminals:

   ```text
   # From backend/
   uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1

   # From frontend/
   npm run dev
   ```

6. Open the URL printed by Vite. Check `/health` and `/ready` on the backend, create an account, and run a request in Playground. A new installation has no preseeded login.

The API schema is available at `http://127.0.0.1:8000/docs` when the backend runs locally. Provider and database secrets belong only in the backend environment. The root `requirements.txt` mirrors the version-pinned production export in `backend/requirements.txt`; frontend packages are locked in `frontend/package-lock.json`.

## Where to find everything

| If you want to… | Read or open |
| --- | --- |
| Install and run the entire project | [SETUP_GUIDE.md](SETUP_GUIDE.md) |
| Follow every feature's manual test with example inputs and expected results | [PROJECT_MANUAL_TESTING_GUIDE.md](PROJECT_MANUAL_TESTING_GUIDE.md) and [test media/](<test media/README.md>) |
| Understand the layered system and request journey | [ARCHITECTURE_DIAGRAM.md](ARCHITECTURE_DIAGRAM.md) and the [architecture image](frontend/public/media/architecture-diagram.png) |
| Browse the source tree before changing code | [FOLDER_STRUCTURE.txt](FOLDER_STRUCTURE.txt) |
| Set up Atlas, provider credentials, Langfuse, and environment variables | [backend/docs/ENVIRONMENT.md](backend/docs/ENVIRONMENT.md) and [backend/.env.example](backend/.env.example) |
| Understand the backend API, routing modes, budgets, and previews | [backend/README.md](backend/README.md), [orchestration guide](backend/docs/ORCHESTRATION.md), and `backend/app/api/` |
| Configure document ingestion and hybrid retrieval | [backend/docs/KNOWLEDGE_BASE.md](backend/docs/KNOWLEDGE_BASE.md) and `backend/app/rag/` |
| Inspect media and guarded tool behavior | [backend/docs/TOOLS_AND_MEDIA.md](backend/docs/TOOLS_AND_MEDIA.md) and `backend/app/tools/` |
| Understand confidence, learning, analytics, and comparisons | [confidence](backend/docs/CONFIDENCE.md), [learning](backend/docs/LEARNING.md), [analytics](backend/docs/SHADOW_AND_ANALYTICS.md), and [routing evaluation](backend/docs/ROUTING_EVALUATION.md) |
| Run benchmarks, replay requests, or use compatibility routes | [backend/docs/BENCHMARKS_AND_COMPAT.md](backend/docs/BENCHMARKS_AND_COMPAT.md) |
| Work on the React application and its media | [frontend/README.md](frontend/README.md), `frontend/src/`, and [frontend/media/README.md](frontend/media/README.md) |
| Review implementation boundaries and deployment preparation | [backend/docs/IMPLEMENTATION_AUDIT.md](backend/docs/IMPLEMENTATION_AUDIT.md), [deployment guide](backend/docs/DEPLOYMENT.md), and [render.yaml](render.yaml) |
| Run automated checks | `backend/tests/` and frontend `npm run typecheck`, `npm run lint`, `npm run test`, `npm run build` |

### Repository layout at a glance

```text
NeuroRoute/
├── backend/                 FastAPI, routing, providers, RAG, evaluation, reports
├── frontend/                React/TypeScript app, 3D landing, dashboard, media
├── test media/              Manual test fixtures
├── SETUP_GUIDE.md           Complete installation and configuration
├── PROJECT_MANUAL_TESTING_GUIDE.md
├── ARCHITECTURE_DIAGRAM.md  System explanation and architecture image
├── FOLDER_STRUCTURE.txt     Detailed directory map
└── requirements.txt         Production Python export copied from backend/
```

## Scope and verification

The implementation supports the native text, image, and audio flows described above. The OpenAI-compatible endpoint is intentionally limited to plain-text, non-streaming chat completion requests. Optional LLM meta-planning, a separate reranker, and several proposed confidence signals are outside the current supported path. Confidence may be uncalibrated until enough valid feedback supports a published calibrator. Final laptop/mobile visual acceptance and a public deployment check remain owner-led tasks; this README does not claim either has been completed.

The workflow animation is an illustration of the implemented routing choices. Dashboard metrics, model responses, and reports come from recorded backend data, not from README artwork.

---

**Intelligence isn't thinking harder, it's knowing how hard to think.**
