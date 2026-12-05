"""One encoder per Backend: where a Telemetry Message goes and what it looks like on the way."""

import json
from collections.abc import Callable
from dataclasses import dataclass

from contracts import Backend, TelemetryMessage, routes


@dataclass(frozen=True)
class Encoded:
    body: bytes
    mqtt_topic: str
    http_path: str


def _no_username(station_id: str) -> str | None:
    return None


@dataclass(frozen=True)
class Encoder:
    """Everything about a Backend that a Station has to know."""

    http_port: int
    encode: Callable[[TelemetryMessage], Encoded]
    # What a Station gives the MQTT broker as its user name, from its station id.
    mqtt_username: Callable[[str], str | None] = _no_username


def _canonical(http_path: str) -> Callable[[TelemetryMessage], Encoded]:
    def encode(message: TelemetryMessage) -> Encoded:
        return Encoded(
            body=message.model_dump_json().encode(),
            mqtt_topic=routes.telemetry_topic(message.station_id),
            http_path=http_path,
        )

    return encode


def _access_token(station_id: str) -> str:
    """ThingsBoard knows a Station by its access token, provisioned as its station id."""
    return station_id


def _thingsboard(message: TelemetryMessage) -> Encoded:
    # The format, the topic and the path are fixed by the platform.
    body = {"ts": message.ts, "values": message.model_dump(exclude={"station_id", "ts"})}
    return Encoded(
        body=json.dumps(body, separators=(",", ":")).encode(),
        mqtt_topic="v1/devices/me/telemetry",
        http_path=f"/api/v1/{_access_token(message.station_id)}/telemetry",
    )


ENCODERS: dict[Backend, Encoder] = {
    "thingsboard": Encoder(8080, _thingsboard, mqtt_username=_access_token),
    "custom": Encoder(8000, _canonical(routes.CUSTOM_HTTP_PATH)),
    "tig": Encoder(8080, _canonical(routes.TIG_HTTP_PATH)),
}
