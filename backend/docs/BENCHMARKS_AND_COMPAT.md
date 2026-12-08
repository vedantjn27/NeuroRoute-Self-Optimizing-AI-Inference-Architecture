# Phase 11: benchmark, calibration, replay, and compatibility

All routes require a bearer API key. Administrative routes require an administrator key.
No additional provider keys or Python packages are needed for this phase.

## Benchmarks

`POST /v1/benchmarks` accepts either `items` or `huggingface`, plus one or more
policy `modes` and a `judge_strategy` (`auto`, `ground_truth`, `independent`).
Inline items contain `text`, optional `expected`, and optional `category`.
`ground_truth` requires `expected` for every item. `auto` uses ground truth when
available and a randomized, cross-family judge otherwise. `independent` always
uses the judge. If no independent judge or large live baseline is available, an
item is marked unjudged rather than assigned an invented quality score.

Hugging Face sources require a public `dataset`, `config`, `split`, `offset`,
`count`, and explicit `text_column`. `expected_column` and `category_column`
are optional. The importer uses the official
[Dataset Viewer rows API](https://huggingface.co/docs/dataset-viewer/en/rows)
in pages of at most 100, rejects truncated mapped cells, and enforces a response
size bound. Private or gated datasets are not imported. `POST /v1/benchmarks/upload`
accepts a bounded JSONL file with the same item schema.

Submission returns a run ID. `GET /v1/benchmarks` lists tenant runs;
`GET /v1/benchmarks/{run_id}` returns progress, paginated item outcomes,
per-category quality and paired latency, token and equivalent-cost measures.
`POST /v1/benchmarks/{run_id}/pause` and `/resume` persist run state. A call
already in flight may finish after pause, but its result will not be committed;
the queued item is retried on resume. Completed runs cannot be resumed.
Paired 95% confidence intervals remain null below the configured minimum
sample count. Costs use sourced reference prices and are not billed spend.
The benchmark worker pauses under memory pressure and resumes item by item
from MongoDB leases after a restart. Benchmark calls consume live provider quota.

## Calibration

`POST /v1/admin/calibration/retrain` queues a job; poll `/v1/jobs/{job_id}`.
Training uses only completed, non-chaos traces with observed confidence signals
and explicit thumbs-up/down feedback. It holds out the latest 20% for validation,
requires the configured minimum sample count and label balance, and publishes
a version only if measured ECE is within the configured limit. Otherwise the
job reports why no version was published. The prior remains explicitly
uncalibrated until a validated version exists.

## Replay, compare, and OpenAI clients

`POST /v1/traces/{trace_id}/replay` accepts an optional `policy` and reruns the
saved text request under the caller's tenant. Full text replay inputs are kept
in a separate collection with the same retention as traces. Older traces and
media requests have no replay input and return `409 replay_unavailable`.

`POST /v1/compare` accepts `text`, optional `policy`, and optional `temperature`.
It runs adaptive inference plus a large live baseline, then seeks an independent
cross-family judge. The comparison is guarded by memory and quota checks.
Provider allow/deny lists, offline mode, and cost caps are rejected because the
extra baseline and judge calls cannot satisfy those restrictions.

`POST /v1/chat/completions` accepts the `neuroroute-auto` virtual model and
plain-text `system`, `developer`, `user`, and `assistant` messages. It returns
the standard chat completion envelope plus a `neuroroute` trace/cost extension.
The optional policy is supplied through `extra_body={"neuroroute_policy": {...}}`
in an OpenAI client. This is a bounded text-only subset: multipart content,
tools, and streaming are not accepted. Conversation roles are serialized into
the inference text; clients needing stronger role separation should use
`/v1/infer` and the provider-specific APIs.

## Administration

`POST /v1/admin/chaos` takes a configured provider, `mode` (`open`, `latency`,
`off`), and a duration of at most 30 minutes. Latency mode also takes
`latency_ms`. `GET /v1/admin/chaos` shows active simulations. Traces captured
while any simulation is active carry `chaos=true`; default analytics and
learning updates exclude them. `POST /v1/admin/cache/clear` clears a named
cache scope. `GET /v1/admin/storage` reports MongoDB database usage.
`GET /v1/admin/api-keys/{key_id}/usage?days=30` reports per-key measured token
and equivalent-cost totals, with sample coverage and retention limits.
