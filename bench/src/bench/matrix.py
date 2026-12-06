"""The experiment matrix: which conditions to run, and where each one's traffic goes.

A condition is one Backend, one protocol variant, one Network Profile and one number of
Stations, repeated `reps` times. The protocol of the experiment is in CLAUDE.md: 300 messages at
5 msg/s from 1 Station, 3 repetitions, 3 Backends x 4 variants x 3 profiles; the load test (1,
10 and 50 Stations) is ideal only, MQTT QoS 1 and HTTP keep-alive.
"""

from dataclasses import dataclass
from typing import get_args

from contracts import VARIANTS, Backend, NetworkProfile, Protocol, Variant

BACKENDS: tuple[Backend, ...] = get_args(Backend)
PROFILES: tuple[NetworkProfile, ...] = get_args(NetworkProfile)
LOAD_STATIONS = (1, 10, 50)
LOAD_VARIANTS: tuple[tuple[Protocol, Variant], ...] = (("mqtt", "qos1"), ("http", "keepalive"))

MQTT_PORT = 1883
HTTP_PORTS: dict[str, int] = {"custom": 8000, "thingsboard": 8080, "tig": 8080}


@dataclass(frozen=True)
class Condition:
    backend: Backend
    protocol: Protocol
    variant: Variant
    profile: NetworkProfile
    stations: int
    rep: int

    @property
    def run_id(self) -> str:
        return f"{self.backend}-{self.variant}-{self.profile}-s{self.stations}-r{self.rep}"

    @property
    def server_port(self) -> int:
        return MQTT_PORT if self.protocol == "mqtt" else HTTP_PORTS[self.backend]

    @property
    def service(self) -> str:
        """The Compose service a Station connects to (the simulator runs in the container)."""
        if self.backend == "thingsboard":
            return "thingsboard"
        if self.protocol == "mqtt":
            return "mosquitto"
        return "custom" if self.backend == "custom" else "telegraf"


def conditions(
    backends: tuple[Backend, ...] = BACKENDS,
    profiles: tuple[NetworkProfile, ...] = PROFILES,
    reps: int = 3,
    load: bool = False,
) -> list[Condition]:
    """The runs in an order that keeps a Backend up for all of its runs, repetitions last."""
    if load:
        variants = LOAD_VARIANTS
        shapes = [("ideal", stations) for stations in LOAD_STATIONS]
    else:
        variants = tuple((p, v) for p, names in VARIANTS.items() for v in names)
        shapes = [(profile, 1) for profile in profiles]
    return [
        Condition(backend, protocol, variant, profile, stations, rep)
        for backend in backends
        for profile, stations in shapes
        for protocol, variant in variants
        for rep in range(1, reps + 1)
    ]
