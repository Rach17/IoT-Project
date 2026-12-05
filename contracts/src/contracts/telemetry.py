"""The canonical Telemetry Message."""

from pydantic import BaseModel, ConfigDict, Field


class TelemetryMessage(BaseModel):
    """What a Station sends at one instant: one Reading per Parameter.

    Only physically impossible values are rejected: a rejected message counts as loss in the
    measurements, so a valid Scenario must never be turned away.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)

    station_id: str = Field(pattern=r"^st-[0-9]{2,}$")
    seq: int = Field(ge=0)
    ts: int = Field(description="Epoch milliseconds UTC, wall-clock time")
    temperature: float = Field(description="°C")
    ph: float = Field(ge=0, le=14)
    turbidity: float = Field(ge=0, description="NTU")
