"""Each Backend raises the Alarms each Scenario is written for, and no others (issue #18).

For each Backend in turn: stop every Backend, bring this one up with ACCELERATION_FACTOR=60 (and
provision ThingsBoard), play the three Scenarios side by side over MQTT, one Station each
(st-41 nominal, st-42 turbidity spike, st-43 thermal drift and acidification), and poll the
Backend's active Alarms every second. Before and after, a short nominal run clears every Alarm of
those Stations, so that none is left over from an earlier run, nor left for the load test. Then
the Backend is brought up again with the factor from the environment, ready for measurement runs.

An Alarm that opens and clears between two polls is not seen: Grafana evaluates every 10 s, and a
Warning that lasts 3 s (turbidity on its way up) may never show there.

Needs the Docker daemon and the ports of every Backend; about 6 min per Backend, ThingsBoard's
start-up included. Run it with `uv run --env-file .env pytest -m integration`, naming this file,
and `-k custom` (or `tig`, `thingsboard`) for one Backend.
"""

import os
import subprocess
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

import httpx
import pytest

from contracts import load_thresholds

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
FACTOR = 60
RATE, COUNT = 2, 420  # 210 s of real time: pH goes Critical after about 186 s
FIRST_STATION = 41
SCENARIOS = {
    "st-41": "nominal",
    "st-42": "turbidity-spike",
    "st-43": "thermal-drift-acidification",
}
# A Trend window at factor 60 lasts 15 s: past it, the next run's slopes see none of the reset's
# Readings.
WINDOW_S = load_thresholds(ROOT / "config" / "thresholds.yaml").trend_window_minutes * 60 / FACTOR


class Alarm(NamedTuple):
    """An active Alarm as every Backend shows it."""

    station: str
    parameter: str
    kind: str  # threshold or trend
    severity: str


@dataclass
class Observation:
    """The active Alarms, polled while the Scenarios play."""

    seen: dict[Alarm, float] = field(default_factory=dict)  # each Alarm state, first seen at
    last: set[Alarm] = field(default_factory=set)  # once the Scenarios are over

    def of(self, station: str) -> set[Alarm]:
        return {alarm for alarm in self.seen if alarm.station == station}

    def last_of(self, station: str) -> set[Alarm]:
        return {alarm for alarm in self.last if alarm.station == station}

    def first(self, station: str, parameter: str, kind: str) -> float:
        return min(
            at
            for alarm, at in self.seen.items()
            if (alarm.station, alarm.parameter, alarm.kind) == (station, parameter, kind)
        )


def environment(factor: float | None) -> dict[str, str]:
    """The environment with this acceleration factor, or with the one from .env."""
    env = {**os.environ}
    if factor is not None:
        env["ACCELERATION_FACTOR"] = str(factor)
    return env


def bring_up(profile: str, *, factor: float | None) -> None:
    compose = ["docker", "compose", "--profile"]
    subprocess.run([*compose, "*", "down"], cwd=ROOT, check=True)
    subprocess.run(
        [*compose, profile, "up", "-d", "--wait", "--build"],
        cwd=ROOT,
        env=environment(factor),
        check=True,
    )


def provision_thingsboard(*, factor: float | None) -> None:
    subprocess.run(
        ["uv", "run", "thingsboard-provision"], cwd=ROOT, env=environment(factor), check=True
    )


def custom_alarms() -> Callable[[], set[Alarm]]:
    client = httpx.Client(base_url="http://127.0.0.1:8000", timeout=5)
    # A threshold changed at runtime earlier would change what the Scenarios raise.
    starting = load_thresholds(ROOT / "config" / "thresholds.yaml")
    client.put("/api/thresholds", json=starting.model_dump(mode="json")).raise_for_status()

    def active() -> set[Alarm]:
        response = client.get("/api/alarms", params={"active": "true", "limit": 1000})
        response.raise_for_status()
        return {
            Alarm(a["station_id"], a["parameter"], a["kind"], a["severity"])
            for a in response.json()
        }

    return active


def tig_alarms() -> Callable[[], set[Alarm]]:
    client = httpx.Client(
        base_url="http://127.0.0.1:3000",
        auth=(os.environ["TIG_ADMIN_USER"], os.environ["TIG_ADMIN_PASSWORD"]),
        timeout=5,
    )

    def active() -> set[Alarm]:
        response = client.get("/api/prometheus/grafana/api/v1/rules")
        response.raise_for_status()
        alarms = set()
        for group in response.json()["data"]["groups"]:
            for rule in group["rules"]:
                parameter, kind = rule["name"].split()
                for alert in rule["alerts"]:
                    if alert["state"] == "Alerting":
                        station = alert["labels"]["station_id"]
                        severity = alert["annotations"]["severity"]
                        alarms.add(Alarm(station, parameter, kind, severity))
        return alarms

    return active


