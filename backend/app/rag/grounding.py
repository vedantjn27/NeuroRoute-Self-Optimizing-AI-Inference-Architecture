"""Verify cited chunk identifiers against retrieved tenant-owned evidence."""

import re
from typing import Any


def citations_from_answer(
    answer: str, chunks: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[str]]:
    allowed = {row["chunk_id"]: row for row in chunks}
    found = list(dict.fromkeys(re.findall(r"(?:\[|【)([A-Za-z0-9_-]+:[0-9]+)(?:\]|】)", answer)))
    citations = [
        {
            "chunk_id": identifier,
            "doc_id": allowed[identifier]["doc_id"],
            **(
                {"source_name": allowed[identifier]["source_name"]}
                if allowed[identifier].get("source_name")
                else {}
            ),
            "score": allowed[identifier]["score"],
            **(
                {"source_url": allowed[identifier]["source_url"]}
                if allowed[identifier].get("source_url")
                else {}
            ),
        }
        for identifier in found
        if identifier in allowed
    ]
    return citations, [identifier for identifier in found if identifier not in allowed]
