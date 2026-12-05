"""The Scenarios in scenarios/ must provoke the Alarms they are named for, and no others."""

from pathlib import Path

import pytest

from contracts import Parameter, Severity, classify, exceeds_trend_rate, load_thresholds
from simulator.scenario import load_scenario
from simulator.station import Station

ROOT = Path(__file__).parents[2]
THRESHOLDS = load_thresholds(ROOT / "config" / "thresholds.yaml")
NAMES = ["nominal", "thermal-drift-acidification", "turbidity-spike"]
DAY_MINUTES = range(24 * 60 + 1)
WINDOW_MINUTES = int(THRESHOLDS.trend_window_minutes)


def load(name: str):
    return load_scenario(ROOT / "scenarios" / f"{name}.yaml")


def severities(name: str, parameter: Parameter) -> list[Severity]:
    """Severity of the true value, minute by minute over a day, without repeats."""
    scenario = load(name)
    seen: list[Severity] = []
    for minute in DAY_MINUTES:
        severity = classify(parameter, scenario.value_at(parameter, minute * 60), THRESHOLDS)
        if not seen or seen[-1] != severity:
            seen.append(severity)
    return seen


def first_trend_minute(name: str, parameter: Parameter) -> int | None:
    """When the true value first changes too fast over the window ending at that minute."""
    scenario = load(name)
    for minute in DAY_MINUTES[WINDOW_MINUTES:]:
        change = scenario.value_at(parameter, minute * 60) - scenario.value_at(
            parameter, (minute - WINDOW_MINUTES) * 60
        )
        per_hour = change * 60 / WINDOW_MINUTES
        if exceeds_trend_rate(parameter, per_hour, THRESHOLDS, acceleration_factor=1):
            return minute
    return None


def test_the_three_scenarios_are_there():
    assert sorted(path.stem for path in (ROOT / "scenarios").glob("*.yaml")) == NAMES


@pytest.mark.parametrize("parameter", Parameter)
def test_nominal_never_calls_for_an_alarm(parameter):
    assert severities("nominal", parameter) == [Severity.COMPLIANT]
    assert first_trend_minute("nominal", parameter) is None


def test_nominal_readings_stay_compliant_noise_included():
    station = Station("st-01", load("nominal"), seed=1)
    # A whole day, one message per scenario minute.
    for minute in DAY_MINUTES:
        message = station.next_message(elapsed_s=minute * 60, ts=1_796_464_800_000)
        for parameter in Parameter:
            reading = getattr(message, parameter.value)
            assert classify(parameter, reading, THRESHOLDS) == Severity.COMPLIANT


def test_turbidity_spike_goes_critical_and_comes_back():
    assert severities("turbidity-spike", Parameter.TURBIDITY) == [
        Severity.COMPLIANT,
        Severity.WARNING,
        Severity.CRITICAL,
        Severity.WARNING,
        Severity.COMPLIANT,
    ]
    assert first_trend_minute("turbidity-spike", Parameter.TURBIDITY) is not None
    for parameter in (Parameter.TEMPERATURE, Parameter.PH):
        assert severities("turbidity-spike", parameter) == [Severity.COMPLIANT]
        assert first_trend_minute("turbidity-spike", parameter) is None


@pytest.mark.parametrize("parameter", [Parameter.TEMPERATURE, Parameter.PH])
def test_thermal_drift_and_acidification_raise_a_trend_alarm_before_leaving_compliant(parameter):
    name = "thermal-drift-acidification"
    scenario = load(name)

    assert severities(name, parameter)[:3] == [
        Severity.COMPLIANT,
        Severity.WARNING,
        Severity.CRITICAL,
    ]
    minute = first_trend_minute(name, parameter)
    assert minute is not None
    value = scenario.value_at(parameter, minute * 60)
    assert classify(parameter, value, THRESHOLDS) == Severity.COMPLIANT


def test_thermal_drift_and_acidification_leaves_turbidity_alone():
    assert severities("thermal-drift-acidification", Parameter.TURBIDITY) == [Severity.COMPLIANT]
    assert first_trend_minute("thermal-drift-acidification", Parameter.TURBIDITY) is None
