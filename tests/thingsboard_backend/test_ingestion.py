"""A simulator run shows up in ThingsBoard, over each protocol variant (issue #9).

Needs ThingsBoard up: `docker compose --profile thingsboard up -d --wait`, and the tenant login
from .env (`uv run --env-file .env pytest -m integration tests/thingsboard_backend`). Provisions
st-01 and st-02 itself, which leaves the other Stations as they are, but writes the starting
thresholds and an Acceleration Factor of 1 over the Customer's current ones.
"""

import os
import time
from pathlib import Path

import httpx
import pytest

from contracts import SentRecord, load_thresholds, station_ids
from simulator import cli as simulator
from thingsboard_backend import provision as provisioning

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
URL = "http://localhost:8080"
STATIONS = 2
COUNT = 5
KEYS = ("seq", "temperature", "ph", "turbidity")


@pytest.fixture(scope="module")
def tenant() -> dict[str, str]:
    try:
        return {
            "username": os.environ["THINGSBOARD_TENANT_USER"],
            "password": os.environ["THINGSBOARD_TENANT_PASSWORD"],
        }
    except KeyError as missing:
        pytest.skip(f"{missing.args[0]} is not set: run pytest with `uv run --env-file .env`")


@pytest.fixture(scope="module")
def thingsboard(tenant):
    """ThingsBoard's REST API, logged in as the tenant administrator."""
    with httpx.Client(base_url=URL, timeout=10) as client:
        try:
            login = client.post("/api/auth/login", json=tenant)
        except httpx.TransportError:
            pytest.skip(f"ThingsBoard is not up at {URL}")
        assert login.is_success, f"ThingsBoard refused the tenant login: {login.text}"
        client.headers["X-Authorization"] = f"Bearer {login.json()['token']}"
        yield client


@pytest.fixture(scope="module")
def provisioned(thingsboard):
    with pytest.MonkeyPatch.context() as env:
        env.setenv("ACCELERATION_FACTOR", "1")
        thresholds = str(ROOT / "config" / "thresholds.yaml")
        arguments = ["--url", URL, "--stations", str(STATIONS), "--thresholds", thresholds]
        assert provisioning.main(arguments) == 0


def test_the_stations_customer_holds_the_starting_thresholds(thingsboard, provisioned):
    customer = thingsboard.get(
        "/api/tenant/customers", params={"customerTitle": provisioning.CUSTOMER_TITLE}
    ).json()
    stored = thingsboard.get(
        f"/api/plugins/telemetry/CUSTOMER/{customer['id']['id']}/values/attributes/SERVER_SCOPE"
    ).json()

    expected = provisioning.threshold_attributes(
        load_thresholds(ROOT / "config" / "thresholds.yaml"), acceleration_factor=1
    )
    assert {a["key"]: a["value"] for a in stored} == expected


def stored_readings(client: httpx.Client, station_id: str, start: int, end: int) -> set[tuple]:
    device = client.get("/api/tenant/devices", params={"deviceName": station_id}).json()
    series = client.get(
        f"/api/plugins/telemetry/DEVICE/{device['id']['id']}/values/timeseries",
        params={
            "keys": ",".join(KEYS),
            "startTs": start,
            "endTs": end + 1,
            "limit": 10_000,
            "useStrictDataTypes": "true",
        },
    ).json()
    by_ts: dict[int, dict] = {}
    for key, points in series.items():
        for point in points:
            by_ts.setdefault(point["ts"], {})[key] = point["value"]
    return {(station_id, ts, *(values.get(key) for key in KEYS)) for ts, values in by_ts.items()}


@pytest.mark.parametrize(
    ("protocol", "variant"),
    [("mqtt", "qos1"), ("mqtt", "qos0"), ("http", "keepalive"), ("http", "new_connection")],
)
def test_every_reading_sent_is_stored_on_its_stations_device(
    thingsboard, provisioned, tmp_path, monkeypatch, protocol, variant
):
    monkeypatch.delenv("NETWORK_PROFILE", raising=False)
    monkeypatch.setenv("ACCELERATION_FACTOR", "1")
    run_id = f"thingsboard-{protocol}-{variant}"
    exit_code = simulator.main(
        [
            *("--backend", "thingsboard", "--protocol", protocol, "--variant", variant),
            *("--stations", str(STATIONS), "--count", str(COUNT), "--rate", "10"),
            *("--linger", "1", "--run-id", run_id, "--runs-dir", str(tmp_path)),
        ]
    )
    assert exit_code == 0

    sent = [
        SentRecord.model_validate_json(line)
        for line in (tmp_path / run_id / "sent.jsonl").read_text().splitlines()
    ]
    assert len(sent) == STATIONS * COUNT
    start, end = min(r.ts for r in sent), max(r.ts for r in sent)
    expected = {(r.station_id, r.ts, r.seq) for r in sent}

    # ThingsBoard stores asynchronously: give it a few seconds.
    deadline = time.monotonic() + 15
    while True:
        stored = set().union(
            *(stored_readings(thingsboard, s, start, end) for s in station_ids(STATIONS))
        )
        if {row[:3] for row in stored} == expected or time.monotonic() > deadline:
            break
        time.sleep(0.5)

    assert {row[:3] for row in stored} == expected
    # Every Reading arrived whole, with numbers, not strings.
    assert all(isinstance(value, int | float) for row in stored for value in row[3:])
