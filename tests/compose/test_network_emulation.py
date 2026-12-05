"""Each Network Profile delays and drops what leaves the simulator's container (ADR 0004).

Pings the container's gateway: only the way out is delayed, so the round trip is the profile's
one-way delay, and a lost ping was dropped on the way out. Needs the Docker daemon, which builds
the image, but no Backend.
"""

import os
import re
import statistics
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PINGS = 30

# The median, which ignores the first ping (it waits for ARP, delayed too) and the jitter.
EXPECTED_MS = {"ideal": (0, 5), "4g": (45, 55), "degraded": (198, 210)}

# Enough pings that each range is over 3 standard deviations wide on each side of the expected loss.
LOSS_PINGS = 4000
EXPECTED_LOSS_PERCENT = {"ideal": (0, 0.1), "4g": (0.1, 1.0), "degraded": (4.0, 6.0)}


@pytest.fixture(scope="module")
def image():
    subprocess.run(["docker", "compose", "build", "simulator"], cwd=ROOT, check=True)


def ping(profile: str, count: int, interval_s: float) -> str:
    ping = f"ping -n -c {count} -i {interval_s} -W 2 $(ip route show default | cut -d' ' -f3)"
    result = subprocess.run(
        ["docker", "compose", "run", "--rm", "--no-deps", "simulator", "sh", "-c", ping],
        cwd=ROOT,
        env={**os.environ, "NETWORK_PROFILE": profile},
        capture_output=True,
        text=True,
    )
    assert result.returncode in (0, 1), result.stderr  # 1: some pings lost
    assert f"NETWORK_PROFILE={profile}" in result.stderr
    return result.stdout


def round_trips_ms(profile: str) -> list[float]:
    return [float(ms) for ms in re.findall(r"time=([\d.]+) ms", ping(profile, PINGS, 0.1))]


@pytest.mark.integration
@pytest.mark.parametrize("profile", EXPECTED_MS)
def test_each_profile_delays_the_uplink_by_its_delay(image, profile):
    round_trips = round_trips_ms(profile)

    low, high = EXPECTED_MS[profile]
    assert len(round_trips) >= PINGS * 0.75
    assert low <= statistics.median(round_trips) <= high


@pytest.mark.integration
@pytest.mark.parametrize("profile", EXPECTED_LOSS_PERCENT)
def test_each_profile_drops_its_share_of_the_uplink(image, profile):
    # Runs as root (no ./runs in the test's container), which may ping every 2 ms.
    received = int(re.search(r"(\d+) received", ping(profile, LOSS_PINGS, 0.002)).group(1))

    low, high = EXPECTED_LOSS_PERCENT[profile]
    assert low <= 100 * (LOSS_PINGS - received) / LOSS_PINGS <= high
