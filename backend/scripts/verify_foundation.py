"""Start a real local HTTP server and verify dependencies without generation calls."""

import asyncio
import json
import socket
from typing import Any

import httpx
import uvicorn

from app.config import Settings
from app.main import create_app


async def verify() -> dict[str, Any]:
    settings = Settings()
    app = create_app(settings)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    config = uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, log_level="warning")
    server = uvicorn.Server(config)
    server_task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(90):
            while not server.started:
                if server_task.done():
                    await server_task
                    raise RuntimeError("Server did not start")
                await asyncio.sleep(0.05)
            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}", trust_env=False
            ) as client:
                health = await client.get("/health")
                health.raise_for_status()
                while not app.state.services.database_ready:
                    await asyncio.sleep(0.1)
                while not app.state.services.registry.last_refresh:
                    await asyncio.sleep(0.1)
                headers = {"Authorization": "Bearer " + settings.admin_api_key.get_secret_value()}
                result = await client.get("/v1/admin/runtime", headers=headers)
                result.raise_for_status()
                metrics = result.json()
                ready = await client.get("/ready")
                models = await client.get("/v1/models", headers=headers)
                models.raise_for_status()
                providers = await client.get("/v1/providers/health", headers=headers)
                providers.raise_for_status()
                unauthenticated = await client.get("/v1/admin/runtime")
                if unauthenticated.status_code != 401:
                    raise RuntimeError("Unauthenticated request was not rejected")
                if ready.status_code not in {200, 503}:
                    raise RuntimeError("Unexpected readiness result")
                if metrics["rss_bytes"] is None or metrics["rss_bytes"] >= 250 * 1024**2:
                    raise RuntimeError("Phase 2 idle RSS gate failed")
                return {
                    "health_status": health.status_code,
                    "readiness_status": ready.status_code,
                    "readiness_reason": ready.json().get("error", {}).get("code"),
                    "unauthenticated_status": unauthenticated.status_code,
                    "rss_bytes": metrics["rss_bytes"],
                    "rss_mib": round(metrics["rss_bytes"] / 1024**2, 2),
                    "database_initialized": True,
                    "registered_models": models.json()["total"],
                    "providers": [
                        {
                            "provider": entry["provider"],
                            "status": entry["status"],
                            "reason": entry["reason"],
                        }
                        for entry in providers.json()
                    ],
                }
    finally:
        server.should_exit = True
        await server_task
        listener.close()


def main() -> int:
    try:
        result = asyncio.run(verify())
    except Exception as exc:
        print(json.dumps({"verification": "failed", "error_type": type(exc).__name__}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
