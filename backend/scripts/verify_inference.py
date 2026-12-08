"""Opt-in real HTTP inference and durable trace readback; never print keys or answers."""

import argparse
import asyncio
import json
import socket
from typing import Any

import httpx
import uvicorn

from app.config import Settings
from app.main import create_app


async def verify(provider: str, model: str, max_tokens: int) -> dict[str, Any]:
    settings = Settings()
    app = create_app(settings)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, log_level="warning")
    )
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(180):
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("server_start_failed")
                await asyncio.sleep(0.05)
            while not (
                app.state.services.database_ready and app.state.services.registry.last_refresh
            ):
                await asyncio.sleep(0.1)
            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}", timeout=90, trust_env=False
            ) as client:
                headers = {"Authorization": "Bearer " + settings.admin_api_key.get_secret_value()}
                response = await client.post(
                    "/v1/infer",
                    headers=headers,
                    json={
                        "text": "Reply with a short greeting.",
                        "provider": provider,
                        "model_id": model,
                        "policy": {
                            "max_tokens": max_tokens,
                            "max_latency_ms": settings.inference_max_latency_ms,
                        },
                    },
                )
                data = response.json()
                trace_id = data.get("trace_id") or data.get("error", {}).get("trace_id")
                saved = await client.get(f"/v1/traces/{trace_id}", headers=headers)
                saved.raise_for_status()
                trace = saved.json()
                if trace.get("kind") != "inference" or trace.get("status") == "running":
                    raise RuntimeError("trace_not_finalized")
                unauthorized = await client.get(f"/v1/traces/{trace_id}")
                if unauthorized.status_code != 401:
                    raise RuntimeError("trace_not_protected")
                history = await client.get("/v1/traces", headers=headers)
                history.raise_for_status()
                if response.is_success:
                    if (
                        trace["totals"] != data["totals"]
                        or trace["output"]["text"] != data["answer"]
                    ):
                        raise RuntimeError("trace_response_mismatch")
                    if not data["answer"]:
                        raise RuntimeError("empty_answer")
                return {
                    "http_status": response.status_code,
                    "status": trace["status"],
                    "error_code": data.get("error", {}).get("code"),
                    "trace_id": trace_id,
                    "trace_readback_verified": True,
                    "unauthorized_trace_status": 401,
                    "totals": trace["totals"],
                    "rss_bytes": app.state.services.runtime.snapshot()["rss_bytes"],
                }
    finally:
        server.should_exit = True
        await task
        listener.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--max-tokens", type=int, required=True)
    args = parser.parse_args()
    try:
        result = asyncio.run(verify(args.provider, args.model, args.max_tokens))
    except Exception as exc:
        print(json.dumps({"verification": "failed", "error_type": type(exc).__name__}))
        return 1
    print(json.dumps(result))
    return 0 if result["http_status"] == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
