"""How to get a run's Telemetry Messages back from each Backend (ADR 0002).

A source does two things: `listen` records an `Arrival` the moment a Telemetry Message is seen,
and `held` lists what the Backend stores once the run is over. Custom and ThingsBoard push over a
WebSocket. TIG has no push path, so it is polled, and the latency it gives is only as fine as the
polling interval and includes the query's own duration.
"""

import asyncio
import contextlib
import csv
import io
import json
import time
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Protocol

import httpx
import websockets

from bench.analysis import Arrival, Key
from contracts import station_ids

POLL_INTERVAL_S = 0.1


class Source(Protocol):
    async def listen(self, arrivals: list[Arrival], ready: asyncio.Event) -> None:
        """Run until cancelled. Sets `ready` once nothing sent from now on can be missed."""

    async def held(self, start_ms: int) -> set[Key]:
        """What the Backend holds with a `ts` from `start_ms`."""


def now_ms() -> float:
    return time.time() * 1000


class CustomSource:
    def __init__(self, host: str, port: int, stations: int) -> None:
        self.host, self.port, self.stations = host, port, stations

    async def listen(self, arrivals: list[Arrival], ready: asyncio.Event) -> None:
        async with websockets.connect(f"ws://{self.host}:{self.port}/ws/telemetry") as socket:
            ready.set()
            async for text in socket:
                received = now_ms()
                message = json.loads(text)
                arrivals.append(
                    Arrival(message["station_id"], message["seq"], message["ts"], received)
                )

    async def held(self, start_ms: int) -> set[Key]:
        keys: set[Key] = set()
        async with httpx.AsyncClient(base_url=f"http://{self.host}:{self.port}") as client:
            for station in station_ids(self.stations):
                response = await client.get(
                    f"/api/stations/{station}/telemetry",
                    params={"since": start_ms, "limit": 100_000},
                )
                response.raise_for_status()
                keys.update((station, row["seq"], row["ts"]) for row in response.json())
        return keys


def thingsboard_subscription(token: str, device_ids: list[str]) -> dict:
    """The WebSocket command that subscribes to the latest `seq` of these devices. ThingsBoard 4.x
    takes a typed `cmds` list, and closes the socket on the older `entityDataCmds` field."""
    seq = {"type": "TIME_SERIES", "key": "seq"}
    query = {
        "entityFilter": {"type": "entityList", "entityType": "DEVICE", "entityList": device_ids},
        "pageLink": {"pageSize": 1000, "page": 0},
        "entityFields": [{"type": "ENTITY_FIELD", "key": "name"}],
        "latestValues": [seq],
    }
    return {
        "authCmd": {"cmdId": 0, "token": token},
        "cmds": [{"type": "ENTITY_DATA", "cmdId": 1, "query": query, "latestCmd": {"keys": [seq]}}],
    }


def thingsboard_updates(message: dict, names: dict[str, str]) -> list[Key]:
    """(station, seq, ts) of each Telemetry Message in one WebSocket message of the `ENTITY_DATA`
    subscription.

    `names` maps a device's id to its name, which is its Station id. The latest value of `seq` is
    in `latest.TIME_SERIES.seq`, stamped with the Telemetry Message's own `ts`.
    """
    found = []
    for entity in message.get("update") or []:
        station = names.get(entity["entityId"]["id"])
        seq = entity.get("latest", {}).get("TIME_SERIES", {}).get("seq")
        if station is not None and seq and seq.get("value") not in (None, ""):
            found.append((station, int(float(seq["value"])), int(seq["ts"])))
    return found


