"""Where the Custom Backend keeps Telemetry Messages, Alarms and the current thresholds."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from importlib import resources
from typing import Protocol
from uuid import UUID

import asyncpg

from contracts import TelemetryMessage, Thresholds
from custom_backend.alarms import Alarm


class Store(Protocol):
    async def open(self) -> None: ...

    async def close(self) -> None: ...

    async def add(self, message: TelemetryMessage) -> bool:
        """Keep a Telemetry Message; False if it is already kept (a resent QoS 1 publish).

        The same `seq` with another `ts` is another run's message, and is kept too.
        """
        ...

    async def latest(self) -> list[TelemetryMessage]:
        """The most recent Telemetry Message of each Station, by station id."""
        ...

    async def history(
        self, station_id: str, *, since: int | None, limit: int
    ) -> list[TelemetryMessage]:
        """A Station's most recent Telemetry Messages from `since` (epoch ms), in time order."""
        ...

    async def save_alarms(self, alarms: Sequence[Alarm]) -> None:
        """Keep each Alarm in its current state, replacing what was kept under its id."""
        ...

    async def alarms(
        self, *, active: bool | None = None, station_id: str | None = None, limit: int | None = None
    ) -> list[Alarm]:
        """Alarms, most recently opened first: only active or only cleared ones if `active` says."""
        ...

    async def thresholds(self) -> Thresholds | None:
        """The current thresholds, or None if none were ever kept."""
        ...

    async def save_thresholds(self, thresholds: Thresholds) -> None: ...


def _selected(
    alarms: list[Alarm], *, active: bool | None, station_id: str | None, limit: int | None
) -> list[Alarm]:
    selected = [
        alarm
        for alarm in alarms
        if (active is None or (alarm.cleared_at is None) == active)
        and (station_id is None or alarm.station_id == station_id)
    ]
    selected.sort(key=lambda alarm: (alarm.opened_at, str(alarm.id)), reverse=True)
    return selected[:limit]


class MemoryStore:
    """A Store without a database, for tests."""

    def __init__(self) -> None:
        self._messages: dict[tuple[str, int, int], TelemetryMessage] = {}
        self._alarms: dict[UUID, Alarm] = {}
        self._thresholds: Thresholds | None = None

    async def open(self) -> None:
        pass

    async def close(self) -> None:
        pass

    async def add(self, message: TelemetryMessage) -> bool:
        key = (message.station_id, message.seq, message.ts)
        if key in self._messages:
            return False
        self._messages[key] = message
        return True

    async def latest(self) -> list[TelemetryMessage]:
        latest: dict[str, TelemetryMessage] = {}
        for message in self._messages.values():
            kept = latest.get(message.station_id)
            if kept is None or (message.ts, message.seq) > (kept.ts, kept.seq):
                latest[message.station_id] = message
        return [latest[station_id] for station_id in sorted(latest)]

    async def history(
        self, station_id: str, *, since: int | None, limit: int
    ) -> list[TelemetryMessage]:
        messages = sorted(
            (
                message
                for message in self._messages.values()
                if message.station_id == station_id and (since is None or message.ts >= since)
            ),
            key=lambda message: (message.ts, message.seq),
        )
        return messages[-limit:] if limit else []

    async def save_alarms(self, alarms: Sequence[Alarm]) -> None:
        for alarm in alarms:
            self._alarms[alarm.id] = alarm

    async def alarms(
        self, *, active: bool | None = None, station_id: str | None = None, limit: int | None = None
    ) -> list[Alarm]:
        return _selected(
            list(self._alarms.values()), active=active, station_id=station_id, limit=limit
        )

    async def thresholds(self) -> Thresholds | None:
        return self._thresholds

    async def save_thresholds(self, thresholds: Thresholds) -> None:
        self._thresholds = thresholds


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
# Columns in the Telemetry Message's order, with ts back in epoch milliseconds. EXTRACT gives an
# exact numeric, so no millisecond is lost to floating point.
_COLUMNS = """station_id, seq, (EXTRACT(EPOCH FROM ts) * 1000)::bigint AS ts,
    temperature, ph, turbidity"""


