"""Fuse branch outputs as untrusted data under a configured instruction."""

import json


def messages(instruction: str, question: str, partial_answers: list[str]) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": instruction},
        {
            "role": "user",
            "content": json.dumps({"question": question, "partial_answers": partial_answers}),
        },
    ]
