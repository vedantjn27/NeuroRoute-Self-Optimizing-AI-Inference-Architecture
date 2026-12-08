"""Read recent load-check trace outcomes without printing prompts or answers."""

import asyncio
import json

from app.config import Settings
from app.services import Services


async def main() -> None:
    services = Services(Settings())
    try:
        await services.initialize_database()
        cursor = (
            services.db["traces"]
            .find(
                {"origin.type": "load_check"},
                {
                    "_id": 0,
                    "trace_id": 1,
                    "status": 1,
                    "error": 1,
                    "budget.stop_reason": 1,
                    "totals.providers_used": 1,
                },
            )
            .sort("created_at", -1)
            .limit(10)
        )
        rows = [row async for row in cursor]
        print(json.dumps(rows, indent=2))
    finally:
        await services.close()


if __name__ == "__main__":
    asyncio.run(main())
