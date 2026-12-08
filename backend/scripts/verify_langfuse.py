"""Mirror one existing real load-check trace to configured Langfuse; no prompts printed."""

import asyncio
import json

from app.config import Settings
from app.core.telemetry import deliver
from app.services import Services


async def main() -> None:
    settings = Settings()
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        print(json.dumps({"configured": False, "delivery": "disabled"}))
        return
    services = Services(settings)
    try:
        await services.initialize_database()
        row = await services.db["traces"].find_one(
            {"origin.type": "load_check", "status": "ok"},
            {"_id": 0},
            sort=[("created_at", -1)],
        )
        if not row:
            raise RuntimeError("no_real_load_check_trace")
        await deliver(services, row)
        print(
            json.dumps(
                {
                    "configured": True,
                    "delivery": "accepted",
                    "node_spans": len(row.get("nodes") or []),
                }
            )
        )
    finally:
        await services.close()


if __name__ == "__main__":
    asyncio.run(main())
