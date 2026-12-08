#import "../template.typ": *

= Device simulation and network emulation <ch-sim>

The perception and transport layers are simulated, but they are simulated to behave like the real
thing where it matters for the comparison: noisy sensors, scripted events, a Station that keeps
one connection, and a network that delays and drops packets.

== Sensors

A Sensor turns the true value of its Parameter into a Reading the way a real one would: it adds
Gaussian noise, rounds to its resolution and clamps to its range. The traits are plausible for
field sensors; temperature follows a DS18B20 digital thermometer. Each Sensor's noise is seeded by
a string, so a Station produces exactly the same Readings in every run and every process.

#figure(
  table(
    columns: (1fr, auto, auto, auto),
    align: (left, center, center, center),
    table.header[Parameter][Range][Resolution][Noise (σ)],
    [Temperature (°C)], [−55 to 125], [0.0625], [0.05],
    [pH], [0 to 14], [0.01], [0.01],
    [Turbidity (NTU)], [0 to 1000], [0.1], [0.2],
  ),
  caption: [Sensor traits.],
)

== Scenarios

A Scenario is a YAML file that scripts the true values over time: a baseline, a daily cycle (a
cosine that peaks in the afternoon, since photosynthesis raises pH and the sun raises
temperature), and events (`step`, `ramp` and `spike`) whose effects add up. Three Scenarios exist:

- *nominal*: healthy water with only the daily cycle; no Alarm opens. Every measurement run uses it.
- *turbidity spike*: runoff after heavy rain lifts turbidity from 2 to 82 NTU in 5 minutes, then
  it falls back over 45 minutes (@fig-spike).
- *thermal drift and acidification*: a warm, acidic discharge raises temperature by 4 °C/h and
  lowers pH by 0.72 per hour. Both open a Trend Alarm while still Compliant, then a Threshold
  Alarm that goes from Warning to Critical.

#figure(
  image("/report/figures/spike.svg", width: 82%),
  caption: [The turbidity spike Scenario and the Alarms it must open. The Threshold Alarm moves
    from Warning to Critical and back within one Alarm; the fast rise and the slow fall each open
    a Trend Alarm.],
) <fig-spike>

An integration test plays the three Scenarios side by side on three Stations, at ×60, against each
Backend in turn, and checks that each opens exactly the expected Alarms.

== Stations and their pacing

A Station is an asynchronous task that sends one Telemetry Message every 200 ms (5 msg/s) through
an *encoder*, which builds the Backend's payload, and a *transport*: MQTT with QoS 0 or 1, or HTTP
with keep-alive or a new connection per request. Several Stations run in one process, their
schedules spread over one interval so they do not all send in the same instant.

What a Station does when the network is slow had to be decided (ADR 0005), because under the
degraded profile one HTTP request takes at least as long as the interval between two messages.
The Station behaves as its protocol allows on one connection: HTTP waits for each response; MQTT
does not, and QoS 1 publishes overlap, each completing on its own acknowledgement. The timestamp is
taken just before the real send, so a late Station never counts its own waiting as latency, and
lost time is not made up with a burst. No message is skipped or resent by the simulator, so every
run sends exactly the same count.

Each run writes a *sent-log*, one line per Telemetry Message with its `seq`, `ts` and the outcome
of the send. The outcome is not used to count loss: a QoS 0 publish may be written successfully
and still lost, and a QoS 1 publish whose acknowledgement timed out may still arrive.

== Network emulation

On one machine, links are too fast to tell the Pipelines apart, so the Network Profiles are
emulated with Linux `tc netem` inside the simulator's own container (ADR 0004). The container's
entrypoint reads `NETWORK_PROFILE`, sets up the queueing discipline on its interface, then starts
the simulator; a profile other than ideal is refused unless the entrypoint applied it.

#figure(
  table(
    columns: (1fr, auto, auto, auto),
    align: (left, center, center, center),
    table.header[Network Profile][Delay][Jitter][Loss],
    [ideal], [—], [—], [—],
    [4G], [50 ms], [±10 ms], [0.5 %],
    [degraded], [200 ms], [—], [5 %],
  ),
  caption: [The Network Profiles, applied to every packet the Station sends.],
)

Two consequences shape the results. First, only the *uplink* is impaired: what the Backend sends
back (TCP acknowledgements, MQTT `PUBACK`, HTTP responses) is neither delayed nor lost. Applying
netem in both directions would have needed a second emulation point on the Backend side, which
would also slow the Backend's internal traffic. Second, since every outgoing packet pays the
delay, a new HTTP connection pays it twice (handshake, then request) before the message arrives,
while keep-alive pays it once. The 4G profile also sets a high rate limit, which makes netem keep
packets in order despite the jitter.

The simulator waits a few seconds before exiting so that packets still held by netem, or waiting
to be resent by TCP, leave before the container stops; otherwise a run's last messages would be
reported as lost although they were sent.
