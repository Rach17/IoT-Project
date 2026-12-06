"""Hands each stored Telemetry Message to every WebSocket subscriber (ADR 0002)."""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager

# Telemetry Messages a subscriber may fall behind by before it is dropped: ingestion never waits
# for a slow client, and a client that misses messages must know it did.
QUEUE_SIZE = 10_000


class Subscription:
    def __init__(self) -> None:
        self._queue: asyncio.Queue[str | None] = asyncio.Queue(QUEUE_SIZE)

    async def next(self) -> str | None:
        """The next Telemetry Message as JSON, or None once the subscriber has fallen behind."""
        return await self._queue.get()

    def offer(self, text: str) -> bool:
        """Queue a message; False, with the end mark queued, if the subscriber is too far behind."""
        try:
            self._queue.put_nowait(text)
        except asyncio.QueueFull:
            # Room is made for the end mark by dropping what the subscriber has not read.
            while not self._queue.empty():
                self._queue.get_nowait()
            self._queue.put_nowait(None)
            return False
        return True


class Broadcaster:
    def __init__(self) -> None:
        self._subscriptions: set[Subscription] = set()

    @contextmanager
    def subscribe(self) -> Iterator[Subscription]:
        subscription = Subscription()
        self._subscriptions.add(subscription)
        try:
            yield subscription
        finally:
            self._subscriptions.discard(subscription)

    def publish(self, text: str) -> None:
        for subscription in list(self._subscriptions):
            if not subscription.offer(text):
                self._subscriptions.discard(subscription)
