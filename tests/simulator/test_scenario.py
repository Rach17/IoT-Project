import pytest
from pydantic import ValidationError

from contracts import Parameter
from simulator.scenario import Scenario, load_scenario


def scenario(start_hour: float = 0.0, **temperature) -> Scenario:
    """A Scenario whose temperature script is given; the other Parameters stay still."""
    return Scenario.model_validate(
        {
            "start_hour": start_hour,
            "temperature": {"baseline": 20.0, **temperature},
            "ph": {"baseline": 7.4},
            "turbidity": {"baseline": 2.0},
        }
    )


def temperatures(scripted: Scenario, *minutes: float) -> list[float]:
    return [scripted.value_at(Parameter.TEMPERATURE, minute * 60) for minute in minutes]


def test_without_cycle_or_events_each_parameter_stays_at_its_baseline():
    still = scenario()
    assert temperatures(still, 0, 90, 5000) == [20.0, 20.0, 20.0]
    assert still.value_at(Parameter.PH, 3600) == 7.4
    assert still.value_at(Parameter.TURBIDITY, 3600) == 2.0


def test_diurnal_cycle_peaks_at_its_hour_and_repeats_every_day():
    cycle = {"amplitude": 3.0, "peak_hour": 15}
    from_peak = scenario(start_hour=15, diurnal=cycle)
    hours = [temperatures(from_peak, hour * 60)[0] for hour in (0, 6, 12, 18, 24, 48)]
    assert hours == pytest.approx([23, 20, 17, 20, 23, 23])
    # Starting six hours before the peak, the day begins on the baseline and warms up.
    from_morning = scenario(start_hour=9, diurnal=cycle)
    assert temperatures(from_morning, 0, 360) == pytest.approx([20, 23])


def test_step_jumps_at_its_time_and_stays():
    stepped = scenario(events=[{"type": "step", "at_minutes": 10, "delta": 4.0}])
    assert temperatures(stepped, 9.99, 10, 600) == [20.0, 24.0, 24.0]


def test_ramp_changes_linearly_over_its_duration_then_holds():
    ramped = scenario(events=[{"type": "ramp", "at_minutes": 10, "over_minutes": 20, "delta": 6}])
    assert temperatures(ramped, 5, 10, 15, 20, 30, 500) == pytest.approx([20, 20, 21.5, 23, 26, 26])


def test_spike_rises_to_its_peak_then_falls_back():
    spike = {"type": "spike", "at_minutes": 10, "rise_minutes": 4, "fall_minutes": 8, "delta": 8}
    spiked = scenario(events=[spike])
    assert temperatures(spiked, 10, 12, 14, 18, 22, 500) == pytest.approx([20, 24, 28, 24, 20, 20])


def test_scenario_is_loaded_from_yaml(tmp_path):
    path = tmp_path / "s.yaml"
    path.write_text(
        "temperature:\n"
        "  baseline: 20\n"
        "  events:\n"
        "    - {type: step, at_minutes: 1, delta: 2}\n"
        "ph: {baseline: 7.4}\n"
        "turbidity: {baseline: 2}\n",
        encoding="utf-8",
    )
    assert temperatures(load_scenario(path), 0, 1) == [20.0, 22.0]


@pytest.mark.parametrize(
    "temperature",
    [
        {"events": [{"type": "jump", "at_minutes": 1, "delta": 2}]},
        {"events": [{"type": "step", "at_minutes": -1, "delta": 2}]},
        {"events": [{"type": "ramp", "at_minutes": 1, "over_minutes": 0, "delta": 2}]},
        {"events": [{"type": "step", "at_minutes": 1, "delta": 2, "over_minutes": 3}]},
        {"diurnal": {"amplitude": 1, "peak_hour": 24}},
        {"basline": 20},
    ],
)
def test_mistyped_scripts_are_rejected(temperature):
    with pytest.raises(ValidationError):
        scenario(**temperature)


def test_events_add_up():
    both = scenario(
        events=[
            {"type": "step", "at_minutes": 0, "delta": 1.0},
            {"type": "ramp", "at_minutes": 0, "over_minutes": 10, "delta": -4.0},
        ]
    )
    assert temperatures(both, 0, 5, 10) == pytest.approx([21.0, 19.0, 17.0])
