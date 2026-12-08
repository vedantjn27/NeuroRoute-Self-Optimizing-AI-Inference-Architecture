"""Apply reviewed reference prices to live discovered models without changing secrets."""

import asyncio
import json
from typing import Any

import yaml

from app.config import BACKEND_ROOT, Settings
from app.providers.state import ModelPatch
from app.services import Services


async def apply() -> list[dict[str, Any]]:
    rows = yaml.safe_load(
        (BACKEND_ROOT / "config/reference_prices.yaml").read_text(encoding="utf-8")
    )["models"]
    settings = Settings()
    services = Services(settings)
    try:
        await services.initialize_database()
        identity = await services.keys.authenticate(settings.admin_api_key.get_secret_value())
        if identity is None or identity.role != "admin":
            raise RuntimeError("administrator_identity_unavailable")
        await services.registry.refresh()
        changes = []
        for row in rows:
            model = services.registry.models.get((row["provider"], row["model_id"]))
            if model is None or not model.get("available"):
                changes.append(
                    {"provider": row["provider"], "model_id": row["model_id"], "status": "not_live"}
                )
                continue
            if model.get("price_source") and model["price_source"] != row["source"]:
                changes.append(
                    {
                        "provider": row["provider"],
                        "model_id": row["model_id"],
                        "status": "existing_source_preserved",
                    }
                )
                continue
            patch = ModelPatch.model_validate(
                {
                    "price_in_per_mtok": row["input_per_mtok"],
                    "price_out_per_mtok": row["output_per_mtok"],
                    "price_source": row["source"],
                }
            )
            await services.registry.models_repo.patch(model["id"], patch)
            changes.append(
                {"provider": row["provider"], "model_id": row["model_id"], "status": "applied"}
            )
        return changes
    finally:
        await services.close()


def main() -> None:
    print(json.dumps(asyncio.run(apply()), indent=2))


if __name__ == "__main__":
    main()
