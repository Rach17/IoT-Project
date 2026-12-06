"""Grafana raises the Alarms the contract asks for, with the rules it provisions on a fresh start.

Brings the TIG Backend up (stop any other one first), so it needs the Docker daemon and free ports
1883, 8080, 8086 and 3000. Run it with `uv run --env-file .env pytest -m integration`, naming this
file (about 90 s).

The Severity and Trend cases run the provisioned rules' own Flux queries against a scratch bucket,
so they leave no Alarm behind. One test then writes to the real bucket and watches Grafana's Alarm
for a Station open, change Severity within the same Alarm, and clear.
"""

import csv
import io
import os
import subprocess
import time
import uuid
from pathlib import Path

import httpx
import pytest
import yaml

from contracts import Parameter, load_thresholds

ROOT = Path(__file__).resolve().parents[2]
INFLUXDB = "http://127.0.0.1:8086"
GRAFANA = "http://127.0.0.1:3000"
LEVELS = {"compliant": 0.0, "warning": 1.0, "critical": 2.0}
THRESHOLDS = load_thresholds(ROOT / "config" / "thresholds.yaml")
CASES = yaml.safe_load((ROOT / "config" / "severity-cases.yaml").read_text(encoding="utf-8"))
ORG = os.environ.get("INFLUXDB_ORG", "water-quality")
BUCKET = os.environ.get("INFLUXDB_BUCKET", "telemetry")
FACTOR = float(os.environ.get("ACCELERATION_FACTOR", "1"))
influx = httpx.Client(
    base_url=INFLUXDB,
    headers={"Authorization": f"Token {os.environ.get('INFLUXDB_TOKEN', 'local-dev-token')}"},
)
grafana = httpx.Client(
    base_url=GRAFANA,
    auth=(
        os.environ.get("TIG_ADMIN_USER", "admin"),
        os.environ.get("TIG_ADMIN_PASSWORD", "water-quality"),
    ),
)


@pytest.fixture(scope="module")
def tig():
    subprocess.run(
        ["docker", "compose", "--profile", "tig", "up", "-d", "--wait"], cwd=ROOT, check=True
    )


@pytest.fixture
def scratch_bucket(tig):
    """An empty bucket for one test, so that the rules under test see only its Readings."""
    name = f"scratch-{uuid.uuid4().hex[:8]}"
    org_id = influx.get("/api/v2/orgs", params={"org": ORG}).json()["orgs"][0]["id"]
    influx.post("/api/v2/buckets", json={"orgID": org_id, "name": name}).raise_for_status()
    yield name
    bucket_id = influx.get("/api/v2/buckets", params={"name": name}).json()["buckets"][0]["id"]
    influx.delete(f"/api/v2/buckets/{bucket_id}")


def rule_query(uid: str, bucket: str) -> str:
    """The Flux query of a provisioned rule, pointed at another bucket."""
    rule = grafana.get(f"/api/v1/provisioning/alert-rules/{uid}").json()
    return rule["data"][0]["model"]["query"].replace(f'bucket: "{BUCKET}"', f'bucket: "{bucket}"')


def write(bucket: str, parameter: Parameter, points: list[tuple[str, float, float]]) -> None:
    """Points of (station_id, value, epoch seconds)."""
    lines = "\n".join(
        f"reading,station_id={station} {parameter}={value!r} {round(seconds * 1000)}"
        for station, value, seconds in points
    )
    response = influx.post(
        "/api/v2/write",
        params={"org": ORG, "bucket": bucket, "precision": "ms"},
        content=lines,
    )
    response.raise_for_status()


def flux(query: str) -> list[dict[str, str]]:
    response = influx.post(
        "/api/v2/query",
        params={"org": ORG},
        headers={"Content-Type": "application/vnd.flux", "Accept": "application/csv"},
        content=query,
    )
    response.raise_for_status()
    rows = []
    for block in response.text.strip().split("\r\n\r\n"):
        rows += [row for row in csv.DictReader(io.StringIO(block)) if row.get("station_id")]
    return rows


