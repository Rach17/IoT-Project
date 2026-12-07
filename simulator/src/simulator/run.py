"""A run: Stations sending on a schedule, every send written to the sent-log (ADR 0005)."""

import asyncio
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from contracts import (
    Backend,
    NetworkProfile,
    Protocol,
    SentRecord,
    TelemetryMessage,
    Variant,
    station_ids,
)
from simulator.encoders import ENCODERS, Encoded
from simulator.scenario import Scenario
from simulator.station import Station
from simulator.transports import TIMEOUT_S, HttpTransport, MqttTransport, SendError

Transport = HttpTransport | MqttTransport

_QOS: dict[Variant, int] = {"qos0": 0, "qos1": 1}
# How late a send may be, in send intervals, and still keep its place in the schedule.
_LATE_TOLERANCE = 0.1


@dataclass(frozen=True)
class RunConfig:
    backend: Backend
    protocol: Protocol
    variant: Variant
    host: str
    port: int
    rate: float = 5.0  # Telemetry Messages per second and Station
    stations: int = 1
    first_station: int = 1  # the number of the first Station's id, st-01 by default
    count: int = 300  # Telemetry Messages per Station
    seed: int = 0
    acceleration_factor: float = 1.0
    network_profile: NetworkProfile = "ideal"
    timeout_s: float = TIMEOUT_S
    # Time left after the last send for held or resent packets to leave (ADR 0004).
    linger_s: float = 5.0


@dataclass
class Summary:
    attempted: int = 0  # every send that is in the sent-log
    failed: int = 0
    # Of the slowest Station, in Telemetry Messages per second; below the asked rate if sends fell
    # behind. None with a single one per Station.
    achieved_rate: float | None = None

    def add_send(self, error: str | None) -> None:
        self.attempted += 1
        self.failed += error is not None

    def add_station_rate(self, rate: float) -> None:
        self.achieved_rate = min(rate, self.achieved_rate or rate)


def _transport(config: RunConfig, station_id: str) -> Transport:
    if config.protocol == "http":
        return HttpTransport(
            f"http://{config.host}:{config.port}",
            keepalive=config.variant == "keepalive",
            timeout=config.timeout_s,
        )
    return MqttTransport(
        config.host,
        config.port,
        qos=_QOS[config.variant],
        client_id=station_id,
        username=ENCODERS[config.backend].mqtt_username(station_id),
        timeout=config.timeout_s,
    )


class _SentLog:
    def __init__(self, config: RunConfig, file: TextIO) -> None:
        self.config = config
        self._file = file
        self.summary = Summary()

    def write(self, message: TelemetryMessage, encoded: Encoded, error: str | None) -> None:
        record = SentRecord(
            station_id=message.station_id,
            seq=message.seq,
            ts=message.ts,
            backend=self.config.backend,
            protocol=self.config.protocol,
            variant=self.config.variant,
            network_profile=self.config.network_profile,
            bytes=len(encoded.body),
            ok=error is None,
            error=error,
        )
        self._file.write(record.model_dump_json() + "\n")
        self.summary.add_send(error)


async def _send(
    transport: Transport, message: TelemetryMessage, log: _SentLog, not_ready: str | None
) -> None:
    """Send once and log the outcome. With `not_ready`, there is nothing to send on: log why."""
    encoded = ENCODERS[log.config.backend].encode(message)
    if not_ready is not None:
        log.write(message, encoded, not_ready)
        return
    try:
        await transport.send(encoded)
    except SendError as error:
        log.write(message, encoded, str(error))
    except Exception as error:
        # A bug, which stops the run, but the send was tried and belongs in the sent-log.
        log.write(message, encoded, repr(error))
        raise
    except asyncio.CancelledError:
        log.write(message, encoded, "interrupted")
        raise
    else:
        log.write(message, encoded, None)


async def _drive(
    station: Station, transport: Transport, config: RunConfig, start: float, log: _SentLog
) -> None:
    """Send one Station's Telemetry Messages, the first one at `start` on the loop's clock.

    `ts` is stamped just before the send, so a Station that has fallen behind does not count its
    waiting as End-to-end Latency. A late send also moves the rest of the schedule, so that lost
    time is not made up in a burst.
    """
    loop = asyncio.get_running_loop()
    interval = 1 / config.rate
    due = first = last = start
    async with asyncio.TaskGroup() as publishes:
        for seq in range(config.count):
            await asyncio.sleep(max(0.0, due - loop.time()))
            # Before `ts`, so that connecting again is not counted.
            not_ready = None
            try:
                await transport.ready()
            except SendError as error:
                not_ready = str(error)
            message = station.next_message(
                elapsed_s=seq / config.rate, ts=time.time_ns() // 1_000_000
            )
            last = loop.time()
            if seq == 0:
                first = last
            if last - due > _LATE_TOLERANCE * interval:
                due = last
            due += interval
            send = _send(transport, message, log, not_ready)
            if transport.overlapping:
                publishes.create_task(send)
            else:
                await send
    if config.count > 1:
        log.summary.add_station_rate((config.count - 1) / (last - first))


async def run(config: RunConfig, scenario: Scenario, log_path: Path) -> Summary:
    """Raises `SendError` if a broker cannot be reached at the start, and `FileExistsError`
    rather than overwrite a sent-log.
    """
    if log_path.exists():
        raise FileExistsError(f"{log_path} already exists")
    stations = station_ids(config.stations, first=config.first_station)
    async with AsyncExitStack() as stack:
        # MQTT connects here, before the schedule starts. HTTP connects with its first request.
        transports = [
            await stack.enter_async_context(_transport(config, station_id))
            for station_id in stations
        ]
        log_path.parent.mkdir(parents=True, exist_ok=True)
        # Line buffered: what was sent stays on disk if the process is killed.
        with log_path.open("x", encoding="utf-8", buffering=1) as file:
            log = _SentLog(config, file)
            start = asyncio.get_running_loop().time()
            async with asyncio.TaskGroup() as group:
                for index, (station_id, transport) in enumerate(
                    zip(stations, transports, strict=True)
                ):
                    station = Station(
                        station_id,
                        scenario,
                        seed=config.seed,
                        acceleration_factor=config.acceleration_factor,
                    )
                    # Stations are spread over one interval instead of sending in bursts.
                    offset = index / (config.rate * config.stations)
                    group.create_task(_drive(station, transport, config, start + offset, log))
        await asyncio.sleep(config.linger_s)
    return log.summary
