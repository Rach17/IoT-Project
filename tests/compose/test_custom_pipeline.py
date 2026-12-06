"""A run over each protocol variant is stored by the Custom Backend and broadcast over WebSocket.

Brings the Custom Backend up, building its image (stop any other Backend first), so it needs the
Docker daemon and free ports 1883, 5432 and 8000. Run it with
`uv run --env-file .env pytest -m integration`, naming this file.
"""

import json
import subprocess
import threading
import time
from pathlib import Path

import httpx
import pytest
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[2]
COUNT = 20
API = "http://127.0.0.1:8000"
FEED = "ws://127.0.0.1:8000/ws/telemetry"
VARIANTS = [("mqtt", "qos1"), ("mqtt", "qos0"), ("http", "keepalive"), ("http", "new_connection")]


@pytest.fixture(scope="module")
def custom():
    subprocess.run(
        ["docker", "compose", "--profile", "custom", "up", "-d", "--wait", "--build"],
        cwd=ROOT,
        check=True,
    )


class Feed:
    """Collects what the Backend broadcasts, from a thread, while a run is sent."""

    def __init__(self) -> None:
        self.messages: list[dict] = []
        self._socket = None
        subscribed = threading.Event()
        self._thread = threading.Thread(target=self._collect, args=(subscribed,), daemon=True)
        self._thread.start()
        assert subscribed.wait(timeout=10), "cannot subscribe to the WebSocket feed"

    def _collect(self, subscribed: threading.Event) -> None:
        with connect(FEED) as socket:
            self._socket = socket
            subscribed.set()
            try:
                for text in socket:
                    self.messages.append(json.loads(text))
            except ConnectionClosed:
                pass

    def close(self) -> None:
        if self._socket is not None:
            self._socket.close()
        self._thread.join(timeout=5)


@pytest.mark.integration
@pytest.mark.parametrize(("protocol", "variant"), VARIANTS)
def test_every_message_of_a_run_is_stored_and_broadcast(custom, tmp_path, protocol, variant):
    start_ms = int(time.time() * 1000)
    feed = Feed()
    try:
        subprocess.run(
            ["uv", "run", "--env-file", ".env", "simulator", "--backend", "custom"]
            + ["--protocol", protocol, "--variant", variant, "--count", str(COUNT)]
            + ["--runs-dir", str(tmp_path)],
            cwd=ROOT,
            check=True,
        )
        for _ in range(20):
            if len(feed.messages) >= COUNT:
                break
            time.sleep(0.25)
    finally:
        feed.close()

    sent = [
        json.loads(line)
        for log in tmp_path.glob("*/sent.jsonl")
        for line in log.read_text().splitlines()
    ]
    assert len(sent) == COUNT and all(record["ok"] for record in sent)

    # Broadcast once each, as the canonical Telemetry Message, with the ts that was sent.
    assert sorted(message["seq"] for message in feed.messages) == list(range(COUNT))
    assert {message["station_id"] for message in feed.messages} == {"st-01"}
    assert {(r["seq"], r["ts"]) for r in sent} == {(m["seq"], m["ts"]) for m in feed.messages}

    stored = httpx.get(f"{API}/api/stations/st-01/telemetry", params={"since": start_ms}).json()
    assert stored == sorted(feed.messages, key=lambda message: message["ts"])