def thingsboard_alarms() -> Callable[[], set[Alarm]]:
    provision_thingsboard(factor=FACTOR)
    client = httpx.Client(base_url="http://127.0.0.1:8080", timeout=5)
    tenant = {
        "username": os.environ["THINGSBOARD_TENANT_USER"],
        "password": os.environ["THINGSBOARD_TENANT_PASSWORD"],
    }
    login = client.post("/api/auth/login", json=tenant)
    login.raise_for_status()
    client.headers["X-Authorization"] = f"Bearer {login.json()['token']}"
    devices = {}
    for station in SCENARIOS:
        device = client.get("/api/tenant/devices", params={"deviceName": station})
        device.raise_for_status()
        devices[station] = device.json()["id"]["id"]

    def active() -> set[Alarm]:
        alarms = set()
        for station, device in devices.items():
            response = client.get(
                f"/api/alarm/DEVICE/{device}",
                params={"searchStatus": "ACTIVE", "pageSize": 100, "page": 0},
            )
            response.raise_for_status()
            for alarm in response.json()["data"]:
                parameter, kind = alarm["type"].split()
                alarms.add(Alarm(station, parameter, kind, alarm["severity"].lower()))
        return alarms

    return active


# Each Backend's Compose profile has its name.
BACKENDS = {"custom": custom_alarms, "tig": tig_alarms, "thingsboard": thingsboard_alarms}


def simulator(backend: str, run_id: str, *arguments: str) -> subprocess.Popen:
    command = ["uv", "run", "simulator", "--backend", backend, "--protocol", "mqtt"]
    command += ["--rate", str(RATE), "--linger", "1", "--run-id", run_id, *arguments]
    return subprocess.Popen(command, cwd=ROOT, env=environment(FACTOR))


def ours(alarms: set[Alarm]) -> set[Alarm]:
    return {alarm for alarm in alarms if alarm.station in SCENARIOS}


def clear(backend: str, active: Callable[[], set[Alarm]], label: str) -> None:
    """Send nominal Readings from every Station until none has an active Alarm."""
    run_id = f"{time.strftime('%Y%m%dT%H%M%S')}-scenario-{backend}-{label}"
    reset = simulator(
        backend,
        run_id,
        *("--stations", str(len(SCENARIOS)), "--first-station", str(FIRST_STATION)),
        *("--count", str(round(2 * WINDOW_S * RATE))),
    )
    assert reset.wait() == 0
    deadline = time.monotonic() + 60
    while (left := ours(active())) and time.monotonic() < deadline:
        time.sleep(1)
    assert not left, f"Alarms still active after a nominal run: {left}"


def play(backend: str, active: Callable[[], set[Alarm]]) -> Observation:
    clear(backend, active, "before")
    time.sleep(WINDOW_S + 1)  # so that no Trend window still holds the reset's Readings
    stamp = time.strftime("%Y%m%dT%H%M%S")
    simulators = [
        simulator(
            backend,
            f"{stamp}-scenario-{backend}-{station}",
            *("--scenario", scenario, "--first-station", station.removeprefix("st-")),
            *("--count", str(COUNT)),
        )
        for station, scenario in SCENARIOS.items()
    ]
    start = time.monotonic()
    observation = Observation()
    try:
        while any(s.poll() is None for s in simulators):
            elapsed = time.monotonic() - start
            for alarm in ours(active()):
                observation.seen.setdefault(alarm, elapsed)
            time.sleep(1)
        # Grafana evaluates every 10 s: give the last Readings time to count.
        time.sleep(12)
        observation.last = ours(active())
    finally:
        for s in simulators:
            if s.poll() is None:
                s.kill()
    assert [s.returncode for s in simulators] == [0, 0, 0]
    clear(backend, active, "after")  # no Critical Alarm left for the load test's Stations
    return observation


@pytest.fixture(scope="module", params=list(BACKENDS))
def observed(request) -> Iterator[Observation]:
    backend = request.param
    bring_up(backend, factor=FACTOR)
    try:
        yield play(backend, BACKENDS[backend]())
    finally:
        bring_up(backend, factor=None)
        if backend == "thingsboard":
            provision_thingsboard(factor=None)


def test_nominal_raises_no_alarm(observed):
    assert observed.of("st-41") == set()


def test_turbidity_spike_goes_warning_and_critical_with_a_trend_alarm_then_clears(observed):
    assert observed.of("st-42") == {
        Alarm("st-42", "turbidity", "threshold", "warning"),
        Alarm("st-42", "turbidity", "threshold", "critical"),
        Alarm("st-42", "turbidity", "trend", "warning"),
    }
    assert observed.last_of("st-42") == set()


def test_thermal_drift_raises_trend_alarms_before_threshold_alarms_that_go_critical(observed):
    expected = {
        Alarm("st-43", parameter, kind, severity)
        for parameter in ("temperature", "ph")
        for kind, severity in (
            ("trend", "warning"),
            ("threshold", "warning"),
            ("threshold", "critical"),
        )
    }
    assert observed.of("st-43") == expected
    for parameter in ("temperature", "ph"):
        assert observed.first("st-43", parameter, "trend") < observed.first(
            "st-43", parameter, "threshold"
        )
        assert Alarm("st-43", parameter, "threshold", "critical") in observed.last
