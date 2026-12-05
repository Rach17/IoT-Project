from pathlib import Path

import pytest
import yaml

from contracts import Parameter, Severity, classify, load_thresholds

CONFIG = Path(__file__).parents[2] / "config"
THRESHOLDS = load_thresholds(CONFIG / "thresholds.yaml")
CASES = yaml.safe_load((CONFIG / "severity-cases.yaml").read_text())


@pytest.mark.parametrize(
    ("parameter", "value", "severity"),
    [(p, c["value"], c["severity"]) for p, cases in CASES.items() for c in cases],
)
def test_severity_case(parameter, value, severity):
    assert classify(Parameter(parameter), value, THRESHOLDS) == Severity(severity)


def test_cases_cover_every_parameter():
    assert set(CASES) == set(Parameter)


def test_classify_follows_the_thresholds_it_is_given(tmp_path):
    changed = (CONFIG / "thresholds.yaml").read_text().replace("above: 25", "above: 22")
    path = tmp_path / "thresholds.yaml"
    path.write_text(changed)

    assert classify(Parameter.TEMPERATURE, 23.0, load_thresholds(path)) == Severity.WARNING


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("above: 25", "abvoe: 25"),
        ("turbidity:", "turbidty:"),
    ],
)
def test_misspelled_key_is_rejected(tmp_path, old, new):
    path = tmp_path / "thresholds.yaml"
    path.write_text((CONFIG / "thresholds.yaml").read_text().replace(old, new))

    with pytest.raises(ValueError):
        load_thresholds(path)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # an empty band would silently switch a Severity off
        ("critical: {below: 10, above: 30}", "critical: {}"),
        # inverted thresholds would give every Reading the Warning Severity
        ("warning: {below: 15, above: 25}", "warning: {below: 25, above: 15}"),
        # Critical must not start before Warning does, on either side
        ("critical: {below: 10, above: 30}", "critical: {below: 16, above: 30}"),
        ("critical: {below: 10, above: 30}", "critical: {below: 10, above: 24}"),
    ],
)
def test_contradictory_thresholds_are_rejected(tmp_path, old, new):
    text = (CONFIG / "thresholds.yaml").read_text()
    assert old in text
    path = tmp_path / "thresholds.yaml"
    path.write_text(text.replace(old, new))

    with pytest.raises(ValueError):
        load_thresholds(path)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_value_has_no_severity(value):
    with pytest.raises(ValueError):
        classify(Parameter.PH, value, THRESHOLDS)
