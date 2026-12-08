"""OpenRouter catalog restricted to free variants and zero published charges."""

import time
from decimal import Decimal, InvalidOperation
from typing import Any

from app.providers.base import Capability, GenRequest, ModelInfo, ProviderError
from app.providers.openai_compatible import OpenAICompatibleProvider


class OpenRouterProvider(OpenAICompatibleProvider):
    # This adapter enforces free models even if called outside the registry.
    _free_models: set[str] | None = None
    _catalog_at: float = 0

    async def list_models(self) -> list[ModelInfo]:
        data, _ = await self.json("GET", "/models")
        result = []
        try:
            for item in data["data"][: self.policy.max_models]:
                pricing = item.get("pricing") or {}
                if not item["id"].endswith(self.policy.free_variant_suffix):
                    continue
                if not {"prompt", "completion"}.issubset(pricing):
                    continue
                try:
                    amounts = [Decimal(str(value)) for value in pricing.values()]
                    if any(not value.is_finite() or value != 0 for value in amounts):
                        continue
                except InvalidOperation:
                    continue
                architecture = item.get("architecture") or {}
                inputs = architecture.get("input_modalities") or []
                outputs = architecture.get("output_modalities") or []
                capabilities: set[Capability] = set()
                if "text" in inputs and "text" in outputs:
                    capabilities.add(Capability.TEXT)
                if "image" in inputs and "text" in outputs:
                    capabilities.add(Capability.VISION)
                parameters = item.get("supported_parameters") or []
                if "tools" in parameters:
                    capabilities.add(Capability.TOOLS)
                if "response_format" in parameters:
                    capabilities.add(Capability.JSON_MODE)
                result.append(
                    ModelInfo(
                        provider=self.name,
                        model_id=item["id"],
                        capabilities=capabilities,
                        context_window=item.get("context_length"),
                        price_in_per_mtok=float(Decimal(str(pricing["prompt"])) * 1_000_000),
                        price_out_per_mtok=float(Decimal(str(pricing["completion"])) * 1_000_000),
                        fallback_only=True,
                        family=item["id"].split("/", 1)[0] if "/" in item["id"] else None,
                        metadata={
                            "capability_source": "provider",
                            "price_source": "provider_catalog",
                        },
                    )
                )
            self._free_models = {item.model_id for item in result}
            self._catalog_at = time.monotonic()
            return result
        except (KeyError, TypeError, ValueError):
            raise ProviderError(self.name, "invalid_catalog") from None

    def payload(self, request: GenRequest, stream: bool = False) -> dict[str, Any]:
        if (
            self._free_models is None
            or request.model_id not in self._free_models
            or time.monotonic() - self._catalog_at > self.policy.stale_after_seconds
        ):
            raise ProviderError(self.name, "free_model_not_verified")
        body = super().payload(request, stream)
        body["provider"] = {"max_price": {"prompt": 0, "completion": 0}, "allow_fallbacks": False}
        return body
