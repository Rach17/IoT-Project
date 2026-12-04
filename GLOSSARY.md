# Water-Quality Monitoring

A simulated IoT chain that carries water-quality readings from virtual sensors to cloud backends, which store them, display them and raise alarms. The same chain is built several ways so the approaches can be compared.

## Field

**Station**:
One monitoring point in the water, identified by a station id, that carries one sensor per parameter.
_Avoid_: Device, node, site

**Parameter**:
One of the three monitored water properties: temperature (°C), pH, or turbidity (NTU).
_Avoid_: Metric, variable, measure

**Sensor**:
The simulated source of one parameter's readings at a station, with the traits of a real sensor (range, resolution, noise). Real sensor models are only examples of these traits.
_Avoid_: Probe, capteur

**Reading**:
One value of one parameter at a station at one instant (for example, pH = 7.1).
_Avoid_: Measurement, mesure, sample, data point

**Telemetry Message**:
What a station sends at one instant: one reading per parameter, plus the station's id and the time.
_Avoid_: Frame, trame, packet, payload

## Quality rules

**Threshold**:
A parameter value that separates two severities.
_Avoid_: Limit, bound, norm

**Severity**:
How far a reading is from acceptable: **Compliant**, **Warning** or **Critical**, decided by the thresholds.
_Avoid_: Level, status, state

**Alarm**:
The record of an abnormal condition on one parameter of one station, from the moment it opens until it clears. There are two kinds: Threshold Alarms and Trend Alarms.
_Avoid_: Alert (an alert is only the visual notification of an alarm), incident, event

**Threshold Alarm**:
An alarm that opens when a parameter leaves Compliant and clears when it returns. Its severity follows the readings. A station has at most one active Threshold Alarm per parameter.

**Trend Alarm**:
An alarm that opens when a parameter changes too fast over a sliding window, even while still Compliant, and clears when the change slows down. Its severity is always Warning. A station has at most one active Trend Alarm per parameter.
_Avoid_: Drift alarm, slope alarm

## Experiments

**Scenario**:
A scripted sequence of conditions that the simulator plays out (nominal, sudden turbidity spike, or thermal drift with acidification).
_Avoid_: Test case, use case

**Backend**:
One of the three cloud-side architectures under comparison: **ThingsBoard** (a ready-made IoT platform), **Custom** (a REST API and a relational database written by us) and **TIG** (open-source parts assembled by configuration around a time-series database).
_Avoid_: Server, cloud, platform (except for ThingsBoard)

**Pipeline**:
One complete way of carrying telemetry messages to a backend, named by its protocol and its backend (for example, MQTT → ThingsBoard).
_Avoid_: Chain, stack, setup

**Acceleration Factor**:
How many times faster than real life a scenario plays out (×60 means one real minute stands for one hour of water behaviour). Readings are still stamped in real time.
_Avoid_: Speed-up, time scale, simulated time

**Network Profile**:
A named set of emulated network conditions (delay, jitter, loss) between the stations and the backends: *ideal*, *4G* or *degraded*.
_Avoid_: Network condition, link type

**End-to-end Latency**:
The time from the moment a reading is generated to the moment it comes back from the backend to a subscribed client on the same machine as the simulator.
_Avoid_: Delay, response time, lag
