"""Latency and loss of one run: its sent-log against what the Backend gave back (ADR 0002, 0005)."""

import math
from dataclasses import dataclass
from statistics import fmean

from pydantic import BaseModel

from contracts import SentRecord

# A Telemetry Message is identified by its Station, its `seq` and its `ts`: another run's
# Telemetry Message with the same `seq` has another `ts`, so it is never taken for this one's.
Key = tuple[str, int, int]


@dataclass(frozen=True)
class Arrival:
    """A Telemetry Message seen coming back from the Backend, at `received_ms` (epoch ms, read
    from the same clock as `ts`)."""

    station_id: str
    seq: int
    ts: int
    received_ms: float

    @property
    def key(self) -> Key:
        return (self.station_id, self.seq, self.ts)


class Latency(BaseModel):
    """End-to-end Latency in milliseconds, from `ts` to the arrival."""

    count: int
    mean: float | None
    p50: float | None
    p95: float | None
    p99: float | None
    max: float | None


class Report(BaseModel):
    backend: str
    protocol: str
    variant: str
    network_profile: str
    sent: int  # distinct Telemetry Messages in the sent-log: Stations × count
    held: int  # of those, the ones the Backend holds
    loss: int  # sent − held (ADR 0005)
    loss_percent: float
    # Held, but not seen live by the subscriber: they have no latency, and are not lost.
    unseen: int
    bytes_per_message: float | None
    latency: Latency


def percentile(sorted_values: list[float], percent: float) -> float:
    """Nearest rank: the smallest value that at least `percent` of the values do not exceed."""
    rank = max(1, math.ceil(percent / 100 * len(sorted_values)))
    return sorted_values[rank - 1]


def latency_of(values: list[float]) -> Latency:
    if not values:
        return Latency(count=0, mean=None, p50=None, p95=None, p99=None, max=None)
    ordered = sorted(values)
    return Latency(
        count=len(ordered),
        mean=fmean(ordered),
        p50=percentile(ordered, 50),
        p95=percentile(ordered, 95),
        p99=percentile(ordered, 99),
        max=ordered[-1],
    )


def analyze(sent: list[SentRecord], arrivals: list[Arrival], held: set[Key]) -> Report:
    """`held` is what the Backend stores after the run; `arrivals` what came back live.

    Loss is Stations × count minus the distinct Telemetry Messages held. `ok` in the sent-log is
    not used: a failed send may have arrived, and a successful one may have been lost.
    """
    if not sent:
        raise ValueError("the sent-log is empty")
    first = sent[0]
    sent_keys = {(record.station_id, record.seq, record.ts) for record in sent}
    held_keys = held & sent_keys
    # The first arrival of each Telemetry Message counts: a QoS 1 resend is not a new one.
    first_arrival: dict[Key, float] = {}
    for arrival in arrivals:
        if arrival.key in sent_keys:
            first_arrival.setdefault(arrival.key, arrival.received_ms)
    latencies = [received - key[2] for key, received in first_arrival.items()]
    loss = len(sent_keys) - len(held_keys)
    return Report(
        backend=first.backend,
        protocol=first.protocol,
        variant=first.variant,
        network_profile=first.network_profile,
        sent=len(sent_keys),
        held=len(held_keys),
        loss=loss,
        loss_percent=100 * loss / len(sent_keys),
        unseen=len(held_keys - first_arrival.keys()),
        bytes_per_message=fmean(record.bytes for record in sent),
        latency=latency_of(latencies),
    )
