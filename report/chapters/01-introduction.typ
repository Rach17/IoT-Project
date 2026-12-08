#import "../template.typ": *

#pagebreak()
= Introduction

== Context

Water utilities, fish farms and environmental agencies watch the same few properties of water:
its temperature, its acidity (pH) and its cloudiness (turbidity). A value out of range, or one
that changes too fast, can mean a discharge upstream, a storm washing soil into a river or a
failing treatment step. Monitoring them continuously is a classic Internet of Things (IoT)
problem: small sensing devices in the field, a network that is not always good, a cloud side that
stores and analyses, and people who need a dashboard and an alarm.

Our module assigned us the technical topic *From IoT device simulation to cloud application*,
applied to *water-quality monitoring with simulated sensors and a cloud dashboard*. The course
chapters on IoT architecture and protocols (chapter 3) and on designing and developing an IoT
system (chapter 4) give the vocabulary and the method; this project applies them end to end.

== Objectives

Building one working chain would show that it can be done. It would not show which choices
matter. We therefore set ourselves a comparative goal:

+ *Simulate* realistic water-quality Stations, including the events that should raise Alarms.
+ *Carry* their Telemetry Messages over the two application protocols the course presents for
  IoT, MQTT and HTTP, under emulated network conditions from ideal to degraded.
+ *Build the cloud side three ways*: a ready-made IoT platform (ThingsBoard), a service written by
  us (Custom), and a stack assembled from open-source parts around a time-series database (TIG).
+ *Raise the same Alarms* in all three, defined once in a shared contract.
+ *Measure* each Pipeline on End-to-end Latency, loss, bytes per message and Backend CPU and RAM,
  and explain the differences.

#figure(
  image("/report/figures/chain.svg", width: 92%),
  caption: [The whole chain. Stations send over an emulated network to one Backend at a time;
    a bench measures every run from outside.],
) <fig-chain>

== Approach in five days

The team of five split the work by component: one person on the simulator and network
emulation, one on ThingsBoard, one on the Custom Backend, one on the Custom dashboard and TIG, and
one on the bench, report and talk. To let five people build in parallel without drifting apart,
the first day produced only *contracts*: the message format, the thresholds and the Alarm rules,
written as a Python package and as files every Backend reads. Every later decision with a
trade-off was written down as an ADR, and every change went through a pull request reviewed by a
teammate, with continuous integration running the linter and 374 unit tests.

#figure(
  image("/report/figures/days.svg", width: 80%),
  caption: [The five days. Contracts first, an integration freeze at the end of day 3, then
    measurement and explanation.],
)

Everything runs locally in Docker Compose, with one Backend started at a time, so that the
conditions can be repeated exactly (ADR 0001). A cloud virtual machine would have given a real
network, but neither repeatable conditions nor a free budget.

== Structure of the report

@ch-background recalls the architecture, protocol and design concepts from the course.
@ch-design states the requirements and the shared contract. @ch-sim describes the device
simulation and the network emulation, and @ch-backends the three Backends. @ch-method explains how
we measured, @ch-results presents and discusses the results, and @ch-conclusion concludes.
