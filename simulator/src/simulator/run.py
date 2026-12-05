"""A run: Stations sending on a schedule, every send written to the sent-log (ADR 0005)."""

import asyncio
import time
from contextlib import AsyncExitStack, suppress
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
)
from simulator.encoders import Encoded, encode, mqtt_username
from simulator.scenario import Scenario
from simulator.station import Station
from simulator.transports import TIMEOUT_S, HttpTransport, MqttTransport, SendError

Transport = HttpTransport | MqttTransport


@dataclass(frozen=True)
class RunConfig:
    backend: Backend
    protocol: Protocol
    variant: Variant
    host: str
    port: int
    rate: float = 5.0  # Telemetry Messages per second and Station
    stations: int = 1
    count: int = 300  # Telemetry Messages per Station
    seed: int = 0
    acceleration_factor: float = 1.0
    network_profile: NetworkProfile = "ideal"
    timeout_s: float = TIMEOUT_S
    # Time left after the last send for held or resent packets to leave (ADR 0004).
    linger_s: float = 5.0


@dataclass
class Summary:
    sent: int = 0
    failed: int = 0
    # Of the slowest Station, in messages per second; below the asked rate if sends fell behind.
    # None with a single message per Station.
    achieved_rate: float | None = None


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
        qos=int(config.variant.removeprefix("qos")),
        client_id=station_id,
        username=mqtt_username(config.backend, station_id),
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
            bytes=len(encoded.payload),
            ok=error is None,
            error=error,
        )
        self._file.write(record.model_dump_json() + "\n")
        self.summary.sent += 1
        self.summary.failed += error is not None


async def _send(transport: Transport, message: TelemetryMessage, log: _SentLog) -> None:
    encoded = encode(log.config.backend, message)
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
    waiting as End-to-end Latency.
    """
    loop = asyncio.get_running_loop()
    first = last = start
    async with asyncio.TaskGroup() as publishes:
        for seq in range(config.count):
            await asyncio.sleep(max(0.0, start + seq / config.rate - loop.time()))
            # Before `ts`, so that connecting again is not counted. A failure shows in `send`.
            with suppress(SendError):
                await transport.ready()
            message = station.next_message(
                elapsed_s=seq / config.rate, ts=time.time_ns() // 1_000_000
            )
            last = loop.time()
            if seq == 0:
                first = last
            send = _send(transport, message, log)
            if transport.overlapping:
                publishes.create_task(send)
            else:
                await send
    if config.count > 1:
        rate = (config.count - 1) / (last - first)
        log.summary.achieved_rate = min(rate, log.summary.achieved_rate or rate)


async def run(config: RunConfig, scenario: Scenario, log_path: Path) -> Summary:
    """Raises `SendError` if a broker cannot be reached at the start, and `FileExistsError`
    rather than overwrite a sent-log.
    """
    if log_path.exists():
        raise FileExistsError(f"{log_path} already exists")
    station_ids = [f"st-{number:02d}" for number in range(1, config.stations + 1)]
    async with AsyncExitStack() as stack:
        # MQTT connects here, before the schedule starts. HTTP connects with its first request.
        transports = [
            await stack.enter_async_context(_transport(config, station_id))
            for station_id in station_ids
        ]
        log_path.parent.mkdir(parents=True, exist_ok=True)
        # Line buffered: what was sent stays on disk if the process is killed.
        with log_path.open("x", encoding="utf-8", buffering=1) as file:
            log = _SentLog(config, file)
            start = asyncio.get_running_loop().time()
            async with asyncio.TaskGroup() as group:
                for index, (station_id, transport) in enumerate(
                    zip(station_ids, transports, strict=True)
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
