"""The PostgreSQL Store keeps what the in-memory one does.

Starts the Custom Backend's database (`custom-db`) and works in a database of its own beside the
Backend's, which it empties first. Run it with `uv run --env-file .env pytest -m integration`,
naming this file.
"""

import asyncio
import os
import subprocess
from pathlib import Path

import asyncpg
import pytest

from contracts import TelemetryMessage
from custom_backend.store import PostgresStore

ROOT = Path(__file__).resolve().parents[2]
TS = 1_765_000_000_123  # not a whole second, so a lost millisecond shows


def message(seq: int, station_id: str = "st-01", ts: int | None = None) -> TelemetryMessage:
    return TelemetryMessage(
        station_id=station_id,
        seq=seq,
        ts=TS + 200 * seq if ts is None else ts,
        temperature=18.25,
        ph=7.125,
        turbidity=0.1 + seq,
    )


def dsn(database: str) -> str:
    user = os.environ.get("CUSTOM_DB_USER", "water_quality")
    password = os.environ.get("CUSTOM_DB_PASSWORD", "water_quality")
    return f"postgresql://{user}:{password}@127.0.0.1:5432/{database}"


async def fresh_database() -> str:
    name = os.environ.get("CUSTOM_DB_NAME", "water_quality")
    test_name = f"{name}_test"
    connection = await asyncpg.connect(dsn(name))
    try:
        await connection.execute(f"DROP DATABASE IF EXISTS {test_name} WITH (FORCE)")
        await connection.execute(f"CREATE DATABASE {test_name}")
    finally:
        await connection.close()
    return dsn(test_name)


@pytest.fixture(scope="module")
def database() -> str:
    subprocess.run(["docker", "compose", "up", "-d", "--wait", "custom-db"], cwd=ROOT, check=True)
    return asyncio.run(fresh_database())


async def with_store(database: str, body) -> None:
    store = PostgresStore(database)
    await store.open()
    try:
        async with store.pool.acquire() as connection:
            await connection.execute("TRUNCATE telemetry_message")
        await body(store)
    finally:
        await store.close()


pytestmark = pytest.mark.integration


def test_a_telemetry_message_comes_back_as_it_was_sent(database):
    async def body(store: PostgresStore) -> None:
        assert await store.add(message(0))
        assert await store.history("st-01", since=None, limit=10) == [message(0)]

    asyncio.run(with_store(database, body))


def test_a_resent_telemetry_message_is_kept_once_but_another_runs_is_kept(database):
    async def body(store: PostgresStore) -> None:
        assert await store.add(message(0))
        assert not await store.add(message(0))
        assert await store.add(message(0, ts=TS + 60_000))  # same seq, a later run
        assert len(await store.history("st-01", since=None, limit=10)) == 2

    asyncio.run(with_store(database, body))


def test_latest_and_history(database):
    async def body(store: PostgresStore) -> None:
        for sent in [message(1, "st-02"), message(1), message(3), message(2), message(2, "st-02")]:
            await store.add(sent)
        assert await store.latest() == [message(3), message(2, "st-02")]
        since = message(2).ts
        assert await store.history("st-01", since=since, limit=10) == [message(2), message(3)]
        assert await store.history("st-01", since=None, limit=1) == [message(3)]
        assert await store.history("st-09", since=None, limit=10) == []

    asyncio.run(with_store(database, body))


def test_the_schema_is_created_once_and_kept(database):
    async def body(store: PostgresStore) -> None:
        await store.add(message(0))
        again = PostgresStore(database)
        await again.open()  # a restart: the schema is there already
        try:
            assert await again.latest() == [message(0)]
        finally:
            await again.close()

    asyncio.run(with_store(database, body))
