"""Each Network Profile adds its delay to what leaves the simulator's container (ADR 0004).

Pings the container's gateway: only the way out is delayed, so the round trip is the profile's
one-way delay. Needs the Docker daemon, which builds the image, but no Backend.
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


@pytest.fixture(scope="module")
def image():
    subprocess.run(["docker", "compose", "build", "simulator"], cwd=ROOT, check=True)


def round_trips_ms(profile: str) -> list[float]:
    ping = f"ping -n -c {PINGS} -i 0.1 -W 2 $(ip route show default | cut -d' ' -f3)"
    result = subprocess.run(
        ["docker", "compose", "run", "--rm", "--no-deps", "simulator", "sh", "-c", ping],
        cwd=ROOT,
        env={**os.environ, "NETWORK_PROFILE": profile},
        capture_output=True,
        text=True,
    )
    assert result.returncode in (0, 1), result.stderr  # 1: some pings lost
    assert f"NETWORK_PROFILE={profile}" in result.stderr
    return [float(ms) for ms in re.findall(r"time=([\d.]+) ms", result.stdout)]


@pytest.mark.integration
@pytest.mark.parametrize("profile", EXPECTED_MS)
def test_each_profile_delays_the_uplink_by_its_delay(image, profile):
    round_trips = round_trips_ms(profile)

    low, high = EXPECTED_MS[profile]
    assert len(round_trips) >= PINGS * 0.75
    assert low <= statistics.median(round_trips) <= high
