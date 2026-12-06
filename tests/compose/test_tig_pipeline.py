"""A run over each protocol variant ends up in InfluxDB, as one point per Telemetry Message.

Brings the TIG Backend up (stop any other one first), so it needs the Docker daemon and free ports
1883, 8080 and 8086. Run it with `uv run --env-file .env pytest -m integration`, naming this file.
"""

import csv
import io
import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
COUNT = 20
INFLUXDB = "http://127.0.0.1:8086"
VARIANTS = [("mqtt", "qos1"), ("mqtt", "qos0"), ("http", "keepalive"), ("http", "new_connection")]


@pytest.fixture(scope="module")
def tig():
    subprocess.run(
        ["docker", "compose", "--profile", "tig", "up", "-d", "--wait"], cwd=ROOT, check=True
    )


def flux(query: str) -> list[dict[str, str]]:
    response = httpx.post(
        f"{INFLUXDB}/api/v2/query",
        params={"org": os.environ.get("INFLUXDB_ORG", "water-quality")},
        headers={
            "Authorization": f"Token {os.environ.get('INFLUXDB_TOKEN', 'local-dev-token')}",
            "Content-Type": "application/vnd.flux",
            "Accept": "application/csv",
        },
        content=query,
    )
    response.raise_for_status()
    # One CSV table per series, each with its own header row, separated by blank lines.
    rows = []
    for block in response.text.strip().split("\r\n\r\n"):
        rows += list(csv.DictReader(io.StringIO(block)))
    return rows


def stored_since(start: datetime, field: str) -> list[dict[str, str]]:
    bucket = os.environ.get("INFLUXDB_BUCKET", "telemetry")
    return flux(
        f'from(bucket: "{bucket}") |> range(start: {start:%Y-%m-%dT%H:%M:%SZ}) '
        f'|> filter(fn: (r) => r._measurement == "reading" and r._field == "{field}")'
    )


@pytest.mark.integration
@pytest.mark.parametrize(("protocol", "variant"), VARIANTS)
def test_every_message_of_a_run_is_stored_as_one_point(tig, tmp_path, protocol, variant):
    start = datetime.now(UTC).replace(microsecond=0)
    subprocess.run(
        ["uv", "run", "--env-file", ".env", "simulator", "--backend", "tig"]
        + ["--protocol", protocol, "--variant", variant, "--count", str(COUNT)]
        + ["--runs-dir", str(tmp_path)],
        cwd=ROOT,
        check=True,
    )
    for _ in range(20):  # Telegraf flushes every second
        seqs = stored_since(start, "seq")
        if len(seqs) >= COUNT:
            break
        time.sleep(0.5)
    assert sorted(int(row["_value"]) for row in seqs) == list(range(COUNT))
    # One series per Station, whatever the protocol, with the three Parameters as fields.
    assert {row["station_id"] for row in seqs} == {"st-01"}
    assert not any("topic" in row for row in seqs)
    for parameter in ("temperature", "ph", "turbidity"):
        assert len(stored_since(start, parameter)) == COUNT
