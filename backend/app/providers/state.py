"""Persistable model availability state, separate from provider credentials."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.providers.base import Capability


class ModelLimits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rpm: int | None = Field(default=None, gt=0)
    tpm: int | None = Field(default=None, gt=0)
    rpd: int | None = Field(default=None, gt=0)


class ModelPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool | None = None
    capabilities: set[Capability] | None = None
    tier: Literal["small", "medium", "large"] | None = None
    family: str | None = Field(default=None, min_length=1, max_length=100)
    price_in_per_mtok: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    price_out_per_mtok: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    price_source: str | None = Field(default=None, min_length=1, max_length=300)
    limits: ModelLimits | None = None

    @model_validator(mode="after")
    def sourced_prices(self) -> "ModelPatch":
        if any(
            name in self.model_fields_set for name in ("price_in_per_mtok", "price_out_per_mtok")
        ):
            if not self.price_source:
                raise ValueError("A reference price source is required when changing prices")
        if "enabled" in self.model_fields_set and self.enabled is None:
            raise ValueError("enabled must be a boolean")
        return self
