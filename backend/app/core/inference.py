"""Inference request schema and sourced reference-cost arithmetic."""

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.media import MediaInput
from app.core.policy import RequestPolicy
from app.db.models import Identity
from app.services import Services


class ToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: Literal["calculator", "symbolic"]
    expression: str = Field(min_length=1, max_length=200)
    action: Literal["solve", "differentiate", "integrate", "simplify"] | None = None
    variable: str = Field(default="x", min_length=1, max_length=1)

    @model_validator(mode="after")
    def valid_action(self) -> "ToolRequest":
        if self.name == "symbolic" and self.action is None:
            raise ValueError("Symbolic tool requires an action")
        if self.name == "calculator" and self.action is not None:
            raise ValueError("Calculator does not accept an action")
        return self


class InferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1)
    provider: str | None = Field(default=None, min_length=1, max_length=100)
    model_id: str | None = Field(default=None, min_length=1, max_length=300)
    policy: RequestPolicy = Field(default_factory=RequestPolicy)
    temperature: float | None = Field(default=None, ge=0, le=2, allow_inf_nan=False)
    stream: bool = False
    doc_ids: list[str] = Field(default_factory=list, max_length=50)
    search_knowledge: bool = False
    tool: ToolRequest | None = None

    @model_validator(mode="after")
    def paired_selection(self) -> "InferenceRequest":
        if bool(self.provider) != bool(self.model_id):
            raise ValueError("Provider and model_id must be supplied together")
        return self

    @field_validator("text")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Text must not be blank")
        return value


def reference_cost(
    model: dict[str, Any], tokens_in: int | None, tokens_out: int | None
) -> dict[str, Any]:
    prices = {name: model.get(name) for name in ("price_in_per_mtok", "price_out_per_mtok")}
    reason = None
    if tokens_in is None or tokens_out is None:
        reason = "usage_unreported"
    elif any(value is None for value in prices.values()) or not model.get("price_source"):
        reason = "reference_price_unknown"
    amount = None
    if reason is None:
        amount = float(
            (
                Decimal(str(prices["price_in_per_mtok"])) * Decimal(str(tokens_in))
                + Decimal(str(prices["price_out_per_mtok"])) * Decimal(str(tokens_out))
            )
            / Decimal(1_000_000)
        )
    return {
        "cost_usd_eq": amount,
        "cost_reason": reason,
        "reference_prices": {**prices, "source": model.get("price_source")},
        "cost_label": "Equivalent cost (reference pricing)",
        "actual_billed_usd": None,
    }


async def infer(
    services: Services,
    identity: Identity,
    trace_id: str,
    body: InferenceRequest,
    media: MediaInput | None = None,
) -> dict[str, Any]:
    from app.core.orchestration import run

    return await run(services, identity, trace_id, body, media=media)
