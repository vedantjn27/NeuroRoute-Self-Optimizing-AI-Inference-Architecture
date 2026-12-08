# Confidence, verification, and escalation

Phase 8 adds independent model judgment to text inference. No new secret or environment
variable is needed. Model selection uses the live registry and the request's provider
policy; model IDs are not embedded in the implementation.

## Response contract

`confidence.raw_signals` always contains every defined signal. Unobserved signals are
`null`, not zero. The current execution path observes `verifier_agreement` and, when
retrieved excerpts and judge claims exist, `grounding`. Self consistency, tool
verification, log probability confidence, cross model agreement, and self rating
remain `null` unless a future execution path actually measures them. A model's
statement alone never creates a tool or log probability observation.

`confidence.score` is a logistic index over the available signals. The configurable
cold start bias and weights come from versioned orchestration settings. Until a
validated outcome trained calibrator exists, `calibrated` is `false`, `reason` is
`uncalibrated_prior_index`, and the score must **not** be described as a probability
of correctness. With no observed signal, the score is `null`.

The calibration repository accepts the latest `validated` version only when its
sample count and Expected Calibration Error satisfy the configured thresholds.
Training and publishing that calibrator are Phase 11 work. No synthetic calibrator
is seeded. The active version is included in the response when one exists.

`policy.min_confidence` is a minimum index or calibrated score, depending on the
`calibrated` flag. `policy.abstain_below` sets an additional abstention threshold.
Risk terms require a different known model family and raise the threshold to at
least `risk_confidence_target`. Required citations need valid chunk IDs **and** a
judge grounding fraction of 1. Missing or failed required verification abstains.
Provider brand alone is insufficient evidence of model family: Groq uses catalog
owner metadata, Gemini family is set for discovered Gemini models, and an admin may
override the family in model metadata.

When verification is required, SSE does not emit answer tokens before the final
decision. It still emits plan, node, confidence, escalation, and done events.
The response `provider` and `model_id` identify the model that produced the returned
answer, not the verifier.

## Escalation and budget

The first extension adds the independent verifier. If its index is below target,
an eligible plain text request may generate an alternative answer with the second
family and verify that answer with the first family. A better, agreeing result wins.
The plan versions and node records show both calls. Retrieved, media, tool, and
explicit model selection requests do not run this alternative generation path because
it cannot safely reconstruct all of their context or override the explicit choice.

The alternative is bounded by the request latency, token, cost, and node limits.
Each model call reserves budget before execution. Its `realized_gain` is the measured
change in the confidence index. Equivalent cost remains `null` when reference
pricing or usage is unknown. Outcome records are tenant scoped and idempotent. Once
there are enough observations for a mode/risk bucket, nonpositive mean gain or an
expected cost above the remaining cost bound stops the alternative retry. Before
history exists, expected gain and cost are `null`, labelled cold start. This avoids
presenting a guessed value as an observation.

Retrieval, tools, and decomposition run in the initial plan when requested or
indicated by the estimator. Post answer retrieval, model quality upgrades, and
additional self consistency sampling are not activated without a verified safe
selection path and outcome evidence; they do not appear as fabricated escalations.

## Validation

Run the offline checks from `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit -q
.\.venv\Scripts\python.exe -m ruff check app scripts tests
.\.venv\Scripts\python.exe -m mypy app scripts/verify_confidence.py --strict
```

For an optional live check using the configured account keys and MongoDB:

```powershell
.\.venv\Scripts\python.exe -m scripts.verify_confidence --full --question "What is two plus two?"
```

The live command persists one real inference trace under the bootstrap administrator
tenant. It prints no answer or credential. The successful Phase 8 check used Groq
as the answer provider, Gemini as the independent verifier, returned an uncalibrated
index of about 0.9526, and recorded three real model nodes including the configured
query estimator.
