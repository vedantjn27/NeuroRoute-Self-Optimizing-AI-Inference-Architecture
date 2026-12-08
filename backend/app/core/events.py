"""Persist-before-send events with bounded queues and bounded token chunks."""

import asyncio
from typing import Any

from app.core.policy import OrchestrationSettings
from app.db.repo_events import EventRepository
from app.utils.time import utcnow


class EventSink:
    def __init__(
        self,
        repo: EventRepository,
        trace_id: str,
        tenant_id: str,
        settings: OrchestrationSettings,
        queue: asyncio.Queue[dict[str, Any]] | None,
        disconnected: asyncio.Event | None = None,
    ) -> None:
        self.repo, self.trace_id, self.tenant_id = repo, trace_id, tenant_id
        self.settings, self.queue = settings, queue
        self.sequence = 0
        self.disconnected = disconnected
        self.lock = asyncio.Lock()

    async def emit(self, kind: str, payload: dict[str, Any]) -> None:
        async with self.lock:
            # Reserve room for failure/final lifecycle events when token volume is high.
            if kind == "token" and self.sequence >= self.settings.max_events - 8:
                raise RuntimeError("stream_event_limit")
            if self.sequence >= self.settings.max_events:
                raise RuntimeError("execution_event_limit")
            self.sequence += 1
            event = {
                "trace_id": self.trace_id,
                "tenant_id": self.tenant_id,
                "sequence": self.sequence,
                "type": kind,
                "ts": utcnow(),
                "payload": payload,
            }
            await self.repo.append(event)
            if self.queue is not None and not (self.disconnected and self.disconnected.is_set()):
                await self.queue.put({"event": kind, "id": str(self.sequence), "data": payload})

    async def token(self, node_id: str, text: str) -> None:
        size = self.settings.event_text_chunk_characters
        for offset in range(0, len(text), size):
            await self.emit("token", {"node_id": node_id, "text": text[offset : offset + size]})
