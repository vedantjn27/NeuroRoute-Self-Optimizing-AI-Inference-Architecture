# Providers and registry

Phase 3 implements Groq, Gemini, Mistral and optional OpenRouter using the shared HTTP
client. No provider SDK, local model or new dependency was added. Cerebras is excluded.
MongoDB stores discovery, admin overrides, measured request outcomes, quota reservations
and circuit-breaker state. Credentials remain in the environment.

## API

All these routes require a bearer API key. Mutations require an administrator.

| Route | Behavior |
|---|---|
| `GET /v1/providers/health` | Discovery freshness, provider/model circuit state, measured latency, quota observations and reasons for unavailable data |
| `GET /v1/models?offset=0&limit=50` | Paginated discovered models, capabilities, reference prices and admin overrides |
| `GET /v1/models/{id}` | Inspect one registered model |
| `PATCH /v1/models/{id}` | Enable/disable, capability, family, tier, reference price and RPM/TPM/RPD overrides |
| `POST /v1/admin/models/refresh` | Refresh configured providers and persist discovery |
| `GET /v1/admin/providers/settings` | Versioned discovery and resilience policy |
| `PUT /v1/admin/providers/settings` | Replace policy using `{version, value}`; stale versions return 409 |
| `POST /v1/admin/providers/{name}/reset` | Clear circuit/billing block after an operator resolves the cause; quota reservations remain intact |

The existing `/v1/admin/settings` continues to manage runtime settings. Provider settings
are a separate MongoDB settings document. Defaults are in `config/defaults.yaml`.
Provider URLs and HTTP/Mongo connection budgets are environment configuration.

## Discovery and honesty

Discovery runs after database initialization and periodically thereafter. `/health` does
not wait for it. `/ready` requires MongoDB and an eligible text model from a provider
whose authenticated catalog is fresh. Readiness does not promise that every model has
generation quota. The Phase 4 inference endpoint is described in [the inference guide](INFERENCE.md).

The health response explicitly identifies its discovery basis. Generation results are
separate measured samples. A successful catalog call is not counted as successful inference.
Missing quota limits, reference prices, usage and family/tier labels remain unknown.
An administrator can supply sourced prices and model metadata; refresh preserves overrides.
Model 404s disable availability until explicitly re-enabled by an administrator.

Groq's sparse catalog requires configurable name/owner heuristics. Gemini's generation
method includes speech and image output models, so configurable positive text-family
terms and media exclusions restrict automatic text eligibility. These rules are marked
as inferred metadata. Unknown families require an explicit capability override. Mistral
and OpenRouter use advertised capabilities when supplied. Model IDs are discovered data.

## Quotas, circuits and fallback

Provider and model quota reservations are made before calls and persisted. Actual token
usage replaces an estimate only when reported. Unknown usage keeps a conservative
reservation and is counted separately from measured tokens. Minute windows are bounded;
daily accounting uses conservative hourly buckets covering the trailing day. Limits can
be set per model or under `provider_limits` in provider settings.

Rate-limit headers are retained without authentication headers. Reported remaining quota
expires with the provider's reset horizon; absent/expired values are null with a reason.
Forecasts require observed request timing and a reported remaining allowance. They are
estimates, not guarantees. The pre-call character/token estimate is configurable and is
never returned as measured usage.

Circuit breakers allow one half-open probe. Backoff, failures, quota observations and
bounded latency history survive restarts. A 402 marks the provider billing-blocked and
does not automatically retry generation. Discovery still lists its models for inspection.

OpenRouter is fallback-only. Primary providers are attempted first; the registry rejects
direct generation and permits routed calls only after eligible primary providers fail.
Only discovered free variants with explicit zero catalog prices pass its adapter guard.
Requests impose zero prompt/completion price limits and disable OpenRouter's own provider
fallback. Streaming fallback is allowed only before any chunk has been delivered;
partial answers are never spliced.

## Verification

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m scripts.verify_providers
.\.venv\Scripts\python.exe -m scripts.verify_providers --generate --provider gemini --model gemini-3.1-flash-lite
.\.venv\Scripts\python.exe -m scripts.verify_foundation
```

Discovery makes no generation calls. `--generate` opts into a tiny primary-provider
probe and requires an explicit provider and model; catalog order does not establish free
access. It consumes account quota. Keys and answer text are not printed. OpenRouter
generation is deliberately excluded from this probe command.

Observed on 2026-12-02 (Asia/Calcutta): 138 registered models across four catalogs;
11 OpenRouter variants passed the free-model filter. Groq generated successfully with
77 input and 32 output tokens reported. The initial Gemini quota failures were model-specific,
not evidence of account-wide unavailability. A targeted recheck of `gemini-3.1-flash-lite`
returned HTTP 200 with output. Google lists free-tier input/output for this model in its
[pricing documentation](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite);
paid-tier rates also exist, so successful inference alone does not prove account billing tier.
The NeuroRoute adapter recheck succeeded with 7 input and 9 output tokens, after one
transient HTTP 503 and a manual retry. Its measured health was persisted by the registry.
`gemini-2.5-flash` and `gemini-2.5-flash-lite` returned 404 despite catalog listings.
`gemma-4-31b-it` timed out; its availability remains unverified, although Gemma 4 is
listed as free in Google's pricing table.

Mistral `mistral-small-latest`, `ministral-3b-latest`, and the subsequently requested
`mistral-medium-latest` all returned HTTP 402,
code 2314 (subscription required). Current [Mistral documentation](https://docs.mistral.ai/admin/billing-usage/usage-limits/)
says Free mode includes no API usage. The billing block therefore remains appropriate
for this account; changing the text model does not resolve it. No subscription was enabled.
OpenRouter key authentication and catalog discovery succeeded. On 8 December 2026,
one-off adapter probes succeeded for three discovered free text models. A fourth
returned no answer text; runtime availability still depends on the selected model.

The full local HTTP smoke check returned 200 from `/health`, `/ready`, `/v1/models` and
authenticated provider health; unauthenticated admin access returned 401. Measured
Windows process RSS was 83.86 MiB. This is not a Render/Linux load measurement.

## Official references checked during implementation

- [Groq compatibility](https://console.groq.com/docs/openai) and [rate limits](https://console.groq.com/docs/rate-limits)
- [Gemini model discovery](https://ai.google.dev/api/models), [generation](https://ai.google.dev/api/generate-content) and [embeddings](https://ai.google.dev/api/embeddings)
- [Mistral model capabilities](https://docs.mistral.ai/api/endpoint/models)
- [OpenRouter models](https://openrouter.ai/docs/api-reference/models/get-models) and [limits](https://openrouter.ai/docs/api-reference/limits)

The adapters expose embeddings and Groq transcription for later RAG/multimodal phases;
those modalities have fixture-level support, not a claim of completed live RAG or audio tests.
