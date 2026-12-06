from pathlib import Path

import pytest
import yaml

from contracts import Parameter, load_thresholds
from tig_backend.grafana import render, rules_file

ROOT = Path(__file__).resolve().parents[2]
THRESHOLDS = load_thresholds(ROOT / "config" / "thresholds.yaml")
PROVISIONING = ROOT / "backends" / "tig" / "grafana" / "provisioning"


@pytest.mark.parametrize("name", list(render(THRESHOLDS)))
def test_committed_provisioning_matches_the_starting_thresholds(name):
    assert (PROVISIONING / name).read_text(encoding="utf-8") == render(THRESHOLDS)[name], (
        "Regenerate: uv run python -m tig_backend.grafana"
    )


def rules():
    return {
        rule["uid"]: rule for group in rules_file(THRESHOLDS)["groups"] for rule in group["rules"]
    }


def test_every_parameter_has_a_threshold_rule_and_a_trend_rule():
    assert set(rules()) == {f"{p}-{kind}" for p in Parameter for kind in ("threshold", "trend")}


@pytest.mark.parametrize("parameter", list(Parameter))
def test_a_trend_rule_fires_above_the_trend_rate_of_the_thresholds(parameter):
    condition = rules()[f"{parameter}-trend"]["data"][2]["model"]["conditions"][0]["evaluator"]

    assert condition == {"type": "gt", "params": [THRESHOLDS.of(parameter).trend_per_hour]}


@pytest.mark.parametrize("parameter", list(Parameter))
def test_a_silent_station_keeps_its_alarm(parameter):
    for kind in ("threshold", "trend"):
        assert rules()[f"{parameter}-{kind}"]["noDataState"] == "KeepLast"


def test_the_rules_read_no_variable_that_grafana_would_expand():
    text = (PROVISIONING / "alerting" / "alarms.yaml").read_text(encoding="utf-8")

    assert "${" not in text
    assert yaml.safe_load(text)["apiVersion"] == 1


def test_a_value_on_a_threshold_is_not_past_it():
    query = rules()["ph-threshold"]["data"][0]["model"]["query"]

    assert "r._value < 6.0 or r._value > 9.0" in query
    assert "r._value < 6.5 or r._value > 8.5" in query
