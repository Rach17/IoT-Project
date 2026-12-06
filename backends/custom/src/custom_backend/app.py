"""The Custom Backend's web service: ingestion, WebSocket broadcast, read API and Alarms."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated

import anyio
from fastapi import FastAPI, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from contracts import TelemetryMessage, Thresholds, routes
from custom_backend.alarms import Alarm, AlarmEngine
from custom_backend.broadcast import Broadcaster
from custom_backend.store import Store

log = logging.getLogger(__name__)

# Telemetry Messages a history request returns: by default an hour at 5 msg/s, at most 50 Stations'
# full measurement runs.
DEFAULT_HISTORY = 18_000
MAX_HISTORY = 100_000
DEFAULT_ALARMS = 1_000
MAX_ALARMS = 10_000

# The static web dashboard, served at the root.
DASHBOARD = Path(__file__).parent / "dashboard"

# Where MQTT publishes come from: (topic, payload) pairs, for as long as the app runs.
MqttSource = Callable[[], AsyncIterator[tuple[str, bytes]]]


def parse(body: bytes) -> TelemetryMessage:
    """The one validation of both protocols, so they accept the same Telemetry Messages."""
    return TelemetryMessage.model_validate_json(body)


class AlarmKeeper:
    """The Alarm rules, fed with each new Telemetry Message, and what they decided, kept."""

    def __init__(
        self, store: Store, *, starting_thresholds: Thresholds, acceleration_factor: float
    ) -> None:
        self._store = store
        self._starting_thresholds = starting_thresholds
        self._acceleration_factor = acceleration_factor
        self._engine: AlarmEngine | None = None
        # Keeps the Store's writes in the order the rules decided them, so an older state of an
        # Alarm never overwrites a newer one.
        self._lock = asyncio.Lock()

    @property
    def engine(self) -> AlarmEngine:
        if self._engine is None:
            raise RuntimeError("the Alarm rules are not started")
        return self._engine

    async def start(self) -> None:
        """Take up the kept thresholds and active Alarms, or keep the starting thresholds."""
        thresholds = await self._store.thresholds()
        if thresholds is None:
            thresholds = self._starting_thresholds
            await self._store.save_thresholds(thresholds)
        self._engine = AlarmEngine(
            thresholds,
            acceleration_factor=self._acceleration_factor,
            active=await self._store.alarms(active=True),
        )

    async def evaluate(self, message: TelemetryMessage) -> None:
        async with self._lock:
            changed = self.engine.evaluate(message)
            if not changed:
                return
            try:
                await self._store.save_alarms(changed)
            except Exception:
                # The rules have moved on; the Store catches up the next time each Alarm changes.
                log.exception("could not keep %d Alarm changes", len(changed))

    async def set_thresholds(self, thresholds: Thresholds) -> None:
        async with self._lock:
            await self._store.save_thresholds(thresholds)
            self.engine.thresholds = thresholds


class Ingestor:
    """Stores a Telemetry Message and, the first time it arrives, broadcasts it and checks it."""

    def __init__(self, store: Store, broadcaster: Broadcaster, alarms: AlarmKeeper) -> None:
        self._store = store
        self._broadcaster = broadcaster
        self._alarms = alarms

    async def ingest(self, message: TelemetryMessage) -> None:
        if await self._store.add(message):
            # Broadcast first: End-to-end Latency is measured through it (ADR 0002).
            self._broadcaster.publish(message.model_dump_json())
            await self._alarms.evaluate(message)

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


def create_app(
    store: Store,
    *,
    thresholds: Thresholds,
    acceleration_factor: float = 1.0,
    mqtt: MqttSource | None = None,
) -> FastAPI:
    """`thresholds` are the starting ones, used only if the Store keeps none yet."""
    broadcaster = Broadcaster()
    alarms = AlarmKeeper(
        store, starting_thresholds=thresholds, acceleration_factor=acceleration_factor
    )
    ingestor = Ingestor(store, broadcaster, alarms)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await store.open()
        await alarms.start()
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

    @app.get("/api/alarms")
    async def list_alarms(
        active: Annotated[bool | None, Query(description="only active, or only cleared")] = None,
        station_id: str | None = None,
        limit: Annotated[int, Query(ge=1, le=MAX_ALARMS)] = DEFAULT_ALARMS,
    ) -> list[Alarm]:
        """Alarms, most recently opened first."""
        return await store.alarms(active=active, station_id=station_id, limit=limit)

    @app.get("/api/thresholds")
    async def get_thresholds() -> Thresholds:
        return alarms.engine.thresholds

    @app.put("/api/thresholds")
    async def put_thresholds(thresholds: Thresholds) -> Thresholds:
        """Replace every threshold; the Alarm rules apply them from the next Reading."""
        await alarms.set_thresholds(thresholds)
        return thresholds

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.websocket("/ws/telemetry")
    async def telemetry_feed(websocket: WebSocket) -> None:
        # Subscribed before the handshake completes, so that anything broadcast once the client
        # sees it accepted is not missed.
        with broadcaster.subscribe() as subscription:
            await websocket.accept()
            # A task group, not bare asyncio tasks, so that cancelling the handler (a server
            # shutting down, a test client leaving) reaches both halves and ends them together.
            async with anyio.create_task_group() as group:

                async def send() -> None:
                    with suppress(WebSocketDisconnect):
                        while (text := await subscription.next()) is not None:
                            await websocket.send_text(text)
                        # 1013 "try again later": this subscriber fell behind and missed messages.
                        await websocket.close(code=1013, reason="fell behind")
                    group.cancel_scope.cancel()

                async def until_closed() -> None:
                    # Notices a client that leaves while nothing is broadcast, so its subscription
                    # does not wait for the next message to end. What it sends is ignored.
                    while (await websocket.receive())["type"] != "websocket.disconnect":
                        pass
                    group.cancel_scope.cancel()

                group.start_soon(send)
                group.start_soon(until_closed)

    # Mounted last, so the routes above are matched first.
    app.mount("/", StaticFiles(directory=DASHBOARD, html=True), name="dashboard")
    return app
