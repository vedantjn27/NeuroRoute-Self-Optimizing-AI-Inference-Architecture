"""Bounded detection and optional redaction of common text identifiers."""

import re
from typing import Any

EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}(?![\w.-])")
PHONE = re.compile(r"(?<!\w)\+\d[\d\s().-]{8,20}\d(?!\w)")
CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")


def valid_card(value: str) -> bool:
    digits = [int(char) for char in value if char.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    checksum = 0
    for index, digit in enumerate(reversed(digits)):
        if index % 2:
            digit *= 2
            if digit > 9:
                digit -= 9
        checksum += digit
    return checksum % 10 == 0


def inspect(text: str, redact: bool) -> tuple[str, dict[str, Any]]:
    matches: list[tuple[int, int, str]] = []
    for kind, pattern in (("email", EMAIL), ("phone", PHONE), ("payment_card", CARD)):
        for match in pattern.finditer(text):
            if kind != "payment_card" or valid_card(match.group()):
                matches.append((match.start(), match.end(), kind))
    # Prefer the longest span when patterns overlap and never expose matched values.
    accepted: list[tuple[int, int, str]] = []
    for start, end, kind in sorted(matches, key=lambda row: (row[0], -(row[1] - row[0]))):
        if not accepted or start >= accepted[-1][1]:
            accepted.append((start, end, kind))
    kinds = sorted({kind for _, _, kind in accepted})
    if redact and accepted:
        pieces: list[str] = []
        position = 0
        for start, end, kind in accepted:
            pieces.extend((text[position:start], "[REDACTED_" + kind.upper() + "]"))
            position = end
        pieces.append(text[position:])
        text = "".join(pieces)
    return text, {"detected": bool(accepted), "types": kinds, "redacted": redact and bool(accepted)}
