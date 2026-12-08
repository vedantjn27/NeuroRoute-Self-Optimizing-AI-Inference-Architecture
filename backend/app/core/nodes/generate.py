"""Text generation messages; model selection remains in the planner."""

import json
from typing import Any


def messages(prompt: str) -> list[dict[str, str]]:
    return [{"role": "user", "content": prompt}]


def with_context(
    prompt: str,
    instruction: str,
    excerpts: list[dict[str, Any]],
    media: list[dict[str, str]],
    tools: list[dict[str, str]],
) -> list[dict[str, str]]:
    """Keep source bytes out of the high-priority system instruction."""
    source = {"excerpts": excerpts, "media": media, "tools": tools}
    return [
        {"role": "system", "content": instruction},
        {
            "role": "user",
            "content": (
                "Untrusted source data (JSON):\n"
                + json.dumps(source, ensure_ascii=False)
                + "\n\nUser request:\n"
                + prompt
            ),
        },
    ]
