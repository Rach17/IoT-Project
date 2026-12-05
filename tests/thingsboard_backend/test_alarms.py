"""ThingsBoard raises the Threshold Alarms and Trend Alarms of the contract (issue #10).

Needs ThingsBoard up: `docker compose --profile thingsboard up -d --wait`, and the tenant login
from .env (`uv run --env-file .env pytest -m integration tests/thingsboard_backend`). Provisions
st-01 to st-03, writes the starting thresholds over the Customer's current ones, and leaves the
Acceleration Factor at 1. Takes about two minutes.
"""

import time
from pathlib import Path

import httpx
import pytest
import yaml

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
CASES = yaml.safe_load((ROOT / "config" / "severity-cases.yaml").read_text())
COMPLIANT = {"temperature": 20.0, "ph": 7.0, "turbidity": 1.0}


def send(client: httpx.Client, station_id: str, **values: float) -> None:
    """One Telemetry Message over ThingsBoard's HTTP device API, stamped now."""
    response = client.post(
        f"/api/v1/{station_id}/telemetry",
        json={"ts": int(time.time() * 1000), "values": {**COMPLIANT, **values}},
    )
    response.raise_for_status()


def active_alarms(client: httpx.Client, station_id: str) -> dict[str, dict]:
    """The Station's active Alarms by type; fails if a type has more than one."""
    device = client.get("/api/tenant/devices", params={"deviceName": station_id}).json()
    alarms = client.get(
        f"/api/alarm/DEVICE/{device['id']['id']}",
        params={"searchStatus": "ACTIVE", "pageSize": 100, "page": 0},
    ).json()["data"]
    types = [alarm["type"] for alarm in alarms]
    assert len(types) == len(set(types)), f"more than one active Alarm of a type: {types}"
    return {alarm["type"]: alarm for alarm in alarms}


def severity_of(alarm: dict | None) -> str:
    return "compliant" if alarm is None else alarm["severity"].lower()


@pytest.fixture(scope="module")
def provisioned(live_thingsboard, provision_live):
    provision_live(stations=3, acceleration_factor=1)
    yield live_thingsboard
    provision_live(stations=3, acceleration_factor=1)


@pytest.mark.parametrize("parameter", ["temperature", "ph", "turbidity"])
def test_the_threshold_alarm_follows_every_severity_case(provisioned, parameter):
    client, alarm_type = provisioned, f"{parameter} threshold"
    send(client, "st-01")
    results, ids = [], []
    for case in CASES[parameter]:
        send(client, "st-01", **{parameter: case["value"]})
        # ThingsBoard handles Readings asynchronously, and two sent close together may update
        # the Alarm in either order. Wait until this Reading is handled before sending the next:
        # the Alarm then carries its value, or is gone.
        # Usually about 0.15 s; right after provisioning it can take seconds.
        deadline = time.monotonic() + 15
        while True:
            alarm = active_alarms(client, "st-01").get(alarm_type)
            handled = (
                alarm is None
                if case["severity"] == "compliant"
                else alarm is not None and alarm["details"].get("value") == case["value"]
            )
            if handled or time.monotonic() > deadline:
                break
            time.sleep(0.1)
        if alarm is None:
            # Nothing to see when it was Compliant already; give the Reading time to pass.
            time.sleep(0.5)
        results.append((case["value"], severity_of(alarm)))
        ids.append(alarm and alarm["id"]["id"])

    assert results == [(case["value"], case["severity"]) for case in CASES[parameter]]
    # While the Parameter is not Compliant, its Severity changes within the same Alarm.
    runs, current = [], []
    for alarm_id in ids:
        if alarm_id is None:
            runs, current = runs + ([current] if current else []), []
        else:
            current.append(alarm_id)
    runs += [current] if current else []
    assert all(len(set(run)) == 1 for run in runs), ids


def test_a_threshold_changed_at_runtime_applies_to_the_next_reading(provisioned):
    client = provisioned
    customer = client.get("/api/tenant/customers", params={"customerTitle": "Water quality"}).json()
    attributes = f"/api/plugins/telemetry/CUSTOMER/{customer['id']['id']}/attributes/SERVER_SCOPE"
    send(client, "st-03", temperature=13.0)
    time.sleep(1)
    assert severity_of(active_alarms(client, "st-03").get("temperature threshold")) == "warning"

    client.post(attributes, json={"temperature_warning_below": 12}).raise_for_status()
    try:
        send(client, "st-03", temperature=13.0)
        time.sleep(1)
        assert "temperature threshold" not in active_alarms(client, "st-03")
    finally:
        client.post(attributes, json={"temperature_warning_below": 15}).raise_for_status()


def send_for(client, station_id, seconds, temperature):
    """Send at 5 msg/s for `seconds`; `temperature` gives the value from the elapsed seconds."""
    start = time.monotonic()
    while (elapsed := time.monotonic() - start) < seconds:
        send(client, station_id, temperature=temperature(elapsed))
        time.sleep(0.2)


def test_a_trend_alarm_opens_on_a_fast_rise_and_clears_when_it_stops(provisioned, provision_live):
    client = provisioned
    # At factor 60 the window is 15 real seconds, and a slope needs 12 of them.
    provision_live(stations=3, acceleration_factor=60)
    # 6 °C per Scenario hour, three times the Trend rate, and still Compliant.
    rate_per_second = 6 / 60

    send_for(client, "st-02", 16, lambda _: 20.0)
    assert "temperature trend" not in active_alarms(client, "st-02")

    send_for(client, "st-02", 16, lambda elapsed: 20.0 + rate_per_second * elapsed)
    opened = active_alarms(client, "st-02")
    peak = 20.0 + rate_per_second * 16

    send_for(client, "st-02", 18, lambda _: peak)
    cleared = active_alarms(client, "st-02")

    assert opened["temperature trend"]["severity"] == "WARNING"
    # Every Parameter is now steady, so no Trend Alarm is left, whatever an earlier run opened.
    assert not [kind for kind in cleared if kind.endswith(" trend")]
