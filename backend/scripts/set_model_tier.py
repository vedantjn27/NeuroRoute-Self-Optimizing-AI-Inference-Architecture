"""Assign an administrator model tier from live discovery without embedding model IDs."""

import argparse
import asyncio
import json

from app.config import Settings
from app.providers.state import ModelPatch
from app.services import Services


async def assign(provider: str, model_id: str, tier: str) -> dict[str, str]:
    settings = Settings()
    services = Services(settings)
    try:
        await services.initialize_database()
        identity = await services.keys.authenticate(settings.admin_api_key.get_secret_value())
        if identity is None or identity.role != "admin":
            raise RuntimeError("administrator_identity_unavailable")
        await services.registry.refresh()
        model = services.registry.models.get((provider, model_id))
        if model is None or not model.get("available") or not model.get("enabled"):
            raise ValueError("enabled_live_model_required")
        updated = await services.registry.models_repo.patch(
            model["id"], ModelPatch.model_validate({"tier": tier})
        )
        if updated is None:
            raise RuntimeError("model_update_failed")
        await services.registry.reload_models()
        return {"provider": provider, "model_id": model_id, "tier": str(updated["tier"])}
    finally:
        await services.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider")
    parser.add_argument("model_id")
    parser.add_argument("tier", choices=["small", "medium", "large"])
    args = parser.parse_args()
    print(json.dumps(asyncio.run(assign(args.provider, args.model_id, args.tier))))


if __name__ == "__main__":
    main()
