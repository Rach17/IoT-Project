import json

import pytest

from contracts import TelemetryMessage
from simulator.encoders import ENCODERS

MESSAGE = TelemetryMessage(
    station_id="st-07", seq=3, ts=1_796_464_800_000, temperature=20.5, ph=7.4, turbidity=2.1
)
CANONICAL = {
    "station_id": "st-07",
    "seq": 3,
    "ts": 1_796_464_800_000,
    "temperature": 20.5,
    "ph": 7.4,
    "turbidity": 2.1,
}


@pytest.mark.parametrize(
    ("backend", "port", "path"),
    [("custom", 8000, "/api/telemetry"), ("tig", 8080, "/telemetry")],
)
def test_custom_and_tig_receive_the_canonical_message(backend, port, path):
    encoder = ENCODERS[backend]

    encoded = encoder.encode(MESSAGE)

    assert json.loads(encoded.body) == CANONICAL
    assert encoded.mqtt_topic == "stations/st-07/telemetry"
    assert (encoded.http_path, encoder.http_port) == (path, port)
    assert encoder.mqtt_username("st-07") is None


def test_thingsboard_receives_its_own_format_under_the_station_s_access_token():
    encoder = ENCODERS["thingsboard"]

    encoded = encoder.encode(MESSAGE)

    assert json.loads(encoded.body) == {
        "ts": 1_796_464_800_000,
        "values": {"seq": 3, "temperature": 20.5, "ph": 7.4, "turbidity": 2.1},
    }
    assert encoded.mqtt_topic == "v1/devices/me/telemetry"
    assert (encoded.http_path, encoder.http_port) == ("/api/v1/st-07/telemetry", 8080)
    assert encoder.mqtt_username("st-07") == "st-07"
