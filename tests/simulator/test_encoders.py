import json

import pytest

from contracts import TelemetryMessage
from simulator.encoders import encode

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


@pytest.mark.parametrize(("backend", "path"), [("custom", "/api/telemetry"), ("tig", "/telemetry")])
def test_custom_and_tig_receive_the_canonical_message(backend, path):
    encoded = encode(backend, MESSAGE)

    assert json.loads(encoded.payload) == CANONICAL
    assert encoded.mqtt_topic == "stations/st-07/telemetry"
    assert encoded.http_path == path
    assert encoded.mqtt_username is None


def test_thingsboard_receives_its_own_format_under_the_station_s_access_token():
    encoded = encode("thingsboard", MESSAGE)

    assert json.loads(encoded.payload) == {
        "ts": 1_796_464_800_000,
        "values": {"seq": 3, "temperature": 20.5, "ph": 7.4, "turbidity": 2.1},
    }
    assert encoded.mqtt_topic == "v1/devices/me/telemetry"
    assert encoded.http_path == "/api/v1/st-07/telemetry"
    assert encoded.mqtt_username == "st-07"
