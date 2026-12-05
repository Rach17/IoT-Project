"""The simulated Sensors: what a real one does to the true value of its Parameter."""

import random
from dataclasses import dataclass
from decimal import Decimal

from contracts import Parameter


@dataclass(frozen=True)
class SensorTraits:
    minimum: float
    maximum: float
    resolution: float
    noise_stddev: float


class Sensor:
    def __init__(self, traits: SensorTraits, *, seed: str) -> None:
        self._traits = traits
        # A string seed gives the same noise in every process (`random` does not use `hash()`).
        self._random = random.Random(seed)
        # Rounding again to the resolution's decimals removes artefacts such as 7.1000000000000005.
        self._decimals = max(0, -int(Decimal(str(traits.resolution)).as_tuple().exponent))

    def read(self, true_value: float) -> float:
        """One Reading: the true value plus Gaussian noise, rounded, then clamped to the range."""
        traits = self._traits
        noisy = true_value + self._random.gauss(0.0, traits.noise_stddev)
        rounded = round(round(noisy / traits.resolution) * traits.resolution, self._decimals)
        return min(max(rounded, traits.minimum), traits.maximum)


# Plausible traits for field Sensors (temperature follows a DS18B20 digital thermometer). The
# ranges stay within what a Telemetry Message accepts, so no Scenario can produce a rejected one.
SENSOR_TRAITS = {
    Parameter.TEMPERATURE: SensorTraits(-55.0, 125.0, resolution=0.0625, noise_stddev=0.05),
    Parameter.PH: SensorTraits(0.0, 14.0, resolution=0.01, noise_stddev=0.01),
    Parameter.TURBIDITY: SensorTraits(0.0, 1000.0, resolution=0.1, noise_stddev=0.2),
}
