# Approved phase boundaries

The user requires permission **before starting each phase**. Phase 1 was approved on
2026-12-01 (Asia/Calcutta). Approval for Phase 1 does not authorize Phase 2 or deployment.
Preserve this gate in subsequent work. Update `.gitignore` with every new artifact category.

## Phase 1 completion record

- Separate backend and frontend directories created; subsequent-phase modules are docstrings only.
- Python 3.12 virtual environment created before installing locked dependencies.
- `.env.example`, ignored `.env`, generated admin key, locked production/development requirements,
  configuration validator, bootstrap utility and setup documentation created.
- 14 configuration tests passed. Ruff lint and formatting passed. Strict mypy passed for
  102 application/script source files.
- Verified ignore rules against Git, bootstrap idempotency, and absence of the generated
  secret outside `.env`; checked the lock for prohibited heavyweight packages.
- Offline configuration check correctly reports three missing account values:
  `MONGODB_URI`, `GROQ_API_KEY`, `GEMINI_API_KEY`. No provider calls were made.
- Phase 2 was subsequently approved by the user.

| Phase | Scope | Completion gate |
|---|---|---|
| 1 | Structure, environment configuration, virtual environment, dependency lock, credentials guide | Scaffold/configuration checks pass; secrets excluded |
| 2 | FastAPI, MongoDB, indexes, API-key auth, logging, errors, health, runtime watchdog | Runnable foundation; measured idle RSS; isolation and auth tests |
| 3 | Provider adapters, registry/discovery, quotas, breakers, health | Provider contract/failure tests and authorized live checks |
| 4 | Single-node real inference, usage, equivalent cost, trace persistence | Real request trace and honest missing-data behavior |
| 5 | Estimator, policy, planner/validator, LangGraph, SSE/cancellation | Different graph shapes, bounded streaming, memory gate |
| 6 | Resumable KB ingestion, vector indexes, retrieval, citations, grounding | Tenant-isolated retrieval and interrupted-job recovery |
| 7 | Guarded tools, web retrieval, audio and vision | Security, payload, timeout and modality checks |
| 8 | Confidence signals, budget, escalation, verification, abstention | Budget invariants, missing-signal handling, enforced risk policy |
| 9 | LinUCB learning, delayed rewards, cache, query memory | Persistence, isolation, cache gating, reward idempotency |
| 10 | Shadow evaluation, judge, analytics, savings | Paired real observations and honest uncertainty/empty states |
| 11 | Benchmark, calibration, replay/compare, compatibility API, metering, admin | Complete Section 7 coverage and resumable evaluations |
| 12 | Hardening, integration/load testing, deployment preparation | Measured resource bounds and live end-to-end acceptance |

Tests and documentation accompany each implementation phase. Synthetic data belongs only
in isolated tests; user-facing results must derive from real executions.

## Implementation decisions and unresolved constraints

- Keep backend implementation under `backend/` and reserve `frontend/` for separate work.
- Historical Phase 1 scaffolding used docstring-only future modules; Phase 12 removed the unused files. No fake endpoint responses or dummy metrics.
- Runtime settings are configurable operational defaults, not fabricated observations.
- Bearer API keys are specified; JWT is not needed at this stage.
- Rename the ambiguous trace fields to distinct confidence `score` and `calibrated` fields.
- High risk raises confidence requirements and requires independent verification. If verification
  cannot fit the budget or no eligible independent family exists, abstain or report the explicit
  unmet requirement; do not silently bypass policy. Provider brand does not establish model family.
- Scope cache, query memory, traces, KB, jobs, feedback and replay access to the tenant.
- Model discovery cannot be assumed to expose pricing, context limits, or quota. Missing values
  stay unknown until sourced; never interpret an unknown price as zero.
- Cache safety checks need risk/time-sensitivity classification before reuse; the specification's
  cache-before-estimator diagram must not bypass that requirement.
