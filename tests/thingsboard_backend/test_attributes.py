from pathlib import Path

from contracts import load_thresholds
from thingsboard_backend.provision import threshold_attributes

ROOT = Path(__file__).resolve().parents[2]


def test_the_starting_thresholds_become_one_attribute_per_number():
    thresholds = load_thresholds(ROOT / "config" / "thresholds.yaml")

    assert threshold_attributes(thresholds, acceleration_factor=60) == {
        "temperature_warning_below": 15,
        "temperature_warning_above": 25,
        "temperature_critical_below": 10,
        "temperature_critical_above": 30,
        "temperature_trend_per_hour": 2,
        "ph_warning_below": 6.5,
        "ph_warning_above": 8.5,
        "ph_critical_below": 6.0,
        "ph_critical_above": 9.0,
        "ph_trend_per_hour": 0.5,
        # Turbidity has no lower threshold, so it has no `below` attribute.
        "turbidity_warning_above": 5,
        "turbidity_critical_above": 50,
        "turbidity_trend_per_hour": 20,
        "trend_window_minutes": 15,
        "acceleration_factor": 60,
    }
