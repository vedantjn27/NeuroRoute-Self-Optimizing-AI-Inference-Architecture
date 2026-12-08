"""Validated provider policy seeded into MongoDB independently of runtime settings."""

import yaml
from pydantic import BaseModel, ConfigDict, Field

from app.config import BACKEND_ROOT
from app.providers.state import ModelLimits


class ProviderPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    refresh_seconds: float = Field(gt=0)
    stale_after_seconds: float = Field(gt=0)
    failure_threshold: int = Field(gt=0)
    cooldown_seconds: float = Field(gt=0)
    max_response_bytes: int = Field(gt=0)
    max_models: int = Field(gt=0)
    max_pages: int = Field(gt=0)
    ewma_alpha: float = Field(gt=0, le=1)
    max_samples: int = Field(gt=0)
    input_characters_per_token: float = Field(gt=0)
    free_variant_suffix: str = Field(min_length=1)
    groq_text_owners: list[str]
    groq_excluded_terms: list[str]
    groq_stt_terms: list[str]
    provider_limits: dict[str, ModelLimits] = Field(default_factory=dict)
    gemini_non_text_terms: list[str]
    gemini_text_terms: list[str]


def provider_defaults() -> ProviderPolicy:
    document = yaml.safe_load((BACKEND_ROOT / "config/defaults.yaml").read_text(encoding="utf-8"))
    return ProviderPolicy.model_validate(document["settings"]["providers"])
