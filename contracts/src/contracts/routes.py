"""MQTT topics and HTTP paths. ThingsBoard's are fixed by the platform and are not listed here."""

TELEMETRY_TOPIC_FILTER = "stations/+/telemetry"
CUSTOM_HTTP_PATH = "/api/telemetry"
TIG_HTTP_PATH = "/telemetry"


def telemetry_topic(station_id: str) -> str:
    return f"stations/{station_id}/telemetry"
