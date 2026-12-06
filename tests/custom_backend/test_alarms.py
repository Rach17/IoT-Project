"""The Custom Backend's Alarm rules: Threshold and Trend Alarms raised from Telemetry Messages."""

import math
import random
from pathlib import Path

from contracts import (
    Parameter,
    Severity,
    TelemetryMessage,
    Thresholds,
    load_thresholds,
    trend_rate_per_hour,
)
from custom_backend.alarms import AlarmEngine, AlarmKind

THRESHOLDS = load_thresholds(Path(__file__).parents[2] / "config" / "thresholds.yaml")
TS = 1_765_000_000_000
COMPLIANT = {"temperature": 20.0, "ph": 7.0, "turbidity": 1.0}


def message(seq: int, station_id: str = "st-01", **readings: float) -> TelemetryMessage:
    """Compliant Readings, except those given, 200 ms apart (5 msg/s)."""
    return TelemetryMessage(
        station_id=station_id, seq=seq, ts=TS + 200 * seq, **(COMPLIANT | readings)
    )


def engine(factor: float = 1, **kwargs) -> AlarmEngine:
    return AlarmEngine(THRESHOLDS, acceleration_factor=factor, **kwargs)


def test_a_threshold_alarm_opens_when_a_parameter_leaves_compliant():
    alarms = engine()

    assert alarms.evaluate(message(0)) == []
    [opened] = alarms.evaluate(message(1, ph=6.2))

    assert opened.station_id == "st-01"
    assert opened.parameter is Parameter.PH
    assert opened.kind is AlarmKind.THRESHOLD
    assert opened.severity is Severity.WARNING
    assert opened.opened_at == opened.updated_at == message(1).ts
    assert opened.cleared_at is None
    assert alarms.active() == [opened]


def test_a_threshold_alarms_severity_follows_the_readings_within_the_same_alarm():
    alarms = engine()
    [opened] = alarms.evaluate(message(0, temperature=27.0))

    assert alarms.evaluate(message(1, temperature=28.0)) == []  # still Warning: nothing changes
    [critical] = alarms.evaluate(message(2, temperature=31.0))
    [warning] = alarms.evaluate(message(3, temperature=29.0))

    assert critical.id == warning.id == opened.id
    assert (critical.severity, critical.updated_at) == (Severity.CRITICAL, message(2).ts)
    assert (warning.severity, warning.updated_at) == (Severity.WARNING, message(3).ts)
    assert warning.opened_at == message(0).ts
    assert alarms.active() == [warning]


def test_a_threshold_alarm_clears_when_the_parameter_returns_to_compliant():
    alarms = engine()
    [opened] = alarms.evaluate(message(0, turbidity=60.0))

    [cleared] = alarms.evaluate(message(1, turbidity=5.0))  # on the Threshold: Compliant

    assert cleared.id == opened.id
    assert cleared.severity is Severity.CRITICAL  # the record keeps its last Severity
    assert cleared.cleared_at == message(1).ts
    assert alarms.active() == []


def test_a_parameter_that_leaves_compliant_again_opens_a_new_alarm():
    alarms = engine()
    [first] = alarms.evaluate(message(0, ph=9.5))
    alarms.evaluate(message(1))

    [second] = alarms.evaluate(message(2, ph=9.5))

    assert second.id != first.id
    assert second.opened_at == message(2).ts


def test_each_station_and_parameter_has_its_own_threshold_alarm():
    alarms = engine()

    opened = alarms.evaluate(message(0, temperature=5.0, ph=5.0))
    opened += alarms.evaluate(message(0, "st-02", temperature=5.0))

    assert {(alarm.station_id, alarm.parameter) for alarm in opened} == {
        ("st-01", Parameter.TEMPERATURE),
        ("st-01", Parameter.PH),
        ("st-02", Parameter.TEMPERATURE),
    }
    assert len(alarms.active()) == 3


def test_a_late_reading_does_not_change_a_threshold_alarm():
    # A Telemetry Message older than one already evaluated, such as a QoS 1 publish kept by the
    # broker while the Backend was down, says nothing about the Parameter now.
    alarms = engine()
    alarms.evaluate(message(5, ph=6.2))

    assert alarms.evaluate(message(4)) == []
    assert alarms.evaluate(message(3, ph=5.0)) == []
    assert [alarm.severity for alarm in alarms.active()] == [Severity.WARNING]


def test_active_alarms_are_taken_up_again_after_a_restart():
    before = engine()
    [opened] = before.evaluate(message(0, temperature=31.0))

    after = engine(active=before.active())
    [cleared] = after.evaluate(message(1))

    assert cleared.id == opened.id
    assert cleared.cleared_at == message(1).ts


def test_a_reading_older_than_a_taken_up_alarm_does_not_change_it():
    before = engine()
    before.evaluate(message(5, temperature=31.0))

    after = engine(active=before.active())

    assert after.evaluate(message(4)) == []
    assert [alarm.severity for alarm in after.active()] == [Severity.CRITICAL]


def with_temperature_warning_above(above: float) -> Thresholds:
    temperature = THRESHOLDS.temperature
    warning = temperature.warning.model_copy(update={"above": above})
    return THRESHOLDS.model_copy(
        update={"temperature": temperature.model_copy(update={"warning": warning})}
    )