def _timestamp(epoch_ms: int) -> datetime:
    # Exact: a float of seconds could round a millisecond away.
    return _EPOCH + timedelta(milliseconds=epoch_ms)


def _message(row: asyncpg.Record) -> TelemetryMessage:
    return TelemetryMessage(**dict(row))


def _epoch_ms(column: str) -> str:
    return f"(EXTRACT(EPOCH FROM {column}) * 1000)::bigint AS {column}"


_ALARM_COLUMNS = ", ".join(
    ["id", "station_id", "parameter", "kind", "severity"]
    + [_epoch_ms(column) for column in ("opened_at", "updated_at", "cleared_at")]
)


class PostgresStore:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn
        self._pool: asyncpg.Pool | None = None

    @property
    def pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("the store is not open")
        return self._pool

    async def open(self) -> None:
        self._pool = await asyncpg.create_pool(self._dsn, min_size=1, max_size=10)
        schema = resources.files("custom_backend").joinpath("schema.sql").read_text()
        await self._pool.execute(schema)

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def add(self, message: TelemetryMessage) -> bool:
        stored = await self.pool.fetchval(
            """INSERT INTO telemetry_message (station_id, seq, ts, temperature, ph, turbidity)
            VALUES ($1, $2, $3, $4, $5, $6)
            ON CONFLICT DO NOTHING
            RETURNING true""",
            message.station_id,
            message.seq,
            _timestamp(message.ts),
            message.temperature,
            message.ph,
            message.turbidity,
        )
        return bool(stored)

    async def latest(self) -> list[TelemetryMessage]:
        rows = await self.pool.fetch(
            f"""SELECT DISTINCT ON (station_id) {_COLUMNS} FROM telemetry_message
            ORDER BY station_id, telemetry_message.ts DESC, seq DESC"""
        )
        return [_message(row) for row in rows]

    async def history(
        self, station_id: str, *, since: int | None, limit: int
    ) -> list[TelemetryMessage]:
        rows = await self.pool.fetch(
            f"""SELECT {_COLUMNS} FROM telemetry_message
            WHERE station_id = $1 AND ($2::timestamptz IS NULL OR telemetry_message.ts >= $2)
            ORDER BY telemetry_message.ts DESC, seq DESC
            LIMIT $3""",
            station_id,
            None if since is None else _timestamp(since),
            limit,
        )
        return [_message(row) for row in reversed(rows)]

    async def save_alarms(self, alarms: Sequence[Alarm]) -> None:
        await self.pool.executemany(
            """INSERT INTO alarm (id, station_id, parameter, kind, severity, opened_at, updated_at,
                cleared_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            ON CONFLICT (id) DO UPDATE SET severity = EXCLUDED.severity,
                updated_at = EXCLUDED.updated_at, cleared_at = EXCLUDED.cleared_at""",
            [
                (
                    alarm.id,
                    alarm.station_id,
                    alarm.parameter.value,
                    alarm.kind.value,
                    alarm.severity.value,
                    _timestamp(alarm.opened_at),
                    _timestamp(alarm.updated_at),
                    None if alarm.cleared_at is None else _timestamp(alarm.cleared_at),
                )
                for alarm in alarms
            ],
        )

    async def alarms(
        self, *, active: bool | None = None, station_id: str | None = None, limit: int | None = None
    ) -> list[Alarm]:
        rows = await self.pool.fetch(
            f"""SELECT {_ALARM_COLUMNS} FROM alarm
            WHERE ($1::boolean IS NULL OR (alarm.cleared_at IS NULL) = $1)
                AND ($2::text IS NULL OR station_id = $2)
            ORDER BY alarm.opened_at DESC, id::text DESC
            LIMIT $3""",
            active,
            station_id,
            limit,
        )
        return [Alarm(**dict(row)) for row in rows]

    async def thresholds(self) -> Thresholds | None:
        document = await self.pool.fetchval("SELECT document FROM thresholds")
        return None if document is None else Thresholds.model_validate_json(document)

    async def save_thresholds(self, thresholds: Thresholds) -> None:
        await self.pool.execute(
            """INSERT INTO thresholds (document) VALUES ($1::jsonb)
            ON CONFLICT (only_row) DO UPDATE SET document = EXCLUDED.document""",
            thresholds.model_dump_json(),
        )
