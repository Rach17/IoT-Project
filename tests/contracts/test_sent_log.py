import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from contracts import SentRecord, sent_log_path

LINE = {
    "station_id": "st-01",
    "seq": 7,
    "ts": 1_796_000_000_000,
    "backend": "custom",
    "protocol": "mqtt",
    "variant": "qos1",
    "network_profile": "4g",
    "bytes": 96,
    "ok": True,
    "error": None,
}


def parse(**changes) -> SentRecord:
    return SentRecord.model_validate_json(json.dumps(LINE | changes))


def test_sent_log_lives_in_the_run_folder():
    assert sent_log_path("2026-12-08-a") == Path("runs/2026-12-08-a/sent.jsonl")


def test_line_round_trips():
    assert json.loads(parse().model_dump_json()) == LINE


def test_failed_send_keeps_its_error():
    assert parse(ok=False, error="timed out").error == "timed out"


@pytest.mark.parametrize("backend", ["thingsboard", "custom", "tig"])
@pytest.mark.parametrize(
    ("protocol", "variant"),
    [("mqtt", "qos0"), ("mqtt", "qos1"), ("http", "keepalive"), ("http", "new_connection")],
)
@pytest.mark.parametrize("network_profile", ["ideal", "4g", "degraded"])
def test_every_condition_of_the_experiment_can_be_recorded(
    backend, protocol, variant, network_profile
):
    parse(backend=backend, protocol=protocol, variant=variant, network_profile=network_profile)


@pytest.mark.parametrize(
    "changes",
    [
        {"backend": "ThingsBoard"},
        {"protocol": "MQTT"},
        {"variant": "keep-alive"},
        {"network_profile": "5g"},
        {"protocol": "http", "variant": "qos1"},
        {"protocol": "mqtt", "variant": "keepalive"},
        {"bytes": -1},
        {"extra": 1},
        {"station_id": "x"},
        {"seq": -5},
        {"ts": 1_796_000_000},  # seconds
        {"ok": True, "error": "boom"},
    ],
    ids=str,
)
def test_inconsistent_line_is_rejected(changes):
    with pytest.raises(ValidationError):
        parse(**changes)
