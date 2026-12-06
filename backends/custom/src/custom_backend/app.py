"""The Custom Backend's web service: ingestion, WebSocket broadcast and read API."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from typing import Annotated

from fastapi import FastAPI, Query, Request, Response, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from contracts import TelemetryMessage, routes
from custom_backend.broadcast import Broadcaster
from custom_backend.store import Store

log = logging.getLogger(__name__)

# Telemetry Messages a history request returns: by default an hour at 5 msg/s, at most 50 Stations'
# full measurement runs.
DEFAULT_HISTORY = 18_000
MAX_HISTORY = 100_000

# Where MQTT publishes come from: (topic, payload) pairs, for as long as the app runs.
MqttSource = Callable[[], AsyncIterator[tuple[str, bytes]]]


def parse(body: bytes) -> TelemetryMessage:
    """The one validation of both protocols, so they accept the same Telemetry Messages."""
    return TelemetryMessage.model_validate_json(body)


class Ingestor:
    """Stores a Telemetry Message and, the first time it arrives, broadcasts it."""

    def __init__(self, store: Store, broadcaster: Broadcaster) -> None:
        self._store = store
        self._broadcaster = broadcaster

    async def ingest(self, message: TelemetryMessage) -> None:
        if await self._store.add(message):
            self._broadcaster.publish(message.model_dump_json())

    async def ingest_publish(self, topic: str, payload: bytes) -> None:
        """Ingest an MQTT publish; drop it, with a warning, if it is not a valid one."""
        try:
            message = parse(payload)
        except ValidationError as error:
            log.warning("dropped a publish on %s: %s", topic, error)
            return
        if topic != routes.telemetry_topic(message.station_id):
            log.warning("dropped a publish of %s on %s", message.station_id, topic)
            return
        await self.ingest(message)

    async def consume(self, source: MqttSource) -> None:
        async for topic, payload in source():
            try:
                await self.ingest_publish(topic, payload)
            except Exception:
                # That publish is lost, but MQTT ingestion goes on, as HTTP's does after a 500.
                log.exception("could not store a publish on %s", topic)


def create_app(store: Store, *, mqtt: MqttSource | None = None) -> FastAPI:
    broadcaster = Broadcaster()
    ingestor = Ingestor(store, broadcaster)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await store.open()
        consumer = asyncio.create_task(ingestor.consume(mqtt)) if mqtt else None
        try:
            yield
        finally:
            if consumer is not None:
                consumer.cancel()
                with suppress(asyncio.CancelledError):
                    await consumer
            await store.close()

    app = FastAPI(title="Custom Backend", lifespan=lifespan)

    @app.post(routes.CUSTOM_HTTP_PATH, status_code=204)
    async def post_telemetry(request: Request) -> Response:
        try:
            message = parse(await request.body())
        except ValidationError as error:
            return Response(error.json(), status_code=422, media_type="application/json")
        await ingestor.ingest(message)
        return Response(status_code=204)

    @app.get("/api/stations")
    async def latest_per_station() -> list[TelemetryMessage]:
        return await store.latest()

    @app.get("/api/stations/{station_id}/telemetry")
    async def station_history(
        station_id: str,
        since: Annotated[int | None, Query(description="epoch ms, included")] = None,
        limit: Annotated[int, Query(ge=1, le=MAX_HISTORY)] = DEFAULT_HISTORY,
    ) -> list[TelemetryMessage]:
        return await store.history(station_id, since=since, limit=limit)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.websocket("/ws/telemetry")
    async def telemetry_feed(websocket: WebSocket) -> None:
        await websocket.accept()
        with broadcaster.subscribe() as subscription:

            async def send() -> None:
                while (text := await subscription.next()) is not None:
                    await websocket.send_text(text)
                # 1013 "try again later": this subscriber fell behind and missed messages.
                await websocket.close(code=1013, reason="fell behind")

            async def until_closed() -> None:
                # Notices a client that leaves while nothing is broadcast, so its subscription
                # does not wait for the next message to end. What it sends is ignored.
                while (await websocket.receive())["type"] != "websocket.disconnect":
                    pass

            tasks = {asyncio.create_task(send()), asyncio.create_task(until_closed())}
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            for task in done:
                if not task.cancelled() and isinstance(task.exception(), WebSocketDisconnect):
                    continue
                task.result()

    return app
