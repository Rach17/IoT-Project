from pathlib import Path

import pytest

from contracts import (
    Parameter,
    exceeds_trend_rate,
    load_thresholds,
    trend_rate_per_hour,
    trend_window_seconds,
)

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


def readings(
    per_second: float, *, span_s: float, step_s: float = 1.0, start_ms: int = 1_765_000_000_000
):
    """(ts, value) pairs rising by `per_second`, one every `step_s`, over `span_s`."""
    count = int(span_s / step_s) + 1
    return [
        (start_ms + round(i * step_s * 1000), 7.0 + per_second * i * step_s) for i in range(count)
    ]


def test_rate_is_the_least_squares_slope_per_hour_of_a_full_window():
    # 0.001 pH/s over a full 15 min window is 3.6 pH/h.
    rate = trend_rate_per_hour(readings(0.001, span_s=900), THRESHOLDS, acceleration_factor=1)

    assert rate == pytest.approx(3.6)


def test_rate_is_a_fit_not_last_minus_first():
    # A noisy last Reading moves a least-squares slope much less than last minus first.
    noisy = [(ts, 7.0) for ts, _ in readings(0, span_s=900)]
    noisy[-1] = (noisy[-1][0], 7.9)

    rate = trend_rate_per_hour(noisy, THRESHOLDS, acceleration_factor=1)

    # Hand-computed: n = 901, x = 0..900, only the last y is 0.9 above the rest.
    # slope = 0.9 * (900 - 450) / sum((x - 450)^2) per s = 405 / 60_952_650 per s.
    assert rate == pytest.approx(405 / 60_952_650 * 3600)


def test_rate_is_given_in_physical_units_under_an_acceleration_factor():
    # At x60 the window is 15 s of real time, and 0.001 pH per real second is 3.6 / 60 pH per
    # Scenario hour.
    rate = trend_rate_per_hour(
        readings(0.001, span_s=15, step_s=0.2), THRESHOLDS, acceleration_factor=60
    )

    assert rate == pytest.approx(0.06)


@pytest.mark.parametrize(("span_s", "counted"), [(719.9, False), (720, True)])
def test_a_rate_counts_only_once_the_window_is_80_percent_full(span_s, counted):
    rate = trend_rate_per_hour(
        readings(0.001, span_s=span_s, step_s=span_s / 100), THRESHOLDS, acceleration_factor=1
    )

    assert (rate is not None) is counted


def test_the_window_ends_at_the_newest_reading_and_includes_its_start():
    # Readings older than the window are left out: here, a flat hour before a 15 min rise.
    old = [(ts - 3_600_000, 0.0) for ts, _ in readings(0, span_s=3_000, step_s=10)]
    recent = readings(0.001, span_s=900)

    rate = trend_rate_per_hour(old + recent, THRESHOLDS, acceleration_factor=1)

    assert rate == pytest.approx(3.6)


def test_the_readings_may_come_in_any_order():
    shuffled = readings(0.001, span_s=900)[::-1]

    assert trend_rate_per_hour(shuffled, THRESHOLDS, acceleration_factor=1) == pytest.approx(3.6)


def test_no_readings_give_no_rate():
    assert trend_rate_per_hour([], THRESHOLDS, acceleration_factor=1) is None
