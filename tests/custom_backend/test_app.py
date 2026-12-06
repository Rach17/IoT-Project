"""The Custom Backend's interface: ingestion over HTTP and MQTT, broadcast, read API, Alarms.

These run the app without PostgreSQL or a broker, on an in-memory store with the same interface.
"""

import json
import threading
from pathlib import Path

import anyio
import pytest
from fastapi.testclient import TestClient

from contracts import load_thresholds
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


THRESHOLDS = load_thresholds(Path(__file__).parents[2] / "config" / "thresholds.yaml")


def make_app(store=None, **kwargs):
    return create_app(MemoryStore() if store is None else store, thresholds=THRESHOLDS, **kwargs)


@pytest.fixture
def client():
    with TestClient(make_app()) as client:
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
    app = make_app(mqtt=mqtt_source(publishes, start))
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
    app = make_app(FailingOnceStore(), mqtt=mqtt_source(publishes, start))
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


def test_a_threshold_alarm_is_listed_from_opening_to_clearing(client):
    post_all(client, [at(1) | {"ph": 6.2}, at(2) | {"ph": 5.5}])
    [opened] = client.get("/api/alarms").json()

    assert opened["station_id"] == "st-01"
    assert (opened["parameter"], opened["kind"]) == ("ph", "threshold")
    assert opened["severity"] == "critical"
    assert (opened["opened_at"], opened["updated_at"]) == (at(1)["ts"], at(2)["ts"])
    assert opened["cleared_at"] is None

    post_all(client, [at(3)])
    [cleared] = client.get("/api/alarms").json()

    assert cleared["id"] == opened["id"]
    assert cleared["cleared_at"] == at(3)["ts"]
    assert client.get("/api/alarms", params={"active": True}).json() == []


def test_alarms_are_listed_most_recently_opened_first_and_by_station(client):
    post_all(
        client,
        [at(1) | {"turbidity": 9.0}, at(2, "st-02") | {"ph": 9.5}, at(3) | {"temperature": 31.0}],
    )

    listed = client.get("/api/alarms").json()
    of_st_01 = client.get("/api/alarms", params={"station_id": "st-01"}).json()

    assert [alarm["parameter"] for alarm in listed] == ["temperature", "ph", "turbidity"]
    assert [alarm["parameter"] for alarm in of_st_01] == ["temperature", "turbidity"]


def test_the_starting_thresholds_are_served(client):
    assert client.get("/api/thresholds").json() == THRESHOLDS.model_dump(mode="json")


def changed_thresholds(**temperature_warning) -> dict:
    document = THRESHOLDS.model_dump(mode="json")
    document["temperature"]["warning"] |= temperature_warning
    return document


def test_a_threshold_changed_at_runtime_applies_from_the_next_reading(client):
    post_all(client, [at(1) | {"temperature": 24.0}])
    assert client.get("/api/alarms").json() == []

    response = client.put("/api/thresholds", json=changed_thresholds(above=22))
    post_all(client, [at(2) | {"temperature": 24.0}])

    assert response.status_code == 200
    assert client.get("/api/thresholds").json() == changed_thresholds(above=22)
    [opened] = client.get("/api/alarms").json()
    assert (opened["parameter"], opened["severity"]) == ("temperature", "warning")


@pytest.mark.parametrize(
    "document",
    [
        changed_thresholds(above=35),  # Warning would start after Critical
        THRESHOLDS.model_dump(mode="json") | {"trend_window_minutes": 0},
        THRESHOLDS.model_dump(mode="json") | {"humidity": {}},
    ],
    ids=["critical-before-warning", "empty-window", "unknown-parameter"],
)
def test_impossible_thresholds_are_refused_and_the_old_ones_kept(client, document):
    response = client.put("/api/thresholds", json=document)

    assert response.status_code == 422
    assert client.get("/api/thresholds").json() == THRESHOLDS.model_dump(mode="json")


def test_thresholds_and_active_alarms_outlive_a_restart():
    store = MemoryStore()
    with TestClient(make_app(store)) as client:
        client.put("/api/thresholds", json=changed_thresholds(above=22))
        post_all(client, [at(1) | {"temperature": 24.0}])

    with TestClient(make_app(store)) as client:
        assert client.get("/api/thresholds").json() == changed_thresholds(above=22)
        post_all(client, [at(2) | {"temperature": 21.0}])
        [cleared] = client.get("/api/alarms").json()

    assert cleared["opened_at"] == at(1)["ts"]
    assert cleared["cleared_at"] == at(2)["ts"]


class FailingAlarmStore(MemoryStore):
    """A database that cannot keep Alarms."""

    async def save_alarms(self, alarms):
        raise ConnectionError("database restarting")


def test_a_telemetry_message_is_kept_and_broadcast_even_if_its_alarm_cannot_be_kept():
    with (
        TestClient(make_app(FailingAlarmStore())) as client,
        client.websocket_connect("/ws/telemetry") as subscriber,
    ):
        response = client.post("/api/telemetry", json=MESSAGE | {"ph": 5.0})

        assert response.status_code == 204
        assert subscriber.receive_json() == MESSAGE | {"ph": 5.0}


def test_the_dashboard_is_served_at_the_root(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "<title>Water quality" in response.text


def test_the_dashboards_script_and_stylesheet_are_served(client):
    page = client.get("/").text
    for path, media_type in (("dashboard.js", "javascript"), ("dashboard.css", "text/css")):
        assert f'"{path}"' in page
        response = client.get(f"/{path}")
        assert response.status_code == 200
        assert media_type in response.headers["content-type"]