@pytest.mark.integration
@pytest.mark.parametrize("parameter", list(Parameter))
def test_the_threshold_rules_give_the_severity_cases(scratch_bucket, parameter):
    now = time.time()
    cases = CASES[parameter]
    write(scratch_bucket, parameter, [(f"st-{i}", c["value"], now) for i, c in enumerate(cases)])

    levels = {
        row["station_id"]: float(row["_value"])
        for row in flux(rule_query(f"{parameter}-threshold", scratch_bucket))
    }

    assert levels == {f"st-{i}": LEVELS[c["severity"]] for i, c in enumerate(cases)}


def window_seconds() -> float:
    return THRESHOLDS.trend_window_minutes * 60 / FACTOR


def line(rate_per_hour: float, *, span: float) -> list[tuple[float, float]]:
    """Readings of a physical change of `rate_per_hour`, as (value, epoch seconds), covering `span`
    of the window up to now."""
    length = span * window_seconds()
    start = time.time() - length
    steps = 60
    return [
        (10.0 + rate_per_hour * FACTOR / 3600 * (i * length / steps), start + i * length / steps)
        for i in range(steps + 1)
    ]


@pytest.mark.integration
@pytest.mark.parametrize("parameter", list(Parameter))
def test_the_trend_rules_measure_the_slope_in_physical_units_per_hour(scratch_bucket, parameter):
    rate = THRESHOLDS.of(parameter).trend_per_hour
    cases = {
        "rising": (1.5 * rate, 0.9),
        "slow": (0.5 * rate, 0.9),
        "falling": (-1.5 * rate, 0.9),
        "half-full": (3 * rate, 0.5),
    }
    for station, (per_hour, span) in cases.items():
        write(scratch_bucket, parameter, [(station, v, t) for v, t in line(per_hour, span=span)])

    sizes = {
        row["station_id"]: float(row["_value"])
        for row in flux(rule_query(f"{parameter}-trend", scratch_bucket))
    }

    # A Station whose Readings span less than 80 % of the window gets no slope at all.
    assert set(sizes) == {"rising", "slow", "falling"}
    for station, (per_hour, _) in cases.items():
        if station in sizes:
            assert sizes[station] == pytest.approx(abs(per_hour), rel=1e-6)


def alarms_of(station: str) -> list[dict]:
    rules = grafana.get("/api/prometheus/grafana/api/v1/rules").json()["data"]["groups"]
    return [
        alert
        for group in rules
        for rule in group["rules"]
        if rule["name"] == "ph threshold"
        for alert in rule["alerts"]
        if alert["labels"].get("station_id") == station and alert["state"] == "Alerting"
    ]


def wait_for(condition, *, seconds=60):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if result := condition():
            return result
        time.sleep(2)
    return condition()


@pytest.mark.integration
def test_a_threshold_alarm_changes_severity_in_place_and_clears(tig):
    station = f"st-test-{uuid.uuid4().hex[:6]}"
    try:
        check_threshold_alarm_lifecycle(station)
    finally:  # So that the Station does not stay in the dashboard
        influx.post(
            "/api/v2/delete",
            params={"org": ORG, "bucket": BUCKET},
            json={
                "start": "2020-01-01T00:00:00Z",
                "stop": "2100-01-01T00:00:00Z",
                "predicate": f'station_id="{station}"',
            },
        )


def check_threshold_alarm_lifecycle(station: str) -> None:

    write(BUCKET, Parameter.PH, [(station, 5.5, time.time())])  # Critical
    (alarm,) = wait_for(lambda: alarms_of(station))
    assert alarm["annotations"]["severity"] == "critical"

    write(BUCKET, Parameter.PH, [(station, 6.2, time.time())])  # Warning
    alarms = wait_for(
        lambda: [a for a in alarms_of(station) if a["annotations"]["severity"] == "warning"]
    )
    assert len(alarms) == 1  # the same Alarm, not a second one
    assert alarms[0]["activeAt"] == alarm["activeAt"]

    write(BUCKET, Parameter.PH, [(station, 7.0, time.time())])  # Compliant
    assert wait_for(lambda: not alarms_of(station))
