"""Mistral capabilities come from its model catalog."""

from app.providers.base import Capability, ModelInfo, ProviderError
from app.providers.openai_compatible import OpenAICompatibleProvider


class MistralProvider(OpenAICompatibleProvider):
    async def list_models(self) -> list[ModelInfo]:
        data, _ = await self.json("GET", "/models")
        result = []
        mapping = {
            "completion_chat": Capability.TEXT,
            "vision": Capability.VISION,
            "function_calling": Capability.TOOLS,
            "completion_fim": None,
        }
        try:
            for item in data["data"][: self.policy.max_models]:
                raw = item.get("capabilities") or {}
                capabilities = {value for key, value in mapping.items() if value and raw.get(key)}
                if raw.get("embedding"):
                    capabilities.add(Capability.EMBED)
                result.append(
                    ModelInfo(
                        provider=self.name,
                        model_id=item["id"],
                        capabilities=capabilities,
                        context_window=item.get("max_context_length"),
                        metadata={"capability_source": "provider", "type": item.get("type")},
                    )
                )
            return result
        except (KeyError, TypeError, ValueError):
            raise ProviderError(self.name, "invalid_catalog") from None
