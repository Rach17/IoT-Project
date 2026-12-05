import json
from pathlib import Path

from contracts.schema import telemetry_json_schema

SCHEMA_FILE = Path(__file__).parents[2] / "contracts" / "telemetry-message.schema.json"
FIELDS = ["station_id", "seq", "ts", "temperature", "ph", "turbidity"]


def test_committed_schema_matches_the_model():
    assert json.loads(SCHEMA_FILE.read_text(encoding="utf-8")) == json.loads(
        telemetry_json_schema()
    ), "Regenerate: uv run python -m contracts.schema > contracts/telemetry-message.schema.json"


def test_schema_describes_the_canonical_fields():
    schema = json.loads(telemetry_json_schema())

    assert schema["required"] == FIELDS
    assert list(schema["properties"]) == FIELDS
    assert schema["additionalProperties"] is False
