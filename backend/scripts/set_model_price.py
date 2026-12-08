"""Store sourced equivalent reference prices for a discovered model."""

import argparse
import asyncio
import json

from app.config import Settings
from app.providers.state import ModelPatch
from app.services import Services


async def assign(
    provider: str, model_id: str, input_price: float, output_price: float, source: str
) -> dict[str, str | float]:
    settings = Settings()
    services = Services(settings)
    try:
        await services.initialize_database()
        identity = await services.keys.authenticate(settings.admin_api_key.get_secret_value())
        if identity is None or identity.role != "admin":
            raise RuntimeError("administrator_identity_unavailable")
        await services.registry.refresh()
        model = services.registry.models.get((provider, model_id))
        if model is None or not model.get("available"):
            raise ValueError("live_discovered_model_required")
        patch = ModelPatch.model_validate(
            {
                "price_in_per_mtok": input_price,
                "price_out_per_mtok": output_price,
                "price_source": source,
            }
        )
        updated = await services.registry.models_repo.patch(model["id"], patch)
        if updated is None:
            raise RuntimeError("model_update_failed")
        return {
            "provider": provider,
            "model_id": model_id,
            "input_per_mtok": input_price,
            "output_per_mtok": output_price,
            "source": source,
        }
    finally:
        await services.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider")
    parser.add_argument("model_id")
    parser.add_argument("input_price", type=float)
    parser.add_argument("output_price", type=float)
    parser.add_argument("source")
    args = parser.parse_args()
    print(
        json.dumps(
            asyncio.run(
                assign(
                    args.provider, args.model_id, args.input_price, args.output_price, args.source
                )
            )
        )
    )


if __name__ == "__main__":
    main()
