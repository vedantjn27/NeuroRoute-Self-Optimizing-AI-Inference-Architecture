# Learning, feedback, cache, and query memory

Phase 9 uses measured inference traces and tenant scoped MongoDB data. No new key,
environment variable, model ID, or dependency is required. `numpy` was already in
the locked requirements.

## Model selection and delayed rewards

LinUCB considers only models that passed the live registry, policy, quota, and
budget filters. An arm includes tenant, provider, model, node type, output limit,
and temperature. The context vector includes observed query features, modality,
hashed risk domain slots, reported quota fraction when available, and mode weights.
Unknown uncertainty or quota has a separate missing indicator. A cold arm keeps
the existing ranked prior until labelled outcomes exist; learned choices and their
scores appear in plan decisions.

Successful answer nodes receive a quality label only from an independent verifier
or a validated calibrator. Provider failures receive a measured zero-quality
failure label. Other successful nodes remain unlabelled. Reward subtracts the
configured mode cost and latency weights using scales computed from observed arm
windows; unknown cost is omitted and never treated as zero. Recent observations
receive more weight through configurable discounting. Matrices, observation counts,
and source counts persist in `bandit_state`. Raw pulls persist idempotently in
`outcomes`; state is rebuilt from the bounded window after a new label, so a
delayed rating replaces a reward without adding a second pull.

`POST /v1/feedback` accepts an owned completed trace, `rating: "up" | "down"`,
and an optional comment. One latest rating is stored per API key and trace.
Ratings for the same tenant and trace are averaged before the answer arm is updated.
The endpoint returns `reward_applied=false` when no eligible answer arm exists.
Feedback and outcomes expire after the configurable outcome retention period.

## Answer cache

Cache lookup requires a plain stable text query, no risk or time-sensitive flag,
no retrieval requirement, media, tool, document scope, citation requirement,
explicit model selection, confidence threshold, or offline device policy. The
tenant and a hash of the complete resolved policy, orchestration settings version,
and temperature must match. The stored answer must have independent verifier
agreement and a score above `cache_confidence_min`.

An exact normalized query may reuse a verified but uncalibrated answer. A semantic
hit additionally needs an actual Atlas vector score above `cache_similarity_min`,
matching numeric tokens, and a validated calibrated score by default. Until Phase
11 trains a calibrator, semantic reuse is therefore dormant while exact reuse
works. Cache hits have a `cache_lookup` graph node, source trace ID, and `cached`
status. The query estimator still runs before the lookup so its risk/retrieval
signals cannot be bypassed. A hit skips answer generation and independent
reverification. Cache and query memory entries use the configured cache retention.

Query embeddings reserve request token, latency, and known reference cost budget
before calling the embedding provider. If a cost ceiling is set and the reference
price is unknown, embedding is skipped. Missing indexes, quota, or embedding service
do not turn into synthetic hits; normal inference continues.

## Query memory

Completed, noncached, nonpartial successful requests store the query embedding and
an `observed_difficulty` computed from actual latency and, when reported, token
usage relative to that request's budget. No answer text is stored in query memory.
Atlas vector search prefilters the tenant and embedding model. Only unexpired
neighbors above the configured similarity threshold contribute. Once the minimum
neighbor count is met, similarity-weighted measured difficulty is blended with
the rule/LLM complexity estimate. The trace records source weights and neighbor
count. Degraded and truncated requests never become difficulty examples.

## Atlas indexes and validation

The configured embedding dimensions drive two Atlas Vector Search indexes:
`cache_vec` on `semantic_cache` and `query_memory_vec` on `query_memory`. Both index
the tenant and embedding model as filter fields; the cache also indexes policy hash.
Creation is idempotent, and an index dimension mismatch disables vector use until
the administrator rebuilds it. An index still building is checked again by the
maintenance loop. [MongoDB documents a three Search/Vector index limit on Free
clusters](https://www.mongodb.com/docs/vector-search/deployment/compatibility-limitations/);
the existing KB index and these two learning indexes use those three slots.

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit -q
.\.venv\Scripts\python.exe -m ruff check app scripts tests
.\.venv\Scripts\python.exe -m mypy app scripts/verify_confidence.py --strict
```

The optional live probe persists a real administrator-tenant trace and prints no
answer or credentials:

```powershell
.\.venv\Scripts\python.exe -m scripts.verify_confidence --full --learning --question "Explain a queue data structure in one sentence."
```

The Phase 9 live checks observed both indexes become queryable, an exact cache hit
on a repeated verified query, one persisted bandit answer arm, and kNN activation
after two complete same tenant queue queries. A truncated request was excluded
from query memory as designed.
