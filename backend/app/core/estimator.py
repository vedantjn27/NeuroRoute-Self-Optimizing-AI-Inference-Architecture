"""Explainable rule estimates; optional validated LLM evidence is blended explicitly."""

import math
import re
from typing import Any

from pydantic import Field

from app.core.policy import OrchestrationSettings, StrictModel


class Analysis(StrictModel):
    complexity: float = Field(ge=0, le=1)
    ambiguity: float = Field(ge=0, le=1)
    reasoning_depth: int = Field(ge=0, le=20)
    needs_retrieval: bool
    risk_domains: list[str] = Field(max_length=10)
    independent_parts: list[str] = Field(max_length=8)


def estimate(text: str, settings: OrchestrationSettings) -> dict[str, Any]:
    lowered = text.casefold()
    parts = [item.strip() for item in re.split(r"(?m)^\s*\d+[.)]\s+", text)[1:] if item.strip()]
    # Numbered items are candidate parts, not proof of independence. Only an optional
    # validated LLM analysis can authorize parallel decomposition of the user's text.
    risk = [
        name
        for name, terms in settings.risk_terms.items()
        if any(term.casefold() in lowered for term in terms)
    ]
    time_sensitive = any(term.casefold() in lowered for term in settings.time_sensitive_terms)
    return {
        "complexity": min(1.0, len(text) / settings.complexity_length_scale),
        "uncertainty": None,
        "uncertainty_reason": "single_uncalibrated_source",
        "input_tokens_estimate": math.ceil(len(text) / settings.cold_input_characters_per_token),
        "has_code": "```" in text,
        "has_math": bool(re.search(r"\\\(|\\\[|\$[^$]+\$", text)),
        "question_marks": text.count("?"),
        "numbered_parts": len(parts),
        "independent_parts": [],
        "risk_domains": risk,
        "needs_retrieval": time_sensitive,
        "time_sensitive": time_sensitive,
        "estimator_source": "rules",
        "source_weights": {"rules": 1.0, "llm": 0.0, "knn": 0.0},
        "knn_reason": "not_queried",
        "language": None,
        "named_entity_density": None,
        "reasons": [
            "length_based_complexity_prior",
            "risk_keyword_heuristic_not_a_safety_classifier",
        ],
    }


def blend(features: dict[str, Any], analysis: Analysis, settings: OrchestrationSettings) -> None:
    weight = settings.estimator_weight
    features["uncertainty"] = abs(features["complexity"] - analysis.complexity)
    features["uncertainty_reason"] = "absolute_source_disagreement_not_calibrated"
    features["complexity"] = (1 - weight) * features["complexity"] + weight * analysis.complexity
    features["source_weights"] = {"rules": 1 - weight, "llm": weight, "knn": 0.0}
    features["estimator_source"] = "blend"
    features["risk_domains"] = sorted(set(features["risk_domains"] + analysis.risk_domains))
    features["needs_retrieval"] = features["needs_retrieval"] or analysis.needs_retrieval
    features["independent_parts"] = analysis.independent_parts[: settings.max_branches]
    features["llm_analysis"] = analysis.model_dump()
