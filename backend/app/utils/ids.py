"""Opaque identifiers; never trust a supplied trace identifier."""

from uuid import uuid4


def new_id() -> str:
    return uuid4().hex
