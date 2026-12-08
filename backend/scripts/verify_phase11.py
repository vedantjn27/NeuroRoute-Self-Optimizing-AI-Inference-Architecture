"""Bounded live persistence check for Phase 11; prints no credentials or prompts."""

import asyncio

from app.config import Settings
from app.services import Services


async def main() -> None:
    services = Services(Settings())
    try:
        await services.initialize_database()
        required = {
            "replay_inputs": "retention",
            "benchmarks": "tenant_id_1_run_id_1",
            "benchmark_items": "run_id_1_item_id_1",
            "chaos": "expires_at_1",
        }
        for collection, index in required.items():
            indexes = await services.db[collection].index_information()
            if index not in indexes:
                raise RuntimeError(f"missing_phase11_index:{collection}:{index}")
        storage = await services.db.command({"dbStats": 1, "scale": 1})
        if not isinstance(storage.get("storageSize"), (int, float)):
            raise RuntimeError("storage_stats_unavailable")
        print(
            {
                "database_ready": services.database_ready,
                "phase11_indexes": "present",
                "storage_stats": "available",
                "active_calibrator": services.calibrator.version if services.calibrator else None,
            }
        )
    finally:
        await services.close()


if __name__ == "__main__":
    asyncio.run(main())
