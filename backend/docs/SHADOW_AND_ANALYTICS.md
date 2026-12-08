# Shadow evaluation and analytics

Phase 10 evaluates a small sample of completed, plain text requests in the
background. It sends the same input to one enabled, live model whose
administrator assigned tier is `large`, then asks a model from a different
family than **both** generators to score the two answers. The answer order is
randomized. Invalid or internally contradictory judge verdicts are recorded as
unjudged and excluded from savings. No model ID or answer is embedded in
application code.

The default sample rate is 1%. Requests with media, documents, tools, retrieval,
explicit model selection, risk or time sensitivity are excluded because a
single model answer would not be a comparable baseline. Requests with explicit
provider restrictions, cost ceilings, or confidence requirements are also
excluded so background calls do not exceed the request's constraints. The baseline's live
eligibility and quota are checked before the call; a low reported quota fraction
pauses the job. Jobs also wait for an idle request queue and available memory.
An independent judge is mandatory for quality data. If none is available,
the job waits until its retention period ends; no fabricated verdict is stored.
The job record temporarily holds the full question and adaptive answer. It has
a 24 hour default TTL, clears both fields after completion, and is never
returned by a public endpoint. The completed trace stores scores, model
provenance, token use, equivalent reference cost, latency, and judge overhead,
but no second copy of either answer.

Set a model tier through the existing administrator model PATCH endpoint after
reviewing live discovery. Without an eligible `large` tier, no shadow job is
queued. The orchestration settings API controls sampling, quota reserve,
timeouts, judge rubric, and the minimum sample size. The runtime settings API
controls the temporary job retention period. The default 60 second execution
timeout is below the 90 second job lease. A single worker leases jobs from
MongoDB so an application restart can resume queued work.
Completed judge results are staged in the short-lived job before updating the
trace, so a database interruption can retry persistence without repeating the
provider calls.

The live administrator catalog currently marks Groq `openai/gpt-oss-120b` as
`large`. The judge selector prefers another family's model with successful
recorded calls; a live check used Gemini `gemini-3.5-flash-lite`. The reviewed
reference prices in `config/reference_prices.yaml` come from the current
[Groq model table](https://console.groq.com/docs/models) and
[Google pricing table](https://aistudio.google.com/docs/pricing). They are
equivalent paid-tier prices for comparison, even when actual use is free.
Single-query Gemini embeddings use the provider's separate `countTokens` call
because `batchEmbedContents` does not report usage. The trace labels this as
`provider_count_tokens`; a failed or unavailable count leaves usage and cost
unknown. Larger ingestion batches are not counted by this path.

## Analytics API

All routes require a bearer key and scope data to its tenant. `days` defaults
to 30 and is limited to 1–90. Reads cap at `analytics_sample_cap` most recent
completed traces (default 5,000) and include `sample_truncated` when older
records were omitted.

| Route | Data |
|---|---|
| `GET /v1/analytics/overview` | Request/status totals, measured latency, token and reference cost coverage, escalation and cache rates |
| `GET /v1/analytics/savings` | Judged paired quality, equivalent cost, latency and token differences with bootstrap 95% intervals; job status counts |
| `GET /v1/analytics/models` | Tenant trace model call share, latency percentiles, errors and measured tokens |
| `GET /v1/analytics/bandit` | Tenant arm pulls, observed quality, feedback labels and recorded exploration share |
| `GET /v1/analytics/calibration` | Confidence bins and ECE using explicit tenant feedback as labels |
| `GET /v1/analytics/pathways` | Frequencies of canonical plan dependency shapes |
| `GET /v1/analytics/timeseries?metric=requests&interval=day` | UTC hourly or daily measured series |

Savings intervals require `shadow_min_pairs` judged pairs per metric (default
20; percentile bootstrap uses 500 resamples). Cost or token pairs with missing measurements are excluded from those
metrics and report their smaller sample count. A null mean and interval mean
there is insufficient data; an interval crossing zero is reported rather than
called a saving. Cost is **equivalent reference pricing**, never billed spend.
Adaptive latency is end to end while baseline latency is its model call, and
judge overhead is shown separately from the paired savings. A model judge is
an operational quality signal, not ground truth. Phase 11's benchmark harness
will add scored datasets and calibration retraining.

Provider quota is account scoped, so `/models` does not attribute its consumption
to a tenant. Feedback is the only source for the calibration reliability bins;
an uncalibrated confidence score is still labelled as such in its trace.
