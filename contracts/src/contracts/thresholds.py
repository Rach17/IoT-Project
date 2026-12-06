"""Thresholds, and the reference rules that apply them.

Backends that cannot import Python implement the same rules and check their Severity rules against
config/severity-cases.yaml.
"""

import math
from collections.abc import Iterable
from enum import StrEnum
from pathlib import Path
from typing import Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Parameter(StrEnum):
    TEMPERATURE = "temperature"
    PH = "ph"
    TURBIDITY = "turbidity"


class Severity(StrEnum):
    COMPLIANT = "compliant"
    WARNING = "warning"
    CRITICAL = "critical"


class _ConfigModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Band(_ConfigModel):
    """Where a Severity starts. A value exactly on a Threshold has not crossed it."""

    below: float | None = None
    above: float | None = None

    @model_validator(mode="after")
    def _is_usable(self) -> Self:
        if self.below is None and self.above is None:
            raise ValueError("needs `below`, `above` or both")
        if self.below is not None and self.above is not None and self.below > self.above:
            raise ValueError(f"`below` ({self.below}) is greater than `above` ({self.above})")
        return self

    def is_crossed_by(self, value: float) -> bool:
        return (self.below is not None and value < self.below) or (
            self.above is not None and value > self.above
        )


class ParameterThresholds(_ConfigModel):
    warning: Band
    critical: Band
    trend_per_hour: float = Field(gt=0, description="Physical rate that opens a Trend Alarm")

    @model_validator(mode="after")
    def _critical_is_beyond_warning(self) -> Self:
        warning, critical = self.warning, self.critical
        if (
            warning.below is not None
            and critical.below is not None
            and critical.below > warning.below
        ) or (
            warning.above is not None
            and critical.above is not None
            and critical.above < warning.above
        ):
            raise ValueError("Critical must not start before Warning")
        return self


class Thresholds(_ConfigModel):
    temperature: ParameterThresholds
    ph: ParameterThresholds
    turbidity: ParameterThresholds
    trend_window_minutes: float = Field(gt=0, description="Length of the sliding window")

    def of(self, parameter: Parameter) -> ParameterThresholds:
        return getattr(self, parameter.value)


def load_thresholds(path: Path) -> Thresholds:
    """Read the starting thresholds once; the file is not watched for changes."""
    return Thresholds.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def classify(parameter: Parameter, value: float, thresholds: Thresholds) -> Severity:
    if not math.isfinite(value):
        raise ValueError(f"{value} is not a Reading")
    parameter_thresholds = thresholds.of(parameter)
    if parameter_thresholds.critical.is_crossed_by(value):
        return Severity.CRITICAL
    if parameter_thresholds.warning.is_crossed_by(value):
        return Severity.WARNING
    return Severity.COMPLIANT


def check_acceleration_factor(acceleration_factor: float) -> None:
    if not (math.isfinite(acceleration_factor) and acceleration_factor > 0):
        raise ValueError(
            f"Acceleration Factor must be positive and finite, got {acceleration_factor}"
        )


def trend_window_seconds(thresholds: Thresholds, *, acceleration_factor: float) -> float:
    """Real time covered by the sliding window of a Trend Alarm."""
    check_acceleration_factor(acceleration_factor)
    return thresholds.trend_window_minutes * 60 / acceleration_factor


def exceeds_trend_rate(
    parameter: Parameter,
    measured_per_hour: float,
    thresholds: Thresholds,
    *,
    acceleration_factor: float,
) -> bool:
    """Whether a slope measured on real `ts` calls for a Trend Alarm, rising or falling.

    The measured slope is brought back to the physical one before it is compared, so only
    physical values need to be shown.
    """
    check_acceleration_factor(acceleration_factor)
    physical_per_hour = measured_per_hour / acceleration_factor
    return abs(physical_per_hour) > thresholds.of(parameter).trend_per_hour


# Share of the window the Readings must span for a slope to count (ADR 0006).
TREND_MIN_FILL = 0.8


def trend_rate_per_hour(
    readings: Iterable[tuple[int, float]],
    thresholds: Thresholds,
    *,
    acceleration_factor: float,
) -> float | None:
    """The physical rate of change per hour of one Parameter at one Station (ADR 0006), signed.

    `readings` are (ts in epoch ms, value) pairs in any order. The window ends at the newest
    Reading and includes its start. None when the Readings in it span less than 80 % of it: no
    Trend Alarm opens then, and an active one keeps its state. This is the reference that other
    implementations are checked against; it costs a pass over every Reading.
    """
    window_ms = trend_window_seconds(thresholds, acceleration_factor=acceleration_factor) * 1000
    readings = list(readings)
    if not readings:
        return None
    newest = max(ts for ts, _ in readings)
    in_window = [(ts, value) for ts, value in readings if ts >= newest - window_ms]
    oldest = min(ts for ts, _ in in_window)
    if newest - oldest < TREND_MIN_FILL * window_ms:
        return None
    # Seconds from the window's first Reading, so the sums keep their precision.
    xs = [(ts - oldest) / 1000 for ts, _ in in_window]
    ys = [value for _, value in in_window]
    n = len(xs)
    x_mean, y_mean = sum(xs) / n, sum(ys) / n
    spread = sum((x - x_mean) ** 2 for x in xs)
    per_second = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys, strict=True)) / spread
    return per_second * 3600 / acceleration_factor
