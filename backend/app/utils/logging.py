"""JSON logs with allowlisted metadata and no raw exceptions, URLs or credentials."""

import logging
from collections.abc import MutableMapping
from typing import Any

import structlog

SAFE_FIELDS = frozenset(
    {
        "event",
        "level",
        "timestamp",
        "trace_id",
        "method",
        "route",
        "status_code",
        "latency_ms",
        "rss_bytes",
        "error_type",
        "database_ready",
    }
)


def safe_fields(
    logger: object, method_name: str, event_dict: MutableMapping[str, Any]
) -> dict[str, Any]:
    return {key: value for key, value in event_dict.items() if key in SAFE_FIELDS}


def configure_logging(level: str) -> None:
    logging.basicConfig(level=getattr(logging, level), format="%(message)s")
    for name in ("pymongo", "httpx", "httpcore", "uvicorn.access"):
        logging.getLogger(name).disabled = True
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            safe_fields,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(getattr(logging, level)),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )
