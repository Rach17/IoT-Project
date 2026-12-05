"""The canonical Telemetry Message."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# Shared with the sent-log, which identifies Telemetry Messages by these.
StationId = Annotated[str, Field(pattern=r"^st-[0-9]{2,}$")]
Seq = Annotated[int, Field(ge=0)]
EpochMillis = Annotated[int, Field(description="Epoch milliseconds UTC, wall-clock time")]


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
