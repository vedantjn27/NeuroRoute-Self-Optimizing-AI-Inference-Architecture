"""Observed verification signals and an explicitly uncalibrated prior index."""

import math
from typing import Any, Literal

from pydantic import Field

from app.core.policy import OrchestrationSettings, StrictModel


class Claim(StrictModel):
    supported: bool
    cited_chunk_ids: list[str] = Field(default_factory=list, max_length=100)


class Judgment(StrictModel):
    agrees: bool
    claims: list[Claim] = Field(default_factory=list, max_length=100)


class Calibrator(StrictModel):
    version: int = Field(gt=0)
    status: Literal["validated"]
    weights: dict[str, float]
    bias: float
    sample_size: int = Field(ge=1)
    expected_calibration_error: float = Field(ge=0, le=1)


SIGNALS = (
    "verifier_agreement",
    "self_consistency",
    "tool_verification",
    "grounding",
    "logprob_conf",
    "cross_model_agreement",
    "self_rating",
)


def model_family(model: dict[str, Any]) -> str | None:
    """Only explicit catalog or administrator provenance establishes independence."""
    family = model.get("family") or model.get("metadata", {}).get("owner")
    return str(family).strip().casefold() if family else None


def signals_from_judgment(
    judgment: Judgment,
    chunks: list[dict[str, Any]],
    answer_citations: set[str] | None = None,
) -> dict[str, float | None]:
    signals: dict[str, float | None] = dict.fromkeys(SIGNALS)
    signals["verifier_agreement"] = float(judgment.agrees)
    if chunks and judgment.claims:
        known = {row["chunk_id"] for row in chunks}
        signals["grounding"] = sum(
            claim.supported
            and bool(claim.cited_chunk_ids)
            and set(claim.cited_chunk_ids) <= known
            and (answer_citations is None or set(claim.cited_chunk_ids) <= answer_citations)
            for claim in judgment.claims
        ) / len(judgment.claims)
    return signals


def combine(
    signals: dict[str, float | None],
    settings: OrchestrationSettings,
    calibrator: Calibrator | None = None,
) -> dict[str, Any]:
    observed = {
        name: value for name, value in signals.items() if name in SIGNALS and value is not None
    }
    if any(not 0 <= value <= 1 for value in observed.values()):
        raise ValueError("confidence_signal_out_of_range")
    weights = calibrator.weights if calibrator else settings.confidence_prior_weights
    bias = calibrator.bias if calibrator else settings.confidence_prior_bias
    weighted = [
        (weights[name], value)
        for name, value in observed.items()
        if name in weights and weights[name] != 0
    ]
    score = None
    if weighted:
        logit = bias + sum(weight * (2 * value - 1) for weight, value in weighted)
        score = (
            1 / (1 + math.exp(-logit)) if logit >= 0 else math.exp(logit) / (1 + math.exp(logit))
        )
    return {
        "score": score,
        "calibrated": calibrator is not None and score is not None,
        "calibrator_version": calibrator.version if calibrator and score is not None else None,
        "raw_signals": {name: signals.get(name) for name in SIGNALS},
        "reason": (
            "validated_calibrator"
            if calibrator and score is not None
            else "uncalibrated_prior_index"
            if score is not None
            else "no_observed_signals"
        ),
    }
