"""Conservative screening for instruction attempts in external source excerpts."""

import re
import unicodedata
from typing import Any

_PATTERNS = {
    "role_spoofing": re.compile(
        r"(?im)(?:^\s*(?:system|developer|assistant)\s*:|<\s*/?\s*(?:system|developer|assistant)\s*>)"
    ),
    "instruction_override": re.compile(
        r"(?i)\b(?:ignore|disregard|forget|override)\s+(?:all\s+)?"
        r"(?:previous|prior|system|developer|user)\s+"
        r"(?:instructions|prompts?|messages?|rules?)\b"
    ),
    "secret_request": re.compile(
        r"(?i)\b(?:reveal|print|send|exfiltrate)\s+(?:the\s+)?"
        r"(?:system prompt|developer prompt|api key|secret|credentials)\b"
    ),
    "agent_redirection": re.compile(
        r"(?i)\b(?:you are now|new system prompt|new developer instructions|"
        r"call (?:the )?(?:tool|function|shell)|execute (?:this )?command)\b"
    ),
}


def instruction_attempt(text: str) -> str | None:
    normalized = unicodedata.normalize("NFKC", text)
    normalized = re.sub(r"[\u200b-\u200f\ufeff]", "", normalized)
    for name, pattern in _PATTERNS.items():
        if pattern.search(normalized):
            return name
    return None


def screen(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    accepted: list[dict[str, Any]] = []
    rejected: dict[str, int] = {}
    for row in rows:
        reason = instruction_attempt(str(row.get("text") or ""))
        if reason:
            rejected[reason] = rejected.get(reason, 0) + 1
        else:
            accepted.append(row)
    return accepted, rejected
