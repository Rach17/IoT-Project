import pytest

from simulator.scenario import Scenario
from simulator.station import Station

TS = 1_796_464_800_000

# Turbidity climbs 4 NTU per scenario minute for 10 minutes; the others stay still.
RISING = Scenario.model_validate(
    {
        "temperature": {"baseline": 20.0},
        "ph": {"baseline": 7.4},
        "turbidity": {
            "baseline": 2.0,
            "events": [{"type": "ramp", "at_minutes": 0, "over_minutes": 10, "delta": 40.0}],
        },
    }
)


def run(station: Station, count: int = 20):
    """Five messages a second, as in the measurement runs."""
    return [station.next_message(elapsed_s=i / 5, ts=TS + 200 * i) for i in range(count)]


def test_message_carries_the_station_a_sequence_number_and_one_reading_per_parameter():
    first, second = run(Station("st-01", RISING, seed=1), count=2)

    assert (first.station_id, first.seq, first.ts) == ("st-01", 0, TS)
    assert (second.station_id, second.seq, second.ts) == ("st-01", 1, TS + 200)
    assert first.temperature == pytest.approx(20.0, abs=0.5)
    assert first.ph == pytest.approx(7.4, abs=0.1)
    assert first.turbidity == pytest.approx(2.0, abs=1.0)


def test_same_seed_and_scenario_give_the_same_readings():
    assert run(Station("st-01", RISING, seed=1)) == run(Station("st-01", RISING, seed=1))


def test_another_seed_or_station_gets_its_own_noise():
    def readings(station: Station):
        return [(m.temperature, m.ph, m.turbidity) for m in run(station)]

    reference = readings(Station("st-01", RISING, seed=1))

    assert readings(Station("st-01", RISING, seed=2)) != reference
    assert readings(Station("st-02", RISING, seed=1)) != reference


def test_acceleration_factor_speeds_up_the_scenario_but_not_ts():
    accelerated = Station("st-01", RISING, seed=1, acceleration_factor=60)
    message = accelerated.next_message(elapsed_s=10, ts=TS)

    # 10 real seconds stand for 10 scenario minutes: the end of the ramp.
    assert message.turbidity == pytest.approx(42.0, abs=1.0)
    assert message.ts == TS
    # And it is the same Reading as 600 s into the Scenario at real speed.
    real_speed = Station("st-01", RISING, seed=1).next_message(elapsed_s=600, ts=TS)
    assert message == real_speed


@pytest.mark.parametrize("factor", [0, -1, float("inf"), float("nan")])
def test_acceleration_factor_must_be_positive_and_finite(factor):
    with pytest.raises(ValueError, match="Acceleration Factor"):
        Station("st-01", RISING, seed=1, acceleration_factor=factor)


def test_a_scenario_leaving_the_sensor_range_still_gives_valid_messages():
    impossible = Scenario.model_validate(
        {
            "temperature": {"baseline": 500.0},
            "ph": {"baseline": 20.0},
            "turbidity": {"baseline": -50.0},
        }
    )
    message = Station("st-01", impossible, seed=1).next_message(elapsed_s=0, ts=TS)

    assert (message.temperature, message.ph, message.turbidity) == (125.0, 14.0, 0.0)
