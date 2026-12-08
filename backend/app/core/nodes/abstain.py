"""Structured abstention, never a fabricated model answer."""


def output(reason: str) -> dict[str, str | bool]:
    return {"text": "", "abstained": True, "reason": reason}
