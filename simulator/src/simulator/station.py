"""A simulated Station: it plays a Scenario through one Sensor per Parameter."""

from contracts import Parameter, TelemetryMessage, check_acceleration_factor
from simulator.scenario import Scenario
from simulator.sensors import SENSOR_TRAITS, Sensor


class Station:
    """Readings repeat exactly when the `seed`, `station_id`, Scenario, Acceleration Factor and
    sequence of `elapsed_s` values are the same.
    """

    def __init__(
        self,
        station_id: str,
        scenario: Scenario,
        *,
        seed: int,
        acceleration_factor: float = 1.0,
    ) -> None:
        check_acceleration_factor(acceleration_factor)
        self._station_id = station_id
        self._scenario = scenario
        self._acceleration_factor = acceleration_factor
        # One noise stream per Sensor, so Stations sharing a seed do not move together.
        self._sensors = {
            parameter: Sensor(SENSOR_TRAITS[parameter], seed=f"{seed}/{station_id}/{parameter}")
            for parameter in Parameter
        }
        self._seq = 0

    def next_message(self, *, elapsed_s: float, ts: int) -> TelemetryMessage:
        """The next Telemetry Message, with `seq` counting up from 0.

        `elapsed_s` is the real time since the Scenario started. Pass the scheduled send time
        (`seq / rate`) rather than a clock reading, so that a run can be repeated exactly. `ts`
        is wall-clock epoch milliseconds and is never accelerated.
        """
        scenario_seconds = elapsed_s * self._acceleration_factor
        readings = {
            parameter.value: sensor.read(self._scenario.value_at(parameter, scenario_seconds))
            for parameter, sensor in self._sensors.items()
        }
        message = TelemetryMessage(station_id=self._station_id, seq=self._seq, ts=ts, **readings)
        self._seq += 1
        return message
