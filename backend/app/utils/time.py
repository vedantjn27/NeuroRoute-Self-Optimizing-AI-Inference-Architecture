"""Timezone-aware timestamps for persistent records."""

from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)
