import json

import pytest
from pydantic import ValidationError

from contracts import TelemetryMessage, station_ids

# The example from CLAUDE.md.
CANONICAL = {
    "station_id": "st-01",
    "seq": 1234,
    "ts": 1_796_000_000_000,
    "temperature": 19.5,
    "ph": 7.1,
    "turbidity": 2.3,
}


def parse(**changes) -> TelemetryMessage:
    return TelemetryMessage.model_validate_json(json.dumps(CANONICAL | changes))


def test_canonical_message_round_trips_through_json():
    assert json.loads(parse().model_dump_json()) == CANONICAL


@pytest.mark.parametrize("field", list(CANONICAL))
def test_every_field_is_required(field):
    incomplete = {k: v for k, v in CANONICAL.items() if k != field}
    with pytest.raises(ValidationError):
        TelemetryMessage.model_validate(incomplete)


@pytest.mark.parametrize(
    "changes",
    [
        {"battery": 87},
        {"station_id": "st-1"},
        {"station_id": "station-01"},
        {"station_id": "st-01\n"},
        {"seq": -1},
        {"seq": 1.5},
        {"ts": 1_796_000_000.5},
        {"ts": 1_796_000_000_000.0},
        {"ts": "1796000000000"},
        {"ts": 1_796_000_000},  # seconds
        {"ts": 1_796_000_000_000_000},  # microseconds
        {"ts": 10**12 - 1},
        {"ts": 10**13},
        {"ph": -0.1},
        {"ph": 14.1},
        {"turbidity": -0.1},
        {"temperature": "19.5"},
    ],
    ids=str,
)
def test_invalid_message_is_rejected(changes):
    with pytest.raises(ValidationError):
        parse(**changes)


@pytest.mark.parametrize("field", ["temperature", "ph", "turbidity"])
@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_non_finite_reading_is_rejected(field, value):
    with pytest.raises(ValidationError):
        TelemetryMessage.model_validate(CANONICAL | {field: value})


@pytest.mark.parametrize(
    "changes",
    [
        {"station_id": "st-123"},
        {"seq": 0},
        {"ts": 10**12},
        {"ts": 10**13 - 1},
        {"ph": 0},
        {"ph": 14},
        {"turbidity": 0},
        {"temperature": -40.0},
        {"temperature": 90},
    ],
    ids=str,
)
def test_physically_possible_message_is_accepted(changes):
    message = parse(**changes)
    for name, value in changes.items():
        assert getattr(message, name) == value


def test_stations_are_numbered_from_one_with_at_least_two_digits():
    assert station_ids(2) == ["st-01", "st-02"]
    assert station_ids(100)[-2:] == ["st-99", "st-100"]
    # Every id they give passes the Telemetry Message's own rule.
    for station_id in station_ids(100):
        parse(station_id=station_id)
