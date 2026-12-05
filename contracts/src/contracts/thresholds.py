"""Thresholds, and the reference rules that apply them.

Backends that cannot import Python implement the same rules and check them against
config/severity-cases.yaml.
"""

from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class Parameter(StrEnum):
    TEMPERATURE = "temperature"
    PH = "ph"
    TURBIDITY = "turbidity"


class Severity(StrEnum):
    COMPLIANT = "compliant"
    WARNING = "warning"
    CRITICAL = "critical"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Band(_Strict):
    """The values beyond which a Severity applies. The thresholds themselves are outside it."""

    below: float | None = None
    above: float | None = None

    def contains(self, value: float) -> bool:
        return (self.below is not None and value < self.below) or (
            self.above is not None and value > self.above
        )


class ParameterThresholds(_Strict):
    warning: Band
    critical: Band
    trend_per_hour: float = Field(gt=0, description="Physical rate that opens a Trend Alarm")


class Thresholds(_Strict):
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
    limits = thresholds.of(parameter)
    if limits.critical.contains(value):
        return Severity.CRITICAL
    if limits.warning.contains(value):
        return Severity.WARNING
    return Severity.COMPLIANT


def _require_positive(acceleration: float) -> None:
    if not acceleration > 0:
        raise ValueError(f"Acceleration Factor must be positive, got {acceleration}")


def trend_window_seconds(thresholds: Thresholds, *, acceleration: float) -> float:
    """Real time covered by the sliding window of a Trend Alarm."""
    _require_positive(acceleration)
    return thresholds.trend_window_minutes * 60 / acceleration


def exceeds_trend_rate(
    parameter: Parameter,
    measured_per_hour: float,
    thresholds: Thresholds,
    *,
    acceleration: float,
) -> bool:
    """Whether a slope measured on real `ts` calls for a Trend Alarm, rising or falling.

    The measured slope is brought back to the physical one before it is compared, so only
    physical values need to be shown.
    """
    _require_positive(acceleration)
    physical_per_hour = measured_per_hour / acceleration
    return abs(physical_per_hour) > thresholds.of(parameter).trend_per_hour
