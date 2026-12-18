# Phase 5: routing, graphs and streaming

Phase 5 adds automatic text routing, optional structured request analysis, request-built
LangGraph DAGs, bounded retries/fallback, budgets and SSE. The provider registry and
MongoDB traces remain the sources of measured observations. Phase 6 subsequently added
RAG, and Phase 7 added image and audio workflows.

## Calling the API

`POST /v1/plan` accepts the same JSON or multipart input as inference and returns a
dry-run graph plus estimated generation tokens and equivalent reference cost. It makes
no provider or retrieval calls and writes no trace. Retrieval, media processing,
verification and escalation remain pending runtime evidence, so the preview may differ
from the executed plan. The response labels those exclusions explicitly.

`POST /v1/infer` accepts a text request with optional policy. Omitting both `provider`
and `model_id` enables automatic selection; providing both pins the model. A pinned
request can retry that model but cannot silently switch to another one.

Realtime mode is a configured single text-model call to Groq GPT-OSS 20B. It skips
NeuroRoute analysis, retrieval, caching, planning, verification, and fallback. The
dry-run preview shows that single call without contacting the provider. It rejects
image, audio, document, tool, citation, and confidence-gated requests; use another
mode for those workflows. Realtime records the provider response and a single-call
trace, but reports no independently measured confidence. Its provider and model are
versioned orchestration settings (`realtime_direct_provider` and
`realtime_direct_model`), and the configured model must be eligible at call time.

```json
{
  "text": "Explain how a circuit breaker handles an unavailable API.",
  "policy": {
    "mode": "balanced",
    "max_tokens": 512,
    "max_total_tokens": 16384,
    "max_latency_ms": 30000
  }
}
```

`max_tokens` caps graph output allocation, split between branches/fusion for multipart
plans. Analysis calls and retries also consume the separate `max_total_tokens` budget.
The latter reserves estimated input plus capped output for every attempt, then replaces
the estimate with provider usage when reported. Failed calls with unknown usage retain
their reservations. Estimates are not exact tokenizers or billing guarantees.

Other supported policy fields: `allow_providers`, `deny_providers`, `max_cost_usd_eq`,
`min_confidence`, `require_citations`, and `device_profile` (battery percentage, network,
thermal state, declared local model names). All may be omitted. An empty allowlist allows
no providers. Deny rules take precedence. Cost bounds exclude unknown-priced models;
missing prices never become zero. Server input/output/deadline ceilings still apply.

Offline requests make no model call and return structured abstention plus `edge_advice`.
We cannot verify local hardware or execute a local model, so `can_run_local` stays null.
Poor network, low battery, hot thermal state, and eco mode avoid multipart plans.
Requests requiring citations or time-sensitive retrieval use Phase 6 knowledge-base
retrieval and abstain when no evidence is available. Detected
risk domains or a positive minimum-confidence requirement abstain until independent
verification is available. The rule-based risk detector is a heuristic, not a complete
safety classifier. No confidence or verification result is fabricated.

## Selection and graph construction

Eligible candidates must satisfy policy, discovered text capability, catalog freshness,
quota, breaker, estimated context, and first-call budget constraints. Ranking combines
sourced price, measured latency and observed request failures using configurable mode
weights. Cold models use labelled latency priors; unknown price/reliability get conservative
penalties. This is not a learned bandit. In accuracy mode, transport reliability is only a
proxy: it is not evidence of answer correctness. Family/quality evaluation arrives later.
For automatic generation, `preferred_primary_provider` defaults to `groq`: the first
eligible Groq model is attempted before other providers, while mode weights rank models
within that provider. An explicit model choice or provider allow/deny policy still takes
precedence. If Groq has no eligible model, another eligible primary provider can lead.
The learned ranker preserves this provider preference when it reorders candidates.

The planner builds a direct generation graph, an abstention graph, or parallel independent
generation branches joined by a fusion node. The multipart graph requires schema-validated
LLM analysis indicating independent subquestions; numbered text alone does not establish
independence. Graph validation checks dependency existence, cycles, reachability, node
limits, live capabilities, policy and estimated first-attempt budgets. Repair recomputes
live assignments and simplifies to one generation node; an unrepairable plan abstains.

Execution compiles a `StateGraph` per request, with a separate reducer for parallel outputs
and a join that waits for all dependencies. Concurrency is bounded. Nodes recheck quotas
at execution time. Atomic reservations prevent parallel nodes from claiming the same
remaining request budget. Global/per-node deadlines are enforced; completed branch output
or an incomplete final answer can be returned as explicitly partial when the budget expires.

OpenRouter is ordered after eligible primary providers and used only after they fail.
Provider exclusions remain in force during reassignment. Transient 408/429/5xx and transport failures allow bounded retries or reassignment;
other failures terminate the node. Each attempt is accounted and traced. No fallback occurs
after final-answer text has started, so responses from different models are never spliced.

## Estimator and settings

Rules compute length-based complexity, code/math cues, question/numbered-item counts,
time-sensitive terms and risk terms. Unavailable language/entity extraction stays null.
The optional LLM estimator returns a validated schema, with one schema retry and a timeout.
Failure falls back to rules. The blend records weights, source disagreement and reasons.
Disagreement is not calibrated confidence. kNN contributes zero with an explicit reason
because learned query memory belongs to Phase 9. The optional LLM meta-planner remains
an unimplemented extension; supported composition uses real features and registry state.

`GET /v1/admin/orchestration/settings` returns `{version, value}`. To change settings,
send `PUT` to the same path with the current version and the complete validated value;
a stale version returns 409. Startup seeds missing settings from `config/defaults.yaml`
without replacing administrator changes. Each request snapshots its settings version.

