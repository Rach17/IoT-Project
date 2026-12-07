"""The canonical Telemetry Message."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# Shared with the sent-log, which identifies Telemetry Messages by these.
StationId = Annotated[str, Field(pattern=r"^st-[0-9]{2,}$")]
Seq = Annotated[int, Field(ge=0)]
# Exactly 13 digits (2001 to 2286), so a time given in seconds or microseconds is caught.
EpochMillis = Annotated[
    int, Field(ge=10**12, lt=10**13, description="Epoch milliseconds UTC, wall-clock time")
]


def station_ids(stations: int, *, first: int = 1) -> list[str]:
    """The ids of a run's Stations: st-01, st-02, ... from st-<first>. ThingsBoard provisions the
    same ones."""
    return [f"st-{number:02d}" for number in range(first, first + stations)]


class TelemetryMessage(BaseModel):
    """What a Station sends at one instant: one Reading per Parameter.

    Only physically impossible values are rejected: a rejected message counts as loss in the
    measurements, so a valid Scenario must never be turned away.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)

    station_id: StationId
    seq: Seq
    ts: EpochMillis
    temperature: float = Field(description="°C")
    ph: float = Field(ge=0, le=14)
    turbidity: float = Field(ge=0, description="NTU")
