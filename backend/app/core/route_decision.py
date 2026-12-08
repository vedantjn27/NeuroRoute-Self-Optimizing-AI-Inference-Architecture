"""Bounded, explainable decisions before optional provider calls."""

from typing import Any

from pymongo.errors import PyMongoError

from app.core.inference import InferenceRequest
from app.core.policy import OrchestrationSettings, ResolvedPolicy
from app.services import Services


async def knowledge_scope(
    services: Services,
    owner: str,
    body: InferenceRequest,
    settings: OrchestrationSettings,
) -> tuple[bool, str]:
    if body.doc_ids:
        return True, "selected_sources"
    if body.search_knowledge:
        return True, "requested_all_sources"
    text = body.text.casefold()
    if any(term.casefold() in text for term in settings.knowledge_reference_terms):
        return True, "source_reference"
    try:
        if await services.kb.has_matching_source(
            owner, body.text, services.rag.keyword_query_characters
        ):
            return True, "indexed_source_match"
    except PyMongoError:
        return False, "source_probe_unavailable"
    return False, "no_source_match"


def direct_fast_path(
    body: InferenceRequest,
    features: dict[str, Any],
    policy: ResolvedPolicy,
    settings: OrchestrationSettings,
) -> bool:
    return bool(
        len(body.text) <= settings.fast_path_max_characters
        and features["question_marks"] <= 1
        and not features["has_code"]
        and not features["has_math"]
        and features["numbered_parts"] <= settings.fast_path_max_parts
        and not features["risk_domains"]
        and not features["time_sensitive"]
        and not features["retrieval_requested"]
        and not features["has_image"]
        and not features["has_audio"]
        and not features["tool_name"]
        and not policy.require_citations
        and policy.min_confidence is None
        and policy.abstain_below is None
        and policy.mode != "accuracy"
    )
