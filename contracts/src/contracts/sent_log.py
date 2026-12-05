"""The sent-log: one JSON line per Telemetry Message the simulator tried to send."""

from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from contracts.telemetry import EpochMillis, Seq, StationId

_VARIANTS = {"mqtt": {"qos0", "qos1"}, "http": {"keepalive", "new_connection"}}


class SentRecord(BaseModel):
    """One line of `runs/<id>/sent.jsonl`.

    Latency is computed from `ts` and loss from gaps in `seq`. `ok` and `error` tell a send that
    failed apart from a message lost on the way.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    station_id: StationId
    seq: Seq
    ts: EpochMillis
    backend: Literal["thingsboard", "custom", "tig"]
    protocol: Literal["mqtt", "http"]
    variant: Literal["qos0", "qos1", "keepalive", "new_connection"]
    network_profile: Literal["ideal", "4g", "degraded"]
    bytes: int = Field(ge=0, description="Size of the encoded Telemetry Message")
    ok: bool
    error: str | None = None

    @model_validator(mode="after")
    def _fields_agree(self) -> Self:
        if self.variant not in _VARIANTS[self.protocol]:
            raise ValueError(f"{self.variant!r} is not a variant of {self.protocol}")
        if self.ok and self.error is not None:
            raise ValueError("a successful send has no error")
        return self


def sent_log_path(run_id: str, root: Path = Path("runs")) -> Path:
    return root / run_id / "sent.jsonl"
