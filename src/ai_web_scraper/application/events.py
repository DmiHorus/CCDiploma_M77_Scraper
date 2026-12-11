from __future__ import annotations

import asyncio
from collections import defaultdict

from ai_web_scraper.application.dto import ProgressEvent


class EventHub:
    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self._queues: dict[str, list[asyncio.Queue[ProgressEvent | None]]] = defaultdict(list)
        self._history: dict[str, list[ProgressEvent]] = defaultdict(list)

    def publish(self, event: ProgressEvent) -> None:
        self._history[event.job_id].append(event)
        loop = self.loop
        if loop is None:
            self._put(event)
            return
        loop.call_soon_threadsafe(self._put, event)

    def _put(self, event: ProgressEvent) -> None:
        for queue in list(self._queues.get(event.job_id, [])):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                continue

    def history(self, job_id: str) -> list[ProgressEvent]:
        return list(self._history.get(job_id, []))

    def subscribe(self, job_id: str) -> asyncio.Queue[ProgressEvent | None]:
        queue: asyncio.Queue[ProgressEvent | None] = asyncio.Queue(maxsize=256)
        self._queues[job_id].append(queue)
        for event in self.history(job_id):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                break
        return queue

    def unsubscribe(self, job_id: str, queue: asyncio.Queue[ProgressEvent | None]) -> None:
        listeners = self._queues.get(job_id) or []
        if queue in listeners:
            listeners.remove(queue)

    def close(self, job_id: str) -> None:
        def _close() -> None:
            for queue in list(self._queues.get(job_id, [])):
                try:
                    queue.put_nowait(None)
                except asyncio.QueueFull:
                    pass

        loop = self.loop
        if loop is None:
            _close()
            return
        loop.call_soon_threadsafe(_close)