def test_a_threshold_change_applies_from_the_next_reading():
    alarms = engine()
    assert alarms.evaluate(message(0, temperature=24.0)) == []

    alarms.thresholds = with_temperature_warning_above(22)
    [opened] = alarms.evaluate(message(1, temperature=24.0))

    assert (opened.parameter, opened.severity) == (Parameter.TEMPERATURE, Severity.WARNING)


# Trend Alarms, at x60: the window is 15 s of real time (75 Telemetry Messages at 5 msg/s), and a
# slope counts once the Readings span 12 s (seq 0 to 60).
FACTOR = 60


def drifting(seq: int, per_hour: float, *, start: float = 20.0, **readings: float):
    """A temperature that drifts by `per_hour` physical °C per Scenario hour, still Compliant."""
    real_seconds = seq * 0.2
    temperature = start + per_hour * FACTOR * real_seconds / 3600
    return message(seq, temperature=temperature, **readings)


def trend_alarms(changes):
    return [alarm for alarm in changes if alarm.kind is AlarmKind.TREND]


def test_a_trend_alarm_opens_when_a_parameter_changes_too_fast_while_compliant():
    alarms = engine(FACTOR)

    before = [trend_alarms(alarms.evaluate(drifting(seq, 3.0))) for seq in range(60)]
    [opened] = trend_alarms(alarms.evaluate(drifting(60, 3.0)))  # the window is 80 % full

    assert before == [[]] * 60
    assert (opened.parameter, opened.severity) == (Parameter.TEMPERATURE, Severity.WARNING)
    assert opened.opened_at == message(60).ts
    assert [alarm.kind for alarm in alarms.active()] == [AlarmKind.TREND]  # still Compliant


def test_a_rate_below_its_threshold_opens_no_trend_alarm():
    alarms = engine(FACTOR)

    changes = [alarms.evaluate(drifting(seq, 1.9)) for seq in range(200)]

    assert changes == [[]] * 200


def test_a_falling_parameter_opens_a_trend_alarm():
    alarms = engine(FACTOR)

    for seq in range(61):
        changes = alarms.evaluate(message(seq, ph=8.0 - 0.6 * FACTOR * seq * 0.2 / 3600))

    [opened] = trend_alarms(changes)
    assert opened.parameter is Parameter.PH


def test_a_trend_alarm_stays_open_while_the_change_goes_on_and_clears_when_it_slows_down():
    alarms = engine(FACTOR)
    for seq in range(61):
        alarms.evaluate(drifting(seq, 3.0))
    plateau = drifting(60, 3.0).temperature

    still = [trend_alarms(alarms.evaluate(drifting(seq, 3.0))) for seq in range(61, 100)]
    cleared = []
    for seq in range(100, 200):
        cleared += trend_alarms(alarms.evaluate(message(seq, temperature=plateau)))

    assert still == [[]] * 39
    [alarm] = cleared
    assert alarm.cleared_at is not None
    assert alarm.severity is Severity.WARNING
    assert alarms.active() == []


def test_a_trend_alarm_keeps_its_state_while_the_window_is_too_empty_to_count():
    alarms = engine(FACTOR)
    for seq in range(61):
        alarms.evaluate(drifting(seq, 3.0))

    # The Station falls silent for a minute, then sends flat Readings: no slope counts for 12 s.
    after_gap = [alarms.evaluate(drifting(seq, 0.0)) for seq in range(361, 400)]

    assert after_gap == [[]] * 39
    assert [alarm.kind for alarm in alarms.active()] == [AlarmKind.TREND]


def test_trend_alarms_open_and_clear_where_the_reference_slope_says():
    # A noisy temperature whose rate swings above and below 2 °C/h, for ten real minutes, with a
    # Telemetry Message now and then arriving after the next one: the engine's running sums must
    # give the same decisions as the reference fit over every Reading received.
    rng = random.Random(12)
    alarms = engine(FACTOR)
    order = list(range(3000))
    for i in range(1, 3000, 97):
        order[i - 1], order[i] = order[i], order[i - 1]
    received: list[tuple[int, float]] = []
    active = False
    expected, actual = [], []
    for seq in order:
        real_seconds = seq * 0.2
        # Peak rate 3 °C/h, physical; a 4 min period in real time.
        swing = 3.0 * FACTOR / 3600 * 240 / (2 * math.pi)
        temperature = 20 + swing * math.sin(2 * math.pi * real_seconds / 240) + rng.gauss(0, 0.01)
        late = bool(received) and message(seq).ts < max(ts for ts, _ in received[-5:])
        received.append((message(seq).ts, temperature))
        rate = trend_rate_per_hour(received[-100:], THRESHOLDS, acceleration_factor=FACTOR)
        too_fast = rate is not None and abs(rate) > THRESHOLDS.temperature.trend_per_hour
        if not late and rate is not None and too_fast != active:
            active = too_fast
            expected.append((seq, active))
        for alarm in trend_alarms(alarms.evaluate(message(seq, temperature=temperature))):
            actual.append((seq, alarm.cleared_at is None))

    assert len(expected) > 10
    assert actual == expected
