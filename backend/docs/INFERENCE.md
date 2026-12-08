# Phase 4: single-node inference and traces

Phase 5 now extends this baseline: provider/model selection and policy are optional,
streaming is supported, and routing uses validated graphs. See the current
[orchestration contract](ORCHESTRATION.md), which supersedes the Phase 4 restrictions below.

Run the backend using the command in [the setup guide](../README.md). The API is
documented at `/docs`. All routes below require a bearer API key.

## Request

`POST /v1/infer` accepts JSON:

```json
{
  "text": "Explain how an API circuit breaker works.",
  "provider": "groq",
  "model_id": "openai/gpt-oss-120b",
  "policy": {
    "max_tokens": 256,
    "max_latency_ms": 30000
  },
  "stream": false
}
```

The model above is an example verified on 2026-12-02, not a routing default. Select
current model IDs from `/v1/models`. Optional `temperature` is passed to the provider;
omitting it uses the provider default. Invalid provider-specific values can still be
rejected upstream. Request model/provider selection is explicit in Phase 4.

`max_tokens` bounds output, not input plus output. `max_latency_ms` bounds registry
execution (including its quota persistence and provider call), excluding initial/final
trace writes. Transport timeouts can expire sooner. Neither value is a guarantee of
end-to-end response latency or upstream billing cancellation.

Server ceilings are configurable in `.env` / `.env.example`:

- `INFERENCE_MAX_OUTPUT_TOKENS=4096`
- `INFERENCE_MAX_LATENCY_MS=60000`
- `TRACE_PREVIEW_CHARACTERS=500`

Exceeding a ceiling returns 422. Existing body size, admission and per-key rate limits
also apply. Unknown fields, image/audio input, and future policy controls are rejected
rather than silently ignored. Automatic routing, streaming and graph planning start in
Phase 5; document IDs and RAG are supported in Phase 6; Phase 7 adds multipart audio
and image input plus guarded tool requests. See [tools and media](TOOLS_AND_MEDIA.md).

Mistral remains billing-blocked. OpenRouter cannot be selected directly as a primary;
the existing registry enforces its fallback-only restriction. This phase makes one
generation attempt and returns an honest failure; it does not choose replacement models.

## Response and accounting

Success returns `trace_id`, `status`, `answer`, `provider`, `model_id`, `citations`,
`confidence` and `totals`. `X-Trace-ID` matches the inference trace. A truncated or
empty answer has `status: degraded`. Confidence is explicitly unevaluated with
`score: null` and `calibrated: false`; citations are empty unless retrieval supplies
valid cited chunks.

Tokens come from the provider; missing usage stays null. The node records provider
latency, finish reason and observed quota headers. Token quota consumption is recorded
only from reported usage. Request-quota units remain unknown; local reservations are
maintained separately by the provider registry and are not reported as measured usage.

Equivalent reference cost is computed as:

`(tokens_in × price_in_per_mtok + tokens_out × price_out_per_mtok) / 1,000,000`

Both prices and their source must be present in the model registry. Use the existing
administrator `PATCH /v1/models/{id}` API to configure sourced prices. The node stores
the price snapshot used for the calculation, so later price edits do not rewrite history.
Missing data produces `cost_usd_eq: null` with `reference_price_unknown` or
`usage_unreported`. An explicitly sourced zero price produces zero. `actual_billed_usd`
is always null because we do not have billing evidence. The label is **Equivalent cost
(reference pricing)**; this is not an invoice or a promise that a request was free.

Trace `totals.latency_ms` measures inference work including the initial trace write,
but excludes final persistence and HTTP delivery. Node latency includes registry work;
`provider_latency_ms` isolates adapter timing. Neither is a benchmark or an SLA.

## Durability, errors and isolation

An initial `running` trace is saved before contacting any provider. Final persistence
must succeed before returning an answer. Provider failures return sanitized 503 errors;
the execution deadline returns 504. These use the existing error envelope and trace ID.
Failed and cancelled calls retain unknown usage if the provider did not report it.

Only a bounded input preview and node output preview are stored. The final answer is
stored in full. Raw provider errors, authorization headers and API keys are not stored.
Trace content can contain user data and follows the configured trace TTL.

`GET /v1/traces?offset=0&limit=50&status=ok` returns tenant-scoped inference summaries
with `next_offset`. Status is optional. `GET /v1/traces/{trace_id}` returns the owned
trace, including final output. Another tenant's ID returns 404, including for admin
keys. List responses exclude input, output and node content. HTTP audit records are
excluded from inference history. Offset pagination is not a transactional snapshot.

No database can record a final result while unreachable. A failed final write returns
503; a process crash or database outage may leave a `running` trace whose final outcome
is unknown. The service does not invent completion or automatically replay such calls.

## Validation

From `backend/`, the following command makes one real provider request, writes a real
trace, reads it back through HTTP, checks the response matches, and checks authentication:

```powershell
.\.venv\Scripts\python.exe -m scripts.verify_inference --provider groq --model openai/gpt-oss-120b --max-tokens 64
```

The model and token limit are explicit arguments. No keys or answer text are printed.
The local server shuts down after verification; the real trace remains until its TTL.

Observed on 2026-12-02 (Asia/Calcutta): HTTP 200, trace status `ok`, 77 input and 29
output tokens, 547.65 ms recorded inference latency, matching MongoDB trace readback,
and HTTP 401 for unauthenticated access. Cost was correctly unknown because the selected
model had no sourced reference price. Process RSS was 88,395,776 bytes (84.30 MiB) on
Windows; this is not a Render/Linux load measurement.
