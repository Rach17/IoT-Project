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
