"""Scenarios: the true value of each Parameter over scenario time, before any Sensor noise.

Every time written in a Scenario is physical: the Acceleration Factor is applied by the caller.
"""

import math
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from contracts import Parameter


class _ScriptModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Diurnal(_ScriptModel):
    """The daily cycle: a cosine around the baseline, highest at `peak_hour`."""

    amplitude: float = Field(ge=0)
    peak_hour: float = Field(ge=0, lt=24)

    def offset_at(self, hour: float) -> float:
        return self.amplitude * math.cos(math.tau * (hour - self.peak_hour) / 24)


class Step(_ScriptModel):
    """Jumps by `delta` and stays there."""

    type: Literal["step"]
    at_minutes: float = Field(ge=0)
    delta: float

    def offset_at(self, minutes: float) -> float:
        return self.delta if minutes >= self.at_minutes else 0.0


def _progress(minutes: float, start: float, length: float) -> float:
    """How far through the stretch `[start, start + length]` a time is, from 0 to 1."""
    return min(max((minutes - start) / length, 0.0), 1.0)


class Ramp(_ScriptModel):
    """Changes by `delta` linearly over `over_minutes` and stays there."""

    type: Literal["ramp"]
    at_minutes: float = Field(ge=0)
    over_minutes: float = Field(gt=0)
    delta: float

    def offset_at(self, minutes: float) -> float:
        return self.delta * _progress(minutes, self.at_minutes, self.over_minutes)


class Spike(_ScriptModel):
    """Changes by `delta` at most, linearly there and back."""

    type: Literal["spike"]
    at_minutes: float = Field(ge=0)
    rise_minutes: float = Field(gt=0)
    fall_minutes: float = Field(gt=0)
    delta: float

    def offset_at(self, minutes: float) -> float:
        risen = _progress(minutes, self.at_minutes, self.rise_minutes)
        fallen = _progress(minutes, self.at_minutes + self.rise_minutes, self.fall_minutes)
        return self.delta * (risen - fallen)


Event = Annotated[Step | Ramp | Spike, Field(discriminator="type")]


class ParameterScript(_ScriptModel):
    baseline: float
    diurnal: Diurnal | None = None
    events: tuple[Event, ...] = ()

    def value_at(self, minutes: float, *, start_hour: float) -> float:
        value = self.baseline + sum(event.offset_at(minutes) for event in self.events)
        if self.diurnal is not None:
            value += self.diurnal.offset_at(start_hour + minutes / 60)
        return value


class Scenario(_ScriptModel):
    start_hour: float = Field(default=0.0, ge=0, lt=24, description="Hour of day at the start")
    temperature: ParameterScript
    ph: ParameterScript
    turbidity: ParameterScript

    def value_at(self, parameter: Parameter, scenario_seconds: float) -> float:
        script: ParameterScript = getattr(self, parameter.value)
        return script.value_at(scenario_seconds / 60, start_hour=self.start_hour)


def load_scenario(path: Path) -> Scenario:
    return Scenario.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
