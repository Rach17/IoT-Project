"""The sent-log: one JSON line per Telemetry Message the simulator tried to send."""

from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from contracts.telemetry import EpochMillis, Seq, StationId

Backend = Literal["thingsboard", "custom", "tig"]
Protocol = Literal["mqtt", "http"]
Variant = Literal["qos0", "qos1", "keepalive", "new_connection"]
NetworkProfile = Literal["ideal", "4g", "degraded"]
# The variants of each protocol; the first is the one used when none is asked for.
VARIANTS: dict[Protocol, tuple[Variant, ...]] = {
    "mqtt": ("qos1", "qos0"),
    "http": ("keepalive", "new_connection"),
}


class SentRecord(BaseModel):
    """One line of `runs/<id>/sent.jsonl`.

    Latency is computed from `ts`. `ok` says whether the send was confirmed at the sender and
    `error` why not: neither proves that the message was delivered or lost (ADR 0005).
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    station_id: StationId
    seq: Seq
    ts: EpochMillis
    backend: Backend
    protocol: Protocol
    variant: Variant
    network_profile: NetworkProfile
    bytes: int = Field(ge=0, description="Size of the encoded Telemetry Message")
    ok: bool
    error: str | None = None

    @model_validator(mode="after")
    def _fields_agree(self) -> Self:
        if self.variant not in VARIANTS[self.protocol]:
            raise ValueError(f"{self.variant!r} is not a variant of {self.protocol}")
        if self.ok and self.error is not None:
            raise ValueError("a successful send has no error")
        return self


def sent_log_path(run_id: str, root: Path = Path("runs")) -> Path:
    return root / run_id / "sent.jsonl"
