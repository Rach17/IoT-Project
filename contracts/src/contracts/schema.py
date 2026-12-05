"""JSON Schema of the Telemetry Message, for components that are not written in Python.

Regenerate the committed file with:
    uv run python -m contracts.schema > contracts/telemetry-message.schema.json
"""

import json

from contracts.telemetry import TelemetryMessage


def telemetry_json_schema() -> str:
    return json.dumps(TelemetryMessage.model_json_schema(), indent=2, ensure_ascii=False)


if __name__ == "__main__":
    print(telemetry_json_schema())
