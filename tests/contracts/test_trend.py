from pathlib import Path

import pytest

from contracts import Parameter, exceeds_trend_rate, load_thresholds, trend_window_seconds

THRESHOLDS = load_thresholds(Path(__file__).parents[2] / "config" / "thresholds.yaml")


@pytest.mark.parametrize(("factor", "seconds"), [(1, 900.0), (60, 15.0)])
def test_window_covers_15_scenario_minutes(factor, seconds):
    assert trend_window_seconds(THRESHOLDS, acceleration_factor=factor) == seconds


@pytest.mark.parametrize(
    ("parameter", "measured_per_hour", "exceeds"),
    [
        (Parameter.TEMPERATURE, 2.0, False),
        (Parameter.TEMPERATURE, 2.1, True),
        (Parameter.PH, 0.5, False),
        (Parameter.PH, 0.6, True),
        (Parameter.PH, -0.6, True),  # acidification: a fall counts as much as a rise
        (Parameter.TURBIDITY, 20.0, False),
        (Parameter.TURBIDITY, 21.0, True),
    ],
)
def test_rate_in_real_time(parameter, measured_per_hour, exceeds):
    result = exceeds_trend_rate(parameter, measured_per_hour, THRESHOLDS, acceleration_factor=1)

    assert result is exceeds


@pytest.mark.parametrize(
    ("measured_per_hour", "exceeds"),
    # At x60, a physical drift of 2 °C/h reaches the Backend as 120 °C per real hour.
    [(60.0, False), (120.0, False), (126.0, True), (-126.0, True)],
)
def test_measured_rate_is_divided_by_the_acceleration_factor(measured_per_hour, exceeds):
    result = exceeds_trend_rate(
        Parameter.TEMPERATURE, measured_per_hour, THRESHOLDS, acceleration_factor=60
    )

    assert result is exceeds


@pytest.mark.parametrize("factor", [0, -60, float("inf"), float("nan")])
def test_acceleration_factor_must_be_positive_and_finite(factor):
    with pytest.raises(ValueError):
        trend_window_seconds(THRESHOLDS, acceleration_factor=factor)
    with pytest.raises(ValueError):
        exceeds_trend_rate(Parameter.PH, 1.0, THRESHOLDS, acceleration_factor=factor)