The fresh-database seed leaves the LLM estimator disabled. The current project's MongoDB
configuration now enables it (see the activation record below). To enable it in another
database, configure `estimator_enabled`,
`estimator_provider`, and `estimator_model` using a current eligible primary model.
No model ID is hardcoded. Estimator/fusion instructions, ranking weights, heuristics,
prior latency, attempts/backoff, output limits, event limits and parallelism are editable.
Server ceilings are in `.env.example`/`.env`, including `INFERENCE_MAX_TOTAL_TOKENS`
and `INFERENCE_MAX_INPUT_CHARACTERS`.

## Streaming and cancellation

Use `POST /v1/infer/stream`, or `POST /v1/infer` with `"stream": true`. Authenticate
with the same bearer header. Browser clients should use streaming `fetch`; native
`EventSource` does not support this POST body and bearer-header contract.

Events include `plan_created`, `node_started`, `token`, `fallback`, `node_finished`,
`done`, and `error`. Only the final answer streams token text; intermediate branch output
remains request-local with bounded previews in traces. Confidence/escalation events will
be added with those phases; they are not simulated. Events have per-trace sequence IDs
and persist before delivery. The final trace persists before `done`.

SSE starts with HTTP 200; errors after headers are reported as `error` events, not a new
HTTP status. Do not treat the initial 200 as successful inference. A stream is successful
only on `done`; partial text followed by an error is incomplete.

Per-request queues, chunk sizes, event counts and output sizes are bounded. Slow clients
apply backpressure; send timeouts disconnect them. A disconnect cancels graph work,
closes the upstream stream, settles conservative usage, and persists a cancelled trace.
Cleanup is shielded from the SSE cancellation scope, not from database operation timeouts.
Cancellation cannot undo provider work or guarantee a billing refund. An unreachable DB
or killed process can still leave an indeterminate `running` trace.

Read persisted events with `GET /v1/traces/{id}/events?after=0&limit=50`. Event reads are
tenant-scoped, including for admins, and share trace retention. Reading history does not
resume an interrupted generation. `event_count_at_finalize` excludes the later terminal
event. Intermediate analysis/branch previews are bounded; only final output is kept whole.

## Validation and limits

```powershell
.\.venv\Scripts\python.exe -m scripts.verify_orchestration --concurrency 3
```

This explicitly makes live calls, writes real traces and checks automatic routing, SSE,
event persistence, disconnect cancellation, offline abstention and sampled process RSS.
It never prints keys or model answers. On 2026-12-02, all checks passed with three concurrent
Groq generations; each reported 77 input tokens, with 26/52/44 output tokens. Recorded
inference latency was 821–903 ms. Peak and post-request Windows RSS were 121,966,592 bytes
(116.32 MiB), below the local 400 MiB peak / 250 MiB post-request gates. This is a small
local smoke check, not a Render/Linux capacity test or a production SLA.

Parallel fusion, estimator failure, provider fallback, isolation and budget failure are
covered using isolated test fixtures. Live verification used the default rules-only
estimator and selected Groq; it does not prove every catalog model works or that live
OpenRouter fallback or multipart LLM analysis was tested.

### Analysis activation verified on 2026-12-02

At the user's request, the estimator was enabled through the authenticated, versioned
admin API using the existing Groq credential. Current MongoDB orchestration version **4**:

- `estimator_enabled: true`
- `estimator_provider: groq`
- `estimator_model: openai/gpt-oss-20b`
- `estimator_max_tokens: 1024`
- `estimator_timeout_ms: 5000`
- `default_max_tokens: 1536` (graph output allocation; the total-token ceiling is unchanged)

These are runtime settings, not model IDs embedded in application code or new secrets in
`.env`. A separate application instance successfully reloaded the enabled configuration.
Using the same MongoDB database after deployment preserves the settings; a fresh database
still needs configuration. Model analysis consumes the existing account's quota.

Direct schema probes succeeded for simple and multipart questions. End-to-end testing
then exposed lost brevity constraints in the generated subquestions; the configured and
seed estimator prompts now instruct it to preserve relevant context, output format,
brevity and constraints. The graph output budget was increased from 512 to 1536 to give
parallel branches and fusion adequate room. Smaller user-supplied budgets may still
produce honestly marked partial/degraded answers.

Final live authenticated API results:

- Multipart trace `95dea1bb168442fc82f7086f641bc1c3`: HTTP 200, status `ok`,
  `estimator_source: blend`, two generation branches plus fusion. All four calls
  (analysis included) finished with `stop`. Analysis used 477 output tokens and took
  958.55 ms including executor/event overhead. Full HTTP request took 3177.04 ms.
- Streaming trace `fb4ae6881b814c4694361a19ae91dfe5`: HTTP 200, status `ok`,
  `estimator_source: blend`; collected tokens matched the completed answer in the trace.
  Analysis used 411 output tokens and took 1078.46 ms including executor/event overhead.
  Full streamed HTTP request took 2951.03 ms.

This supersedes the earlier rules-only live verification limitation for analysis and
multipart fusion. Later one-off OpenRouter adapter probes succeeded on 8 December 2026;
the fallback-only restriction remains in force. Rules-only fallback remains
available when analysis is unavailable or fails validation; offline/policy restrictions
continue to apply before model calls.

Implementation references: [LangGraph graph API](https://github.com/langchain-ai/docs/blob/main/src/oss/langgraph/graph-api.mdx)
and [join semantics](https://reference.langchain.com/python/langgraph/graph/state/StateGraph/add_edge).