- Symbolic input needs an allowlisted parser; SymPy convenience parsers are not inherently safe
  for untrusted expressions. No raw eval/exec.
- Resumable document/audio jobs and replay need a bounded durable input strategy in MongoDB;
  a local file path or process memory cannot survive a host restart. Resolve in Phase 6.
- Delayed bandit rewards must update an observation idempotently; they must not double-count it.
- Default packages stay lightweight. Optional integrations are added when implemented and audited.
- Runtime configuration starts with an empty seed map; introduce validated defaults alongside
  each consumer instead of speculative values.

## Hosting verification

Checked against official documentation on 2026-12-01:

- [Render free services](https://render.com/docs/free) are a constrained deployment target;
  Render explicitly advises against using free instances for production applications.
  Production-quality implementation does not guarantee production availability on free hosting.
- [Atlas free-cluster limitations](https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/)
  must guide storage and index design. Recheck available vector/search indexes before Phase 6.
- Prefer actual outbound-IP allowlists to blanket network access. Confirm the chosen host's
  available egress ranges when deployment is prepared.

Model IDs and provider limits will be checked in Phase 3 and discovered at runtime.
Application idle/peak RSS is not yet measured because the service is a Phase 2 deliverable.

## User changes before Phase 2 (2026-12-01)

- Allow all origins via `CORS_ORIGINS=["*"]`; use `allow_credentials=False` and allow
  explicit Bearer Authorization headers when CORS middleware is implemented.
- Remove optional Cerebras from the active scaffold and environment configuration.
- Use `LANGFUSE_BASE_URL=https://cloud.langfuse.com` for the selected EU project.
- Select Langfuse Cloud Hobby for trace mirroring; leave the separate OTLP endpoint blank.
- These decisions supersede conflicting entries in the original implementation specification.
- These changes preceded Phase 2 approval.

## Phase 2 completion record

- Runnable FastAPI app with async lifespan, recoverable MongoDB initialization,
  ordinary indexes and versioned runtime settings.
- Hash-only API keys, scoped identities, revocation and atomic MongoDB rate limits.
- Liveness, readiness, admin runtime/settings/key APIs, sanitized errors, JSON logs,
  request correlation and HTTP audit records.
- All-origins CORS allows Bearer headers without cookie credentials.
- Memory watchdog measures RSS, process sockets where available, requests, jobs and
  loop lag; pressure rejects work and pauses future background jobs.
- Local HTTP smoke test initialized the configured Atlas database. Idle Windows
  working set measured **80.9 MiB**. `/ready` honestly reports no verified providers.
- 32 local tests passed; Ruff lint/format and strict mypy passed. The isolated Atlas
  integration test is skipped until a separate test credential is configured.
- Isolated Atlas integration testing requires a separate credential with temporary
  database privileges; the app credential cannot create that test database.
- Phase 3 requires separate approval.

## Phase 3 completion record

- Provider contracts and HTTP adapters, native Gemini REST, discovery persistence,
  admin model overrides, provider settings, health APIs and readiness are connected.
- Persisted provider/model quota reservations and circuit breakers, observed latency
  statistics, bounded streams and OpenRouter free-only fallback guards implemented.
- 58 local tests passed; lint, formatting and strict mypy passed. The isolated Atlas
  test still requires its dedicated credential. Real Atlas discovery and full HTTP
  smoke checks passed independently of that test.
- 138 models discovered, including 11 free OpenRouter variants. Groq generation
  verified; Gemini 3.1 Flash-Lite subsequently verified successfully after earlier
  model-specific failures; Mistral HTTP 402 is persisted as
  a billing block. OpenRouter live generation was not invoked.
- Local HTTP service RSS measured 83.86 MiB after discovery. Credentials preserved;
  no new dependencies or unignored output artifacts introduced.
- See [provider behavior and verification](PROVIDERS.md). Phase 4 requires approval.

## Phase 4 completion record (2026-12-02)

- Phase 4 was explicitly approved by the user. Phase 5 is not approved.
- Added authenticated `POST /v1/infer` for one explicit provider/model text-generation
  node, with output-token ceilings and a bounded registry execution deadline.
- Initial traces persist before provider invocation; final traces persist before returning
  success. Failed calls retain sanitized reasons and unknown usage instead of invented values.
- Added tenant-scoped trace detail and paginated inference history. Admin keys do not bypass
  tenant isolation. Input/node previews are bounded; final output is stored with the trace TTL.
- Reference cost is calculated from real usage and sourced registry prices, with the price
  snapshot retained. Missing usage/prices remain null. Confidence is explicitly unevaluated.
- Preserved Mistral's billing block and the OpenRouter fallback-only restriction. This phase
  does not perform automatic model selection or fallbacks; failures are returned honestly.
- Added operational settings to `.env.example` and `.env` without replacing credentials.
  No new dependencies or artifact categories; existing ignore rules still cover runtime output.
- 72 tests passed, 1 dedicated-Atlas integration test skipped; Ruff and strict mypy
  passed (112 application/script source files). Configuration validation passed.
- Real local HTTP inference with Groq GPT-OSS 120B returned 200 with 77 input and 29 output
  tokens; its MongoDB trace matched the response. Unauthenticated trace access returned 401.
  Recorded latency was 547.65 ms and sampled Windows RSS was 84.30 MiB. Reference cost
  correctly remained unknown because no sourced price was configured for that model.
- See [request contract, validation, and durability limits](INFERENCE.md). Streaming,
  automatic routing and graph planning remain Phase 5, requiring separate permission.

## Phase 5 completion record (2026-12-02)

- The user explicitly approved Phase 5. Phase 6 is not approved.
- Added optional request policy defaults, provider allow/deny controls, offline abstention,
  device constraints and fail-closed unmet citation/confidence/risk requirements.
- Added rule-based features and an optional schema-validated LLM estimator with bounded
  retries. The estimator defaults to disabled until an administrator configures a model.
  Query-memory learning and independent confidence verification remain later phases.
- Live candidates are ranked using configured price/latency/reliability weights. Unknown
  information is labelled; model IDs are not hardcoded. Graphs are constructed from features,
  validated/repaired, and compiled per request using LangGraph. Direct generation, parallel
  independent branches with fusion, and abstention graph shapes are covered by tests.
- Added atomic request budget reservations, global/node deadlines, bounded retries and
  automatic transient-error fallback. OpenRouter stays fallback-only; no model switch is
  allowed after final-answer text begins. Explicit model selection remains pinned.
- Added bounded SSE queues, persist-before-send events, token streaming, tenant-scoped
  event history, upstream stream closure and shielded disconnect cleanup. Cancelled requests
  persist their final state when MongoDB is reachable. No fake confidence/escalation events.
- Added versioned admin orchestration settings and input/total-token server ceilings.
  Existing `.env` credentials were preserved. The already-installed AnyIO package is now
  declared directly; lock and both requirements exports were refreshed without new packages.
  Existing ignore rules cover all generated artifacts; no new artifact category was added.
- Final checks: 85 tests passed, one dedicated-Atlas integration test skipped; Ruff lint,
  formatting (132 files), and strict mypy (117 source files) passed.
- Live HTTP verification: three concurrent automatically routed Groq requests succeeded;
  their MongoDB traces matched. SSE tokens matched the final answer and persisted events.
  A socket disconnect recorded `stop_reason=cancelled`; offline policy made no model call.
  Sampled peak/post-request Windows RSS was 116.32 MiB. This is not a Render load test.
- Optional LLM meta-planning remains an unimplemented extension; the supported planner is
  the feature-driven rule composer. Live checks used rules-only estimation; multipart
  estimation/fusion and provider fallback were verified with isolated fixtures.
- See [Phase 5 API, policy and validation details](ORCHESTRATION.md). Phase 6 (RAG and
  resumable knowledge-base ingestion) requires separate user approval.

## Phase 5 activation gate completed (2026-12-02)

The user required enabling and live-verifying optional LLM analysis before accepting
Phase 5 as finished. The previous completion statement was premature for that requirement.

- Enabled Groq `openai/gpt-oss-20b` using the existing key, through the authenticated
  settings API. MongoDB orchestration version 4 persists the selection and enabled flag.
- Configured a 1024-token analysis cap and 5000 ms timeout; graph output defaults to 1536
  tokens after live tests showed truncation under the previous smaller allocation.
- Improved the analysis prompt to preserve original constraints when splitting questions.
- Verified configuration reload, valid structured analysis, single-node generation,
  multipart parallel generation plus fusion, and streaming with matching saved output.
  Final multipart and streaming traces both have status `ok` and estimator source `blend`;
  every provider call in those final checks completed normally.
- Detailed measurements and trace IDs are in [the activation record](ORCHESTRATION.md).
  No new API key, dependency, or `.env` secret was required. Phase 6 was later approved.

## Phase 6 completion record (2026-12-02)

- The user approved Phase 6 by asking to continue after Phase 5. Phase 7 still requires
  separate permission.
- Added bounded text/PDF/DOCX upload, durable MongoDB source and chunk persistence,
  leased ingestion jobs, restart recovery, progress counts, tenant-scoped document
  listing/deletion and a versioned admin RAG configuration. Existing provider keys and
  dependencies were reused. `.env`, `.env.example`, and the existing ignore rules did
  not need new entries. Jobs remain queued until embedding discovery is ready.
- Configured the current project's RAG setting to use the live-discovered Gemini
  embedding model and its observed 3072 dimensions. Created a queryable Atlas Vector
  Search index with tenant/document/readiness/model filters. The model is configured
  in MongoDB, not hardcoded in application code.
- Added a retrieval graph node, source excerpt prompt, returned chunk citations, and
  citation ID validation. Explicit document scope and required citations abstain when
  no evidence is available. Unknown citation IDs cause abstention when citations are
  required. Semantic claim entailment and calibrated confidence remain Phase 8.
- Verified live upload and completed job, vector search (score 0.851), and cited
  inference using the stored document. Deleted that temporary document and verified
  no visible document or chunks remained. Simulated an expired ingestion lease across
  two service instances; the second attempt completed all 3 chunks and temporary
  records were removed. These live calls used the configured Atlas and provider APIs.
- Final checks: 89 tests passed, 1 opt-in isolated-Atlas test skipped; Ruff lint and
  format and strict mypy passed. See [knowledge-base operation](KNOWLEDGE_BASE.md).

## Phase 7 completion record (2026-12-03)

- The user explicitly approved Phase 7. Phase 8 was subsequently approved separately.
- Added versioned MongoDB tool/media settings, bounded Tavily web retrieval with
  tenant-keyed cache, source URL citations, direct guarded calculator and symbolic
  routes, HTTPS-only public-IP-pinned fetch, and a Wikipedia summary route with a
  clearly labelled Tavily snippet fallback when Wikimedia blocks direct traffic.
- Added JSON tool requests and multipart PNG/JPEG/WebP plus WAV/MP3/FLAC/Ogg/WebM/M4A
  inference, including streaming. Media bytes are signature/size checked and never
  persisted. Groq transcription and Gemini image understanding are tracked as nodes;
  calculator/symbolic operations appear in the request graph. SymPy runs in a
  deadline-bound subprocess with restricted expression grammar, and symbolic roots
  are checked by substitution.
- Selected the live working Gemini `gemini-3.5-flash-lite` vision model and Groq
  `whisper-large-v3-turbo` speech model in MongoDB settings version 4. No model ID
  was hardcoded in application code. The existing Tavily, Gemini and Groq keys were
  used; no new environment variable or package was added. Existing `.gitignore`
  rules already cover the temporary files and virtual environment.
- Live checks: image question answered correctly with vision and generation nodes;
  CC0 spoken WAV was transcribed and answered with speech and generation nodes;
  Tavily produced web citations; public URL fetch succeeded while loopback was
  blocked; Wikipedia used a labelled search snippet because Wikimedia returned 403
  from this environment. A live calculator-backed inference recorded its tool node.
- Final checks: 98 tests passed, 1 opt-in isolated-Atlas test skipped; Ruff lint and
  formatting, strict mypy, offline configuration validation, and OpenAPI JSON plus
  multipart request-body inspection passed. See [tool and media operation](TOOLS_AND_MEDIA.md).

## Phase 8 completion record (2026-12-03)

- The user explicitly approved Phase 8. Phase 9 was subsequently approved separately.
- Independent-family model verification now runs for risk, citation and confidence
  policies, and opportunistically for ordinary text requests. Required verification
  abstains when no eligible family or budget remains. Answer tokens are withheld on
  required-verification SSE requests until the decision is complete.
- Added observed confidence signals with explicit nulls for unavailable measurements,
  a configurable cold-start logistic index labelled uncalibrated, and a read path for
  validated stored calibrators. Training and publishing a calibrator remain Phase 11.
- Grounding judges claims against retrieved excerpts and requires citations in the
  actual answer. Added a bounded cross-family alternative for low confidence plain
  text, versioned plan extensions, measured realized gain, and tenant-scoped,
  idempotent outcome history. Negative observed gains stop future retries after the
  configured sample count. Unobserved expected gains and costs stay null.
- Groq catalog owner and Gemini model identity establish family provenance. The
  verifier requests provider JSON mode only when the discovered capability supports
  it. The response attributes the answer to its generating model.
- Live provider discovery showed Groq and Gemini available, Mistral billing required,
  and OpenRouter available only as fallback. A full authenticated live request
  completed with a Groq answer, Gemini verification, a persisted trace, and an
  uncalibrated index of 0.9526. No new key, dependency, environment variable, or
  ignore-rule category was needed. See [confidence operation](CONFIDENCE.md).
- Final checks: 109 unit tests passed; Ruff lint and formatting and strict mypy
  passed for the application and live probe script.

## Phase 9 completion record (2026-12-04)

- The user explicitly approved Phase 9. Phase 10 was subsequently approved separately.
- Added tenant-scoped, persisted LinUCB arm observations and discounted window
  matrices. Only observed verifier, calibrated, provider failure, or user feedback
  labels produce rewards. The existing ranked prior remains in force until labels
  exist. Model eligibility and budget checks still run before learned ordering.
- Added `POST /v1/feedback` with owned-trace checks, one latest rating per API key
  and trace, tenant-aggregated ratings, and idempotent reward rebuilding. Outcome
  and feedback retention are configurable. No synthetic live rating was submitted.
- Added confidence-gated exact answer caching and calibrated-only semantic reuse
  by default. Cache hits record a graph node and source trace; risk, time-sensitive,
  document, tool, media, explicit-model, and confidence-constrained requests bypass
  reuse. Query embeddings reserve the request budget, and unknown price blocks an
  embedding under a cost ceiling.
- Added tenant-prefiltered query memory using measured latency/token difficulty
  from complete traces. Only enough unexpired, similar neighbors blend into query
  complexity. Truncated/degraded requests never enter memory.
- Created the two remaining Atlas Free vector indexes for answer cache and query
  memory. Live checks saw both become queryable, an exact cached second request,
  a persisted bandit answer arm, and `measured_tenant_neighbors` on a third queue
  paraphrase. A truncated live request was excluded from memory. See
  [learning operation](LEARNING.md).
- Final checks: 118 unit tests passed; Ruff lint and format checks, strict mypy,
  and offline configuration validation passed. No new secret, package, or ignore
  rule category was needed.

## Phase 10 completion record (2026-12-04)

- The user explicitly approved Phase 10. Phase 11 requires separate permission.
- Added sampled background shadow jobs for completed, comparable plain text
  inference. An administrator-tiered large primary model answers the same input;
  an independent-family model scores both answers in randomized order with a
  versioned rubric. The worker checks live model eligibility, reported quota,
  idle traffic and memory pressure before calls. Short-lived prompt-bearing jobs
  have a TTL, leases, and staged result persistence before input cleanup.
- Added seven authenticated, tenant-scoped analytics endpoints for overview,
  savings, models, bandit, calibration, pathways and timeseries. Reads are bounded
  and explicitly mark truncation, missing usage, missing prices, unlabelled
  confidence and insufficient paired samples. Savings use paired bootstrap 95%
  intervals and never claim a win when data is insufficient.
- Sourced current Groq and Google equivalent reference prices in administrator
  model metadata; model IDs and prices live in reviewed config, not routing code.
  Single-query Gemini embeddings use a separate provider token count, labelled
  in the trace. Actual free-tier charges remain unknown or zero by account, not
  equated with reference pricing.
- Live Atlas checks confirmed the short-lived job indexes, the Groq 120B large
  baseline, an independent Gemini judge, and persisted judged results. One
  truncated request was excluded; two real judged pairs were recorded, one with
  complete reference cost. A later contradictory judge verdict was excluded from
  quality statistics. The default 20-pair gate therefore returns null
  intervals with `insufficient_paired_samples`. See
  [shadow and analytics operation](SHADOW_AND_ANALYTICS.md).
- Final checks: 129 unit tests passed; Ruff lint/format, strict mypy, and
  offline configuration validation passed. No new credential, package or
  ignore-rule category was introduced.

## Phase 11 completion record (2026-12-05)

- Added runtime benchmark sources (inline, JSONL and public Hugging Face slices),
  fixed-versus-adaptive scoring, explicit judge provenance, paired bootstrap
  statistics, calibration retraining, trace replay, comparison, chaos controls,
  a bounded OpenAI text compatibility route and API-key usage metering.
- Benchmark results and labels persist in MongoDB. Small samples produce null
  confidence intervals. The OpenAI route documents its supported subset.
- This record describes implemented Phase 11 scope; the later audit in
  [IMPLEMENTATION_AUDIT.md](IMPLEMENTATION_AUDIT.md) lists broader spec gaps.

## Phase 12 progress record (2026-12-05)

- The user approved Phase 12 and requested a full specification/placeholder audit.
- Added a Render Blueprint, Python 3.12 pin, deployment guide, bounded live load
  check, and direct Langfuse OTLP/HTTP mirroring with a MongoDB retry outbox.
  The configured Langfuse endpoint accepted a live trace.
- Added PII detection with opt-in redaction; removed 17 unused docstring-only
  modules. Completed the missing `/v1/plan` dry-run endpoint and benchmark
  per-category measures plus persisted pause/resume controls.
- Three concurrent distinct live inference requests completed locally with
  116.86 MiB idle and 119.09 MiB sampled peak RSS on Windows/Python 3.12.
- Render deployment is pending because this workspace has no Git repository,
  remote or connected Render service. Other optional spec gaps are recorded in
  [IMPLEMENTATION_AUDIT.md](IMPLEMENTATION_AUDIT.md). Phase 12 is not marked
  complete until the deployment acceptance gate is met or the scope changes.
- After the user's follow-up approval, added tenant-filtered keyword plus vector
  retrieval with configurable reciprocal-rank fusion. An ordinary MongoDB text
  index preserves the Atlas Free three-Search-index budget. Added screening for
  common instructions in KB/web excerpts and moved source data out of the system
  message. Removed the unused Cohere setting from code, template, guide and local
  `.env`; no key value was printed. Narrowed Gemini text discovery to Gemini/Gemma
  families after live catalog inspection found music/image models passing a broad
  name rule. Live Atlas confirmed the keyword index exists; there are currently
  no ready KB documents to measure a ranked live hybrid result.
