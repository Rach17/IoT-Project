#import "../template.typ": *

= Conclusion <ch-conclusion>

== What we built

In five days, a team of five built a complete IoT chain from simulated device to cloud dashboard,
three times. Simulated Stations with realistic Sensors play scripted Scenarios and send over MQTT
or HTTP through an emulated cellular link. Three Backends, a ready-made platform, our own service
and an open-source time-series stack, store every Reading, display it and raise the same Threshold
and Trend Alarms, because all three implement one written contract and are tested against the same
cases. A bench measures every Pipeline without a human in the loop.

== What we learned

- *A contract first makes parallel work possible.* Writing the message, the thresholds and the
  Alarm rules on day one, as code and as shared test cases, let five people build in three tools and
  still raise the same Alarms. Most of our ADRs record where a tool's behaviour collided with that
  contract and how we kept it.
- *The Backend decides latency on a good link; the network decides it on a bad one.* From 8 ms to
  600 ms on the ideal profile, the gaps shrink to tens of milliseconds once 200 ms of delay is added.
- *TCP turns loss into delay.* With 5 % packet loss no message went missing; the cost appeared in
  the 95th percentile, and was highest for a new HTTP connection per message.
- *MQTT is the frugal choice.* It used three to five times fewer bytes than HTTP for the same
  Readings, which matters on a metered cellular link and on a battery.
- *Every option has a bill.* ThingsBoard pays in memory for features we did not have to build; TIG
  pays in freshness for dashboards it gives for free; Custom pays in effort, and in the scaling
  problem we left in its MQTT consumer.

These results connect directly to the course. The five-layer model told us where the three
Backends differ (processing and application) and where they must not (perception and transport).
The limits the course lists for cloud architectures, latency, bandwidth and dependence on
connectivity, are what the bench measured. The seven components and the ten design steps of
chapter 4 gave the project its structure, from requirements to the application.

== Future work

- *Close the loop with an actuator.* The command path of chapter 4 runs from the application back to
  the device. A planned extension is an intake shut-off valve on each Station, closed when a
  turbidity Alarm turns Critical, in all three Backends.
- *Fix and re-measure the Custom MQTT path* with batched inserts or several consumers, and extend
  the load test to a few hundred Stations.
- *Impair both directions* of the link, and add TLS, to approach a real cellular deployment.
- *Deploy to a cloud provider*, for example on a managed virtual machine or container service, to
  replace the emulated network with a real one and compare.
- *Move processing to the edge*, running the Alarm rules on a gateway near the Stations, as the
  fog and edge layers of the course suggest, and measure what it saves.
