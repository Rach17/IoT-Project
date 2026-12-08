#import "../template.typ": *

= Background <ch-background>

This chapter recalls the concepts from the course that shaped the project: layered IoT
architectures, the place of the cloud, the application protocols, and the components of an IoT
system.

== Layered IoT architecture

An IoT architecture says where each responsibility lives on the path from a physical quantity to
a decision. The simplest reference model has three layers: *perception* (sensors and actuators),
*network* (carrying the data) and *application* (the service delivered to the user). It is easy
to explain but hides where data is stored and analysed. The five-layer model splits the top in
three: *transport*, *processing* (storage, analysis, rules), *application* (dashboards, alerts)
and *business* (the decisions the system supports). @fig-layers maps our project onto it.

#figure(
  image("/report/figures/layers.svg", width: 78%),
  caption: [Our project on the five-layer model. The processing layer is where the three Backends
    differ most.],
) <fig-layers>

The mapping makes the comparison precise. The perception and transport layers are shared: the
same simulated Stations and the same protocols feed every Backend. The processing and
application layers are what we build three times. The business layer is the reason for the
system: deciding, from Alarms, whether the water is safe.

== Cloud, fog and edge

In a cloud-based architecture, things send their data through a network to remote storage and
compute. The course lists its advantages, elastic power, central management and a global view,
and its limits: *latency, bandwidth, dependence on connectivity and cost*. Fog and edge computing
move part of the processing closer to the things to answer those limits. Our three Backends are
all cloud-side designs; what we measure, latency, bytes on the wire and the effect of a poor
link, are exactly the limits the course names. Running them on one machine is a stand-in for a
cloud deployment: a managed virtual machine or container service would host the same Compose
services unchanged, but we did not deploy to one.

== Application protocols: MQTT and HTTP

IoT protocols are organised by layer: physical and link (Wi-Fi, BLE, LoRa, cellular), network
(IPv6, 6LoWPAN), transport (TCP, UDP) and application (MQTT, CoAP, HTTP, AMQP). Our Stations are
simulated, so the lower layers are those of the host; we compare the two application protocols
most used to reach a cloud backend.

/ MQTT: a publish/subscribe protocol over TCP. A client publishes a message on a *topic* to a
  *broker*, which forwards it to every subscriber of that topic. The connection stays open, and the
  fixed header is two bytes. *QoS 0* sends a message at most once, with no acknowledgement; *QoS 1*
  sends it at least once and waits for a `PUBACK`, resending if none comes.
/ HTTP: a request/response protocol, here a `POST` of the JSON Telemetry Message. Each request
  carries a request line and headers, and each gets a response. With *keep-alive*, one TCP
  connection carries many requests; with a *new connection per request*, every message pays a TCP
  handshake and teardown.

Both run over TCP, so both inherit its resending of lost packets. Neither uses TLS in this
project: encryption would add the same handshake cost to every Pipeline and was left out to keep
the comparison about the protocols themselves.

== Connectivity and network conditions

Of the five connectivity families in the course (cellular, short range, LPWAN, satellite and
wired), a water-quality Station in a river or a reservoir is most often on *cellular*: wide
coverage, moderate power and a data rate far above what a few Readings per second need. Cellular
links have delay and jitter, and in poor coverage they lose packets. We therefore emulate three
Network Profiles: *ideal* (no impairment), *4G* (about 50 ms of delay, 10 ms of jitter, 0.5 %
loss) and *degraded* (200 ms of delay, 5 % loss).

== Components of an IoT system

Chapter 4 of the course organises an IoT system around seven logical components, which do not
have to be seven machines. @fig-components shows how each one appears in our project.

#figure(
  image("/report/figures/components.svg", width: 88%),
  caption: [The seven components of an IoT system, and where each lives in the project. The
    Analysis component is our Alarm rules.],
) <fig-components>

Two of these components are a choice between well-known families, and the project makes both
choices in different Backends:

- *Database.* A relational database (PostgreSQL) stores structured rows and answers any query; a
  time-series database (InfluxDB) indexes measurements by time and makes windowed aggregates
  cheap. Custom and ThingsBoard use the first, TIG the second.
- *Web service.* REST suits request/response exchanges such as reading a history or changing a
  threshold; a WebSocket keeps a two-way channel open and pushes new Readings to a live dashboard
  without polling. The Custom Backend offers both, and our latency measurement relies on the push.

== Design methodology

The course proposes ten design steps, from objectives and requirements to application
development. @tab-steps shows where each step is in this project.

#figure(
  table(
    columns: (auto, 1fr, 1.6fr),
    align: (center, left, left),
    table.header[Step][Design activity][In this project],
    [1], [Objectives and requirements], [@ch-design: functional and quality requirements],
    [2], [Process model], [Stations measure, Backends store and raise Alarms, operators watch],
    [3], [Domain model], [Glossary: Station, Parameter, Reading, Alarm, Severity …],
    [4], [Information model], [The Telemetry Message and its JSON Schema],
    [5], [Service specification], [MQTT topics, REST paths, the WebSocket feed],
    [6], [IoT components], [@fig-components],
    [7], [Functional view], [@fig-chain and the three Backend pipelines],
    [8], [Operational view], [Pinned images, Compose profiles, one Backend at a time],
    [9], [Integration], [Integration tests per Pipeline, run before any measurement],
    [10], [Application development], [Three dashboards and the bench],
  ),
  caption: [The ten design steps of the course, applied.],
) <tab-steps>
