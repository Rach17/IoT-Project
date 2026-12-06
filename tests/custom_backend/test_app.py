"""The Custom Backend's interface: ingestion over HTTP and MQTT, broadcast, read API.

These run the app without PostgreSQL or a broker, on an in-memory store with the same interface.
"""

import json
import threading

import anyio
import pytest
from fastapi.testclient import TestClient

from custom_backend.app import create_app
from custom_backend.store import MemoryStore

MESSAGE = {
    "station_id": "st-01",
    "seq": 7,
    "ts": 1_765_000_000_000,
    "temperature": 18.5,
    "ph": 7.2,
    "turbidity": 1.3,
}


@pytest.fixture
def client():
    with TestClient(create_app(MemoryStore())) as client:
        yield client


def test_a_posted_telemetry_message_is_broadcast_to_subscribers(client):
    with client.websocket_connect("/ws/telemetry") as subscriber:
        response = client.post("/api/telemetry", json=MESSAGE)
        assert response.status_code == 204
        assert subscriber.receive_json() == MESSAGE


def test_a_resent_telemetry_message_is_broadcast_once(client):
    following = at(8)
    with client.websocket_connect("/ws/telemetry") as subscriber:
        for message in (MESSAGE, MESSAGE, following):
            assert client.post("/api/telemetry", json=message).status_code == 204
        assert subscriber.receive_json() == MESSAGE
        assert subscriber.receive_json() == following


def post_all(client, messages):
    for message in messages:
        assert client.post("/api/telemetry", json=message).status_code == 204


def at(seq: int, station_id: str = "st-01") -> dict:
    return MESSAGE | {"station_id": station_id, "seq": seq, "ts": MESSAGE["ts"] + 200 * seq}


def test_the_latest_telemetry_message_of_each_station_is_listed(client):
    post_all(client, [at(1, "st-02"), at(1), at(3), at(2), at(2, "st-02")])
    assert client.get("/api/stations").json() == [at(3), at(2, "st-02")]


def test_a_stations_history_comes_in_time_order_from_a_given_ts(client):
    post_all(client, [at(4), at(1), at(1, "st-02"), at(3), at(2)])
    response = client.get("/api/stations/st-01/telemetry", params={"since": at(2)["ts"]})
    assert response.json() == [at(2), at(3), at(4)]


def test_a_stations_history_is_cut_to_the_most_recent_messages_asked_for(client):
    post_all(client, [at(seq) for seq in range(5)])
    response = client.get("/api/stations/st-01/telemetry", params={"limit": 2})
    assert response.json() == [at(3), at(4)]


def test_a_station_that_sent_nothing_has_an_empty_history(client):
    assert client.get("/api/stations/st-09/telemetry").json() == []


def mqtt_source(publishes: list[tuple[str, bytes]], start: threading.Event):
    """Stands for the broker: hands over the publishes once the test is subscribed."""

    async def source():
        await anyio.to_thread.run_sync(start.wait)
        for publish in publishes:
            yield publish
        await anyio.sleep_forever()

    return source


def test_telemetry_messages_published_over_mqtt_are_broadcast_and_bad_ones_dropped():
    following = at(8)
    publishes = [
        ("stations/st-01/telemetry", json.dumps(MESSAGE).encode()),
        ("stations/st-02/telemetry", json.dumps(MESSAGE).encode()),  # not its own topic
        ("stations/st-01/telemetry", b"{"),
        ("stations/st-01/telemetry", json.dumps(MESSAGE | {"ph": -1.0}).encode()),
        ("stations/st-01/telemetry", json.dumps(following).encode()),
    ]
    start = threading.Event()
    app = create_app(MemoryStore(), mqtt=mqtt_source(publishes, start))
    with TestClient(app) as client, client.websocket_connect("/ws/telemetry") as subscriber:
        start.set()
        assert subscriber.receive_json() == MESSAGE
        assert subscriber.receive_json() == following


class FailingOnceStore(MemoryStore):
    """A database that fails one write, as during a restart."""

    def __init__(self) -> None:
        super().__init__()
        self.failed = False

    async def add(self, message):
        if not self.failed:
            self.failed = True
            raise ConnectionError("database restarting")
        return await super().add(message)


def test_mqtt_ingestion_goes_on_after_the_store_fails_once():
    publishes = [
        ("stations/st-01/telemetry", json.dumps(at(1)).encode()),
        ("stations/st-01/telemetry", json.dumps(at(2)).encode()),
    ]
    start = threading.Event()
    app = create_app(FailingOnceStore(), mqtt=mqtt_source(publishes, start))
    with TestClient(app) as client, client.websocket_connect("/ws/telemetry") as subscriber:
        start.set()
        assert subscriber.receive_json() == at(2)


@pytest.mark.parametrize(
    "body",
    [
        MESSAGE | {"ph": 15.0},
        MESSAGE | {"ts": 1_765_000_000},  # seconds, not milliseconds
        MESSAGE | {"humidity": 40.0},
        {key: value for key, value in MESSAGE.items() if key != "seq"},
        "not json",
    ],
    ids=["impossible-ph", "ts-in-seconds", "unknown-field", "missing-seq", "not-json"],
)
def test_an_invalid_telemetry_message_is_refused_and_not_broadcast(client, body):
    with client.websocket_connect("/ws/telemetry") as subscriber:
        if isinstance(body, str):
            response = client.post("/api/telemetry", content=body)
        else:
            response = client.post("/api/telemetry", json=body)
        assert response.status_code == 422
        client.post("/api/telemetry", json=MESSAGE)
        assert subscriber.receive_json() == MESSAGE
