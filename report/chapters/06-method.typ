#import "../template.typ": *

= Experimental method <ch-method>

== The experiment matrix

Comparing only two Pipelines, for example MQTT into ThingsBoard against HTTP into Custom, would
confound the protocol with the Backend (ADR 0001). We therefore run every combination: 3 Backends ×
4 protocol variants × 3 Network Profiles, each repeated 3 times, for 108 runs (@fig-matrix). Each
run sends 300 Telemetry Messages at 5 msg/s from one Station playing the nominal Scenario, without
acceleration. A load test then runs 10 and 50 Stations, on the ideal profile only, over MQTT QoS 1
and HTTP keep-alive, for 36 more runs. The figures in @ch-results are means over the 3 repetitions.

#figure(
  image("/report/figures/matrix.svg", width: 78%),
  caption: [The experiment matrix: each cell is one condition, each dot one repetition.],
) <fig-matrix>

== Metrics

/ End-to-end Latency: the time from a Reading's `ts` to the moment it comes back from the Backend to
  a client subscribed to it on the simulator's machine (ADR 0002, @fig-latency). Both instants are
  read from the same clock, so no clock synchronisation is needed, and the path includes ingestion,
  storage and the push to a dashboard client: exactly what an operator waits for. The client is a
  WebSocket subscription for Custom and ThingsBoard. Grafana has no push feed, so for TIG the bench
  polls InfluxDB every 100 ms, and TIG's latency includes Telegraf's flush and the poll. We report
  the 50th, 95th and 99th percentiles and the maximum of the 300 latencies.
/ Loss: the Telemetry Messages sent minus the distinct (`station_id`, `seq`) the Backend holds after
  the run (ADR 0005). It is read from the Backend's storage, never from the sender's view of success.
/ Bytes per message: all Ethernet frames between the Station and the Backend's port, both
  directions, resends included, divided by the messages sent. A tcpdump sidecar
  (`nicolaka/netshoot`) joins the simulator container's network namespace as soon as it exists and
  writes a capture, which the bench parses.
/ CPU and RAM: `docker stats` sampled on every container of the Backend during the run window and
  summed across them: CPU in percent of one core, RAM in MiB.

#figure(
  image("/report/figures/latency.svg", width: 78%),
  caption: [How a latency is measured: one clock, from the stamp to the arrival at the subscriber.],
) <fig-latency>

== Procedure

One command, `bench run`, runs one condition end to end: it brings up the right Backend if needed
(provisioning ThingsBoard), starts the containerised simulator under the Network Profile, attaches
the capture sidecar, samples `docker stats`, subscribes for latency, and finally reads back what
the Backend holds, writing a `result.json` next to the raw files. `bench matrix` runs every
condition, Backend by Backend, and skips the runs already done, so a failure costs only a rerun of
the same command; the whole matrix takes about two hours. `bench charts` draws the charts from the
results. Nothing is measured by hand.

== Limits of the measurement

- *One machine.* The Backends share the CPU and memory of the laptop that runs the simulator and
  the bench. The absolute numbers depend on that machine; the comparisons between Pipelines are
  what we rely on.
- *Uplink-only emulation.* Replies from the Backend are not delayed or lost, which favours protocols
  that wait for acknowledgements (QoS 1, HTTP) over a real two-way impaired link.
- *Different observation points.* Latency for TIG is observed by polling at 100 ms, the others by
  push. ThingsBoard's latest-value subscription does not push a resent message older than the
  latest one, so a few MQTT messages under loss are counted as held but have no latency.
- *Defaults.* Each Backend runs with its default tuning. Telegraf's one-second flush, for example,
  is a configuration choice, not a limit of the stack.
- *Three repetitions* per condition give a mean, not a confidence interval; differences of a few
  milliseconds between Backends on the same profile should not be over-read.
