"""One encoder per Backend: where a Telemetry Message goes and what it looks like on the way."""

import json
from dataclasses import dataclass
from typing import Literal

from contracts import TelemetryMessage, routes

Backend = Literal["thingsboard", "custom", "tig"]


@dataclass(frozen=True)
class Encoded:
    payload: bytes
    mqtt_topic: str
    http_path: str
    mqtt_username: str | None = None


def mqtt_username(backend: Backend, station_id: str) -> str | None:
    """ThingsBoard knows a Station by its access token, provisioned as its station id."""
    return station_id if backend == "thingsboard" else None


def encode(backend: Backend, message: TelemetryMessage) -> Encoded:
    station_id = message.station_id
    if backend == "thingsboard":
        # The topic and path are fixed by the platform.
        body = {"ts": message.ts, "values": message.model_dump(exclude={"station_id", "ts"})}
        return Encoded(
            payload=json.dumps(body, separators=(",", ":")).encode(),
            mqtt_topic="v1/devices/me/telemetry",
            http_path=f"/api/v1/{station_id}/telemetry",
            mqtt_username=mqtt_username(backend, station_id),
        )
    paths = {"custom": routes.CUSTOM_HTTP_PATH, "tig": routes.TIG_HTTP_PATH}
    return Encoded(
        payload=message.model_dump_json().encode(),
        mqtt_topic=routes.telemetry_topic(station_id),
        http_path=paths[backend],
    )
