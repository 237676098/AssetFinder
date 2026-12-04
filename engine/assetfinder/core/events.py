import asyncio
import logging
import threading
from typing import AsyncIterator

logger = logging.getLogger(__name__)

MAX_QUEUE_SIZE = 1000


class EventBus:
    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queues: set[asyncio.Queue] = set()
        self._lock = threading.Lock()

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def publish(self, event_type: str, payload: dict) -> None:
        event = {"type": event_type, "data": payload}
        loop = self._loop
        if loop is None:
            logger.debug("Event dropped before loop bind: %s", event_type)
            return
        with self._lock:
            queues = list(self._queues)
        for queue in queues:
            loop.call_soon_threadsafe(self._offer, queue, event)

    @staticmethod
    def _offer(queue: asyncio.Queue, event: dict) -> None:
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            logger.warning("SSE subscriber queue full; dropping event %s", event["type"])

    async def stream(self) -> AsyncIterator[dict]:
        queue: asyncio.Queue = asyncio.Queue(maxsize=MAX_QUEUE_SIZE)
        with self._lock:
            self._queues.add(queue)
        try:
            while True:
                yield await queue.get()
        finally:
            with self._lock:
                self._queues.discard(queue)