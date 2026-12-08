"""Opt-in live routing, SSE, cancellation, persistence and concurrent-memory checks."""

import argparse
import asyncio
import json
import socket
from contextlib import suppress
from typing import Any

import httpx
import uvicorn

from app.config import Settings
from app.core.runtime import read_rss_bytes
from app.main import create_app


async def verify(concurrency: int) -> dict[str, Any]:
    settings = Settings()
    app = create_app(settings)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, log_level="warning")
    )
    server_task = asyncio.create_task(server.serve(sockets=[listener]))
    samples: list[int] = []

    async def sample() -> None:
        while True:
            rss = read_rss_bytes()
            if rss is not None:
                samples.append(rss)
            await asyncio.sleep(0.05)

    sampler = asyncio.create_task(sample())
    try:
        async with asyncio.timeout(180):
            while not server.started:
                if server_task.done():
                    await server_task
                    raise RuntimeError("server_start_failed")
                await asyncio.sleep(0.05)
            while not (
                app.state.services.database_ready and app.state.services.registry.last_refresh
            ):
                await asyncio.sleep(0.1)
            headers = {"Authorization": "Bearer " + settings.admin_api_key.get_secret_value()}
            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}", headers=headers, timeout=90, trust_env=False
            ) as client:
                body = {"text": "Reply with a short greeting.", "policy": {"max_tokens": 64}}
                replies = await asyncio.gather(
                    *[client.post("/v1/infer", json=body) for _ in range(concurrency)]
                )
                observations = []
                for response in replies:
                    response.raise_for_status()
                    result = response.json()
                    if result["abstained"] or not result["answer"]:
                        raise RuntimeError("automatic_generation_not_successful")
                    saved = await client.get("/v1/traces/" + result["trace_id"])
                    saved.raise_for_status()
                    if saved.json()["output"]["text"] != result["answer"]:
                        raise RuntimeError("trace_mismatch")
                    observations.append(
                        {k: result[k] for k in ("status", "provider", "model_id", "totals")}
                    )
                token_text = ""
                done = None
                async with client.stream("POST", "/v1/infer/stream", json=body) as response:
                    response.raise_for_status()
                    event = ""
                    async for line in response.aiter_lines():
                        if line.startswith("event: "):
                            event = line[7:]
                        if line.startswith("data: "):
                            payload = json.loads(line[6:])
                            if event == "token":
                                token_text += payload["text"]
                            elif event == "done":
                                done = payload
                            elif event == "error":
                                raise RuntimeError("stream_failed")
                if not done or token_text != done["answer"] or not token_text:
                    raise RuntimeError("stream_answer_mismatch")
                events = await client.get(
                    f"/v1/traces/{done['trace_id']}/events", params={"limit": 100}
                )
                events.raise_for_status()
                if "done" not in [e["type"] for e in events.json()["items"]]:
                    raise RuntimeError("terminal_event_missing")
                cancel_trace = None
                cancel_body = {
                    "text": "Explain circuit breakers and request queues in detail.",
                    "policy": {"max_tokens": 256},
                }
                async with client.stream("POST", "/v1/infer/stream", json=cancel_body) as response:
                    response.raise_for_status()
                    cancel_trace = response.headers["x-trace-id"]
                    async for line in response.aiter_lines():
                        if line == "event: token":
                            break
                cancel_status = None
                for _ in range(100):
                    saved = await client.get("/v1/traces/" + cancel_trace)
                    saved.raise_for_status()
                    if saved.json()["status"] != "running":
                        cancel_status = saved.json().get("budget", {}).get("stop_reason")
                        break
                    await asyncio.sleep(0.1)
                if cancel_status != "cancelled":
                    raise RuntimeError("disconnect_trace_not_cancelled")
                offline = await client.post(
                    "/v1/infer",
                    json={"text": "Hello", "policy": {"device_profile": {"network": "offline"}}},
                )
                offline.raise_for_status()
                if not offline.json()["abstained"] or offline.json()["totals"]["nodes_run"] != 0:
                    raise RuntimeError("offline_policy_failed")
                peak = max(samples)
                current = read_rss_bytes()
                if peak >= 400 * 1024**2 or current is None or current >= 250 * 1024**2:
                    raise RuntimeError("memory_gate_exceeded")
                return {
                    "concurrent_requests": concurrency,
                    "generations": observations,
                    "sse_answer_verified": True,
                    "sse_events_persisted": True,
                    "disconnect_stop_reason": cancel_status,
                    "offline_abstention_verified": True,
                    "sampled_peak_rss_bytes": peak,
                    "post_requests_rss_bytes": current,
                }
    finally:
        sampler.cancel()
        with suppress(asyncio.CancelledError):
            await sampler
        server.should_exit = True
        await server_task
        listener.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--concurrency", type=int, choices=range(1, 4), default=2)
    args = parser.parse_args()
    try:
        result = asyncio.run(verify(args.concurrency))
    except Exception as exc:
        print(
            json.dumps(
                {
                    "verification": "failed",
                    "error_type": type(exc).__name__,
                    "reason": str(exc) if isinstance(exc, RuntimeError) else "verification_error",
                }
            )
        )
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
