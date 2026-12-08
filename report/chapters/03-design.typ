#import "../template.typ": *

= Requirements and design <ch-design>

== Requirements

The functional requirements follow from the application; the quality requirements follow from the
comparative goal.

#figure(
  table(
    columns: (auto, 1fr),
    table.header[Id][Requirement],
    [F1], [A Station reports temperature (°C), pH and turbidity (NTU) several times per second.],
    [F2], [The Backend stores every Telemetry Message once and keeps its history.],
    [F3], [A dashboard shows the latest Readings and their recent history per Station.],
    [F4], [A Threshold Alarm opens when a Parameter leaves its Compliant range; its Severity follows
      the Readings, and it clears when the Parameter returns.],
    [F5], [A Trend Alarm opens when a Parameter changes too fast, even while still Compliant.],
    [F6], [An operator can change a threshold at runtime in the Backend's own tool.],
    [Q1], [All Backends accept the same messages and raise the same Alarms on the same Readings.],
    [Q2], [Every run is repeatable: same Readings, same network conditions, same measurement.],
    [Q3], [Latency, loss, bytes per message and CPU and RAM are measured the same way everywhere.],
  ),
  caption: [Functional (F) and quality (Q) requirements.],
)

Requirement Q1 is the hard one. The three Backends are written in three different tools, a
Python service, ThingsBoard's rule engine and Grafana's Flux queries, by three different people.
They can only be compared if they implement one written contract.

== Information model: the Telemetry Message

A Station sends one Telemetry Message per instant, with one Reading per Parameter
(@fig-message). `seq` numbers the messages of a run, so that loss can be counted; `ts` is the
wall-clock time in epoch milliseconds, so that latency can be measured. Each Backend's adapter
converts this canonical form to what it expects, for example ThingsBoard's `{ts, values}`.

#figure(
  image("/report/figures/message.svg", width: 48%),
  caption: [The canonical Telemetry Message.],
) <fig-message>

The contract is a Python package, `contracts`, that every other package depends on and none copies.
It holds the message model (with Pydantic), the JSON Schema generated from it, the MQTT topic
`stations/<station_id>/telemetry` and the HTTP paths, the thresholds and the Severity function.
Only physically impossible messages are rejected: unknown or missing fields, a malformed
`station_id`, a negative `seq`, a `ts` that is not 13 digits, a pH outside 0–14 or a negative
turbidity (ADR 0003).

== Severity and Threshold Alarms

Each Parameter has two thresholds on each side that split its values into three Severities
(@fig-severity). A value exactly on a threshold gets the milder Severity, so every rule is written
with strict comparisons; 25.0 °C is Compliant and 30.0 °C is Warning. The shared file
`config/severity-cases.yaml` lists Readings with their expected Severity, and each Backend's rule
is tested against it, including ThingsBoard's script and Grafana's query, which cannot import the
Python package.

#figure(
  image("/report/figures/severity.svg", width: 80%),
  caption: [Severity bands of the three Parameters (starting values in `config/thresholds.yaml`).],
) <fig-severity>

The Alarm lifecycle is part of the contract: at most one active Threshold Alarm and one active
Trend Alarm per (Station, Parameter). A Parameter going from Warning to Critical and back stays in
*the same* Alarm, whose Severity moves; the Alarm clears when the Parameter is Compliant again.
This rule ruled out several tool features that would have been simpler, as @ch-backends shows.

== Trend Alarms

A Threshold Alarm comes late for a slow drift: a river warming by 4 °C per hour is still
Compliant at 22 °C, but is heading for trouble. A Trend Alarm opens when a Parameter changes
faster than a physical rate (temperature 2 °C/h, pH 0.5 per hour, turbidity 20 NTU/h, rising or
falling) over a sliding window of 15 minutes. Its Severity is always Warning.

How to compute the rate was decided on measurements (ADR 0006). The slope is the least-squares fit
of the raw Readings against `ts` (@fig-trend). Simpler estimators failed in simulation: the last
Reading minus the first opened and closed the Alarm seven times in a single drift, because it
rests on two noisy values. The slope only counts when the window is at least 80 % full; without
that rule, 20 four-hour nominal runs produced between 44 and 172 false Trend Alarms.

#figure(
  image("/report/figures/trend.svg", width: 70%),
  caption: [A Trend Alarm: the least-squares slope over the window, compared with a physical rate.],
) <fig-trend>

Waiting 15 minutes for a window to fill is impractical in a demonstration. Scenarios can therefore
play faster than real time by an *Acceleration Factor*: at ×60, one real minute stands for one
hour of water behaviour. The timestamps stay real, so each Backend divides the measured slope by
the factor and shortens its window to 15 ÷ factor real minutes; users still see physical units
(ADR 0003). Measurement runs never use acceleration.

== Architecture overview

@fig-chain is the functional view. A run starts the simulator with a Scenario, a
protocol variant and a Network Profile; the Stations send to the single Backend that is up; the
Backend stores, raises Alarms and pushes to its dashboard; and the bench, outside, measures what
arrived and when. The operational view is one `docker-compose.yml` with a profile per Backend and
pinned image versions: ThingsBoard 4.3.1.9, PostgreSQL 17 and 18, Eclipse Mosquitto 2.0.23,
Telegraf 1.40.4, InfluxDB 2.7.12 and Grafana 12.4.16.
