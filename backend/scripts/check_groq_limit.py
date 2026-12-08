"""Probe a Groq model with minimal usage and print rate-limit metadata only."""

import argparse
import json
import os

import httpx
from dotenv import load_dotenv


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", help="Exact Groq model ID to check")
    args = parser.parse_args()
    load_dotenv()
    key = os.getenv("GROQ_API_KEY")
    if not key:
        print(json.dumps({"status": "missing_key"}))
        return 1

    base_url = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
    try:
        response = httpx.post(
            f"{base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": args.model,
                "messages": [{"role": "user", "content": "Say OK."}],
                "max_completion_tokens": 16,
            },
            timeout=20,
        )
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        print(json.dumps({"status": "probe_failed", "error_type": type(exc).__name__}))
        return 1

    headers = (
        "x-ratelimit-limit-requests",
        "x-ratelimit-remaining-requests",
        "x-ratelimit-reset-requests",
        "x-ratelimit-limit-tokens",
        "x-ratelimit-remaining-tokens",
        "x-ratelimit-reset-tokens",
        "retry-after",
    )
    error = body.get("error") or {}
    print(json.dumps({
        "http_status": response.status_code,
        "model": args.model,
        "error_type": error.get("type"),
        "error_code": error.get("code"),
        "usage": body.get("usage"),
        "rate_headers": {name: response.headers[name] for name in headers if name in response.headers},
    }))
    return 0 if response.is_success else 1


if __name__ == "__main__":
    raise SystemExit(main())