class ThingsBoardSource:
    def __init__(
        self,
        host: str,
        port: int,
        stations: int,
        user: str,
        password: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base = f"{host}:{port}"
        self.stations, self.user, self.password = stations, user, password
        self.names: dict[str, str] = {}  # device id -> name
        self._token = ""
        self._transport = transport

    @contextlib.asynccontextmanager
    async def _login(self) -> AsyncIterator[httpx.AsyncClient]:
        """A client logged in as the tenant administrator; it also finds the Stations' devices."""
        # Entered before its first request: httpx refuses to enter a client that has sent one.
        async with httpx.AsyncClient(
            base_url=f"http://{self.base}", timeout=30, transport=self._transport
        ) as client:
            await self._authenticate(client)
            yield client

    async def _authenticate(self, client: httpx.AsyncClient) -> None:
        if not self._token:
            login = await client.post(
                "/api/auth/login", json={"username": self.user, "password": self.password}
            )
            login.raise_for_status()
            self._token = login.json()["token"]
        client.headers["X-Authorization"] = f"Bearer {self._token}"
        if not self.names:
            wanted = set(station_ids(self.stations))
            page = await client.get("/api/tenant/devices", params={"pageSize": 1000, "page": 0})
            page.raise_for_status()
            self.names = {
                device["id"]["id"]: device["name"]
                for device in page.json()["data"]
                if device["name"] in wanted
            }
            if len(self.names) != len(wanted):
                raise RuntimeError("ThingsBoard lacks some Stations: run thingsboard-provision")

    async def listen(self, arrivals: list[Arrival], ready: asyncio.Event) -> None:
        async with self._login():
            pass  # only for the token and the Stations' device ids, which the socket needs
        command = thingsboard_subscription(self._token, list(self.names))
        async with websockets.connect(f"ws://{self.base}/api/ws") as socket:
            await socket.send(json.dumps(command))
            # The first frame is the snapshot of the latest values, before any update.
            await socket.recv()
            ready.set()
            async for text in socket:
                received = now_ms()
                for station, seq, ts in thingsboard_updates(json.loads(text), self.names):
                    arrivals.append(Arrival(station, seq, ts, received))

    async def held(self, start_ms: int) -> set[Key]:
        keys: set[Key] = set()
        async with self._login() as client:
            for device, station in self.names.items():
                response = await client.get(
                    f"/api/plugins/telemetry/DEVICE/{device}/values/timeseries",
                    params={
                        "keys": "seq",
                        "startTs": start_ms,
                        "endTs": int(now_ms()) + 60_000,
                        "limit": 100_000,
                        "agg": "NONE",
                    },
                )
                response.raise_for_status()
                keys.update(
                    (station, int(float(point["value"])), int(point["ts"]))
                    for point in response.json().get("seq", [])
                )
        return keys


def parse_flux_points(text: str) -> set[Key]:
    """(station, seq, ts) from the CSV of a query for the field `seq`."""
    keys: set[Key] = set()
    # One table per series, each with its own header row, separated by blank lines.
    for block in text.strip().split("\r\n\r\n"):
        for row in csv.DictReader(io.StringIO(block)):
            if row.get("_value"):
                moment = datetime.fromisoformat(row["_time"])
                ts = round(moment.timestamp() * 1000)
                keys.add((row["station_id"], int(float(row["_value"])), ts))
    return keys


class TigSource:
    def __init__(self, host: str, port: int, org: str, bucket: str, token: str) -> None:
        self.url = f"http://{host}:{port}"
        self.org, self.bucket, self.token = org, bucket, token

    async def _query(self, client: httpx.AsyncClient, start_ms: int) -> set[Key]:
        flux = (
            f'from(bucket: "{self.bucket}") |> range(start: {start_ms // 1000 - 1}) '
            '|> filter(fn: (r) => r._measurement == "reading" and r._field == "seq") '
            '|> keep(columns: ["_time", "_value", "station_id"])'
        )
        response = await client.post(
            f"{self.url}/api/v2/query",
            params={"org": self.org},
            headers={
                "Authorization": f"Token {self.token}",
                "Content-Type": "application/vnd.flux",
                "Accept": "application/csv",
            },
            content=flux,
        )
        response.raise_for_status()
        return parse_flux_points(response.text)

    async def listen(self, arrivals: list[Arrival], ready: asyncio.Event) -> None:
        start_ms = int(now_ms())
        seen: set[Key] = set()
        async with httpx.AsyncClient(timeout=30) as client:
            ready.set()
            while True:
                keys = await self._query(client, start_ms)
                received = now_ms()
                arrivals.extend(Arrival(*key, received) for key in keys - seen)
                seen |= keys
                await asyncio.sleep(POLL_INTERVAL_S)

    async def held(self, start_ms: int) -> set[Key]:
        async with httpx.AsyncClient(timeout=60) as client:
            return await self._query(client, start_ms)
