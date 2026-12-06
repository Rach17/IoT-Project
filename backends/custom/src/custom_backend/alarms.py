"""The Custom Backend's Alarm rules: Threshold and Trend Alarms, evaluated on each Reading."""

from collections import deque
from collections.abc import Iterable
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from contracts import (
    Parameter,
    Severity,
    TelemetryMessage,
    Thresholds,
    check_acceleration_factor,
    classify,
    exceeds_trend_rate,
    trend_window_seconds,
)
from contracts.thresholds import TREND_MIN_FILL


class AlarmKind(StrEnum):
    THRESHOLD = "threshold"
    TREND = "trend"


class Alarm(BaseModel):
    """One Alarm, from the moment it opens until it clears. Times are Reading `ts`, epoch ms."""

    model_config = ConfigDict(frozen=True)

    id: UUID = Field(default_factory=uuid4)
    station_id: str
    parameter: Parameter
    kind: AlarmKind
    severity: Severity
    opened_at: int
    updated_at: int = Field(description="When the Severity last changed, or the Alarm opened")
    cleared_at: int | None = None


_Key = tuple[str, Parameter, AlarmKind]
_PARAMETERS = tuple(Parameter)


class _Window:
    """A Station's Readings in the sliding window, with each Parameter's least-squares sums.

    The sums are kept up to date as Readings come and go, so a slope costs the same at any send
    rate; `contracts.trend_rate_per_hour` computes the same one in a pass over every Reading. They
    are counted from an origin `ts` that is moved, and the sums computed again, once it leaves the
    window, so the numbers stay small and the rounding of each removal does not pile up.
    """

    def __init__(self) -> None:
        self._readings: deque[tuple[int, tuple[float, ...]]] = deque()
        self._origin = 0
        self._reset_sums()

    def _reset_sums(self) -> None:
        self._sx = self._sxx = 0.0
        self._sy = [0.0] * len(_PARAMETERS)
        self._sxy = [0.0] * len(_PARAMETERS)

    def _count(self, ts: int, values: tuple[float, ...], sign: float) -> None:
        x = (ts - self._origin) / 1000
        self._sx += sign * x
        self._sxx += sign * x * x
        for i, y in enumerate(values):
            self._sy[i] += sign * y
            self._sxy[i] += sign * x * y

    def add(self, ts: int, values: tuple[float, ...], *, window_ms: float) -> None:
        """Take a Reading in, in time order or late, and let go of those out of the window."""
        if not self._readings or ts >= self._readings[-1][0]:
            self._readings.append((ts, values))
        elif ts >= self._readings[-1][0] - window_ms:
            # Late but still in the window: rare, so its place is found by a scan.
            newer = next(
                (i for i, (kept, _) in enumerate(reversed(self._readings)) if kept <= ts),
                len(self._readings),
            )
            self._readings.insert(len(self._readings) - newer, (ts, values))
        else:
            return
        if len(self._readings) == 1:
            self._origin = ts
        self._count(ts, values, 1.0)
        start = self._readings[-1][0] - window_ms
        while self._readings[0][0] < start:
            self._count(*self._readings.popleft(), -1.0)
        if self._readings[0][0] - self._origin > window_ms:
            self._origin = self._readings[0][0]
            self._reset_sums()
            for reading in self._readings:
                self._count(*reading, 1.0)

    def slopes_per_second(self, *, window_ms: float) -> list[float] | None:
        """Each Parameter's slope per real second; None if the window is less than 80 % full."""
        if self._readings[-1][0] - self._readings[0][0] < TREND_MIN_FILL * window_ms:
            return None
        n = len(self._readings)
        denominator = n * self._sxx - self._sx * self._sx
        if denominator <= 0:
            return None
        return [
            (n * sxy - self._sx * sy) / denominator
            for sy, sxy in zip(self._sy, self._sxy, strict=True)
        ]


class AlarmEngine:
    """Keeps the active Alarms and says which ones each Telemetry Message opens, changes or clears.

    At most one active Alarm of each kind per (Station, Parameter). Everything is in memory: the
    caller keeps the Alarms it is handed, and hands the active ones back after a restart.
    """

    def __init__(
        self,
        thresholds: Thresholds,
        *,
        acceleration_factor: float,
        active: Iterable[Alarm] = (),
    ) -> None:
        # Read on each Reading, so a change applies from the next one.
        self.thresholds = thresholds
        check_acceleration_factor(acceleration_factor)
        self._factor = acceleration_factor
        self._active: dict[_Key, Alarm] = {
            (alarm.station_id, alarm.parameter, alarm.kind): alarm for alarm in active
        }
        self._windows: dict[str, _Window] = {}
        # The newest Reading evaluated per Station; after a restart, the last change of each
        # Alarm taken up, so an older Reading cannot change it.
        self._newest_ts: dict[str, int] = {}
        for alarm in self._active.values():
            newest = self._newest_ts.get(alarm.station_id, alarm.updated_at)
            self._newest_ts[alarm.station_id] = max(newest, alarm.updated_at)

    def active(self) -> list[Alarm]:
        return list(self._active.values())

    def evaluate(self, message: TelemetryMessage) -> list[Alarm]:
        """The Alarms this Telemetry Message opened, changed or cleared, in their new state."""
        thresholds = self.thresholds
        window_ms = trend_window_seconds(thresholds, acceleration_factor=self._factor) * 1000
        values = tuple(getattr(message, parameter) for parameter in _PARAMETERS)
        window = self._windows.setdefault(message.station_id, _Window())
        window.add(message.ts, values, window_ms=window_ms)
        newest = self._newest_ts.get(message.station_id)
        if newest is not None and message.ts < newest:
            # A late Reading counts in the slope from the next one, but the Parameter has been
            # read since, so it says nothing about the Severity now.
            return []
        self._newest_ts[message.station_id] = message.ts

        changed: list[Alarm] = []
        for parameter, value in zip(_PARAMETERS, values, strict=True):
            severity = classify(parameter, value, thresholds)
            changed.append(self._set(message, parameter, AlarmKind.THRESHOLD, severity))
        slopes = window.slopes_per_second(window_ms=window_ms)
        if slopes is not None:  # a window too empty to count leaves Trend Alarms as they are
            for parameter, per_second in zip(_PARAMETERS, slopes, strict=True):
                too_fast = exceeds_trend_rate(
                    parameter, per_second * 3600, thresholds, acceleration_factor=self._factor
                )
                severity = Severity.WARNING if too_fast else Severity.COMPLIANT
                changed.append(self._set(message, parameter, AlarmKind.TREND, severity))
        return [alarm for alarm in changed if alarm is not None]

    def _set(
        self, message: TelemetryMessage, parameter: Parameter, kind: AlarmKind, severity: Severity
    ) -> Alarm | None:
        """Bring one Alarm to `severity`, Compliant clearing it; the Alarm if it changed."""
        key = (message.station_id, parameter, kind)
        alarm = self._active.get(key)
        if alarm is None:
            if severity is Severity.COMPLIANT:
                return None
            alarm = Alarm(
                station_id=message.station_id,
                parameter=parameter,
                kind=kind,
                severity=severity,
                opened_at=message.ts,
                updated_at=message.ts,
            )
        elif severity is Severity.COMPLIANT:
            del self._active[key]
            return alarm.model_copy(update={"cleared_at": message.ts})
        elif severity is alarm.severity:
            return None
        else:
            alarm = alarm.model_copy(update={"severity": severity, "updated_at": message.ts})
        self._active[key] = alarm
        return alarm
