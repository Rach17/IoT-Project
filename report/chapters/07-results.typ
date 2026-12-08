#import "../template.typ": *

= Results and discussion <ch-results>

All figures are means over three runs; the full table is in the appendix (@tab-all).

== Latency: the Backend, then the network

#figure(
  grid(
    columns: 2,
    column-gutter: 10pt,
    image("/report/figures/chart-latency.svg"), image("/report/figures/chart-latency-http.svg"),
  ),
  caption: [Median End-to-end Latency per Network Profile, over MQTT QoS 1 (left) and HTTP
    keep-alive (right). The ranking is the same; HTTP adds a few milliseconds.],
) <fig-res-latency>

On the ideal profile the Backend is the whole story (@fig-res-latency). The Custom Backend returns
a Reading in *8 ms*: one validation, one insert and one in-process broadcast. ThingsBoard takes
*63 ms*, the price of its rule engine, its queues and its subscription service. TIG takes about
*600 ms*, and its 95th percentile sits just above one second in every condition: a Reading waits
up to Telegraf's one-second flush before it reaches InfluxDB, half a second on average, then up to
100 ms for the bench's poll. TIG is not slow at processing; it is tuned to batch.

Under the 4G profile every Pipeline adds roughly the emulated 50 ms; under the degraded profile it
adds roughly 200 ms, and the differences between Custom and ThingsBoard shrink to about 60 ms. On a
poor link, the choice of Backend matters less than the network.

== The protocol effect shows in the tail

#figure(
  image("/report/figures/chart-tail.svg", width: 78%),
  caption: [95th-percentile latency under the degraded profile, per protocol variant.],
) <fig-tail>

Medians hide what loss does; the 95th percentile shows it (@fig-tail). With 5 % of packets lost, a
dropped TCP segment waits for a retransmission timeout, and the messages behind it wait too. MQTT
over a single open connection suffers least (414–614 ms for Custom and ThingsBoard). HTTP
keep-alive is worse because a Station waits for each response before the next request, so one
delayed exchange delays the queue. A *new connection per request* is the worst everywhere
(1.4–1.8 s): every message pays a TCP handshake through the impaired link, so its median is twice
the keep-alive median (413 against 209 ms for Custom), exactly as the uplink delay predicts.

== Loss: TCP hides it, until the Backend cannot keep up

No Telemetry Message was lost in any single-Station run, on any profile, even QoS 0 under 5 %
packet loss. This is the most counter-intuitive result and the most useful: MQTT QoS 0 and HTTP
both run over TCP, which resends lost segments, so *network* loss becomes latency, not missing
data. QoS 1 protects against something else, the loss of messages inside a broker or client that
crashes or disconnects, which our runs did not provoke. Choosing QoS 1 for a link that merely drops
packets buys nothing measurable here, at the cost of 72 more bytes per message.

== Bytes per message

#figure(
  image("/report/figures/chart-bytes.svg", width: 78%),
  caption: [Bytes on the wire per Telemetry Message, both directions, ideal profile.],
) <fig-bytes>

The protocol decides the traffic (@fig-bytes). A Telemetry Message is about 100 bytes of JSON. MQTT
QoS 0 adds only TCP/IP framing and its own short header: about *255 bytes* per message on the wire,
acknowledgements included. QoS 1 adds the `PUBACK` and its acknowledgement: about *330*. HTTP
keep-alive needs about *700*, as every request carries a request line and headers and every reply a
status and headers; ThingsBoard's replies are larger, hence *1020*. A new connection per request
adds the TCP handshake and teardown: about *1200*, and *1460* for ThingsBoard. For a Station on a
metered cellular plan sending five messages per second, MQTT QoS 0 uses about 110 MB per day and
HTTP with new connections about 520 MB: a factor of five for the same data.

== CPU and memory

#figure(
  image("/report/figures/chart-resources.svg", width: 74%),
  caption: [Backend RAM and CPU for one Station over MQTT QoS 1, all of the Backend's containers summed.],
) <fig-res>

The resource footprints differ by an order of magnitude (@fig-res). ThingsBoard's Java node and its
PostgreSQL use *1.5 GiB* of RAM and a third of a core for one Station sending five messages per
second. TIG's three containers use about *525 MiB*. Custom uses *76 MiB* and
under 5 % of a core. A platform carries the cost of every feature it offers, whether a project uses
it or not.

== Load test: 1, 10 and 50 Stations

#figure(
  grid(
    columns: 3,
    column-gutter: 4pt,
    image("/report/figures/chart-load-qos1.svg"),
    image("/report/figures/chart-load-http.svg"),
    image("/report/figures/chart-load-cpu.svg"),
  ),
  caption: [Load test on the ideal profile: 95th-percentile latency over MQTT QoS 1 (left) and HTTP
    keep-alive (centre), and Backend CPU over HTTP keep-alive (right).],
) <fig-load>

At 50 Stations, 250 Telemetry Messages per second, two behaviours stand out (@fig-load).

*ThingsBoard scales in latency and pays in CPU.* Its 95th percentile barely moves (127 to 214 ms
over MQTT), but its CPU climbs to 2.9 cores over MQTT and 4.4 cores over HTTP. TIG follows the same
pattern, with latency still dominated by the flush and CPU up to 3.7 cores over HTTP. Both platforms
spread work over threads and containers.

*The Custom Backend's MQTT path saturates.* Over HTTP keep-alive it stays the fastest at 50 Stations
(37 ms at the 95th percentile, 0.6 core), because the web server handles requests concurrently.
Over MQTT QoS 1, however, its median latency jumps from 7 ms at 10 Stations to *3.6 s* and *4.1 %* of the
messages are lost. Its CPU, half a core, shows it is not out of computing power. The most likely
cause, which we have not yet verified, is that one MQTT subscription is consumed one message at a
time, each awaiting its database insert: when messages arrive faster than that loop, the broker
queues them for the persistent session, latency grows through the run, and once Mosquitto's
per-client queue limit is reached it drops the excess. Inserting in batches or consuming with
several workers would be the fix. This is the price of writing a Backend ourselves: the defaults
are ours too.

== Summary

#figure(
  table(
    columns: (1.25fr, 1fr, 1fr, 1fr),
    table.header[Criterion][Custom][ThingsBoard][TIG],
    [Median latency, ideal], [*8 ms*], [63 ms], [≈ 600 ms],
    [RAM for one Station], [*76 MiB*], [1.5 GiB], [525 MiB],
    [CPU at 50 Stations, HTTP], [*0.6 core*], [4.4 cores], [3.7 cores],
    [Scales over MQTT to 50 Stations], [no (as built)], [*yes*], [*yes*],
    [Change a threshold at runtime], [REST call], [*dashboard form*], [edit, regenerate, restart],
    [Features we did not build], [none], [*users, devices, rules UI*], [*dashboards, alerting UI*],
    [Effort to build], [highest], [medium, in a GUI], [*lowest*],
  ),
  caption: [The three Backends side by side. Bold marks the best on each line.],
) <tab-summary>

For water-quality monitoring, where Readings come every few seconds and an Alarm within a second is
plenty, all three meet the need. The choice depends on what else matters (@tab-summary). *ThingsBoard*
suits a team that wants device management, users and alarms out of the box and can afford its memory.
*TIG* suits monitoring and dashboards first, where a one-second delay is irrelevant and Grafana's
visual work is free. A *Custom* Backend suits tight latency, small hardware (an edge gateway) or
unusual logic, as long as the team accepts building and hardening every piece. And on any of them,
MQTT over a persistent connection is the cheapest and most robust way to send.
