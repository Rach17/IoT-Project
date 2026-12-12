#import "../template.typ": *

= Conclusion <ch-conclusion>

== What we built

A team of five built a complete IoT chain from simulated device to cloud dashboard,
three times. Simulated Stations with realistic Sensors play scripted Scenarios and send over MQTT
or HTTP through an emulated cellular link. Three Backends, a ready-made platform, our own service
and an open-source time-series stack, store every Reading, display it and raise the same Threshold
and Trend Alarms, because all three implement one written contract and are tested against the same
cases. A bench measures every Pipeline without a human in the loop.

== What we learned

- *A contract first makes parallel work possible.* Writing the message, the thresholds and the
  Alarm rules first, as code and as shared test cases, let five people build in three tools and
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

== From the testbed to AWS <sec-aws>

The topic asks for a cloud application. We ran the chain on one machine so that every run could be
repeated and cost nothing (ADR 0001). Step 8 of the course's method, the operational view, asks
where each part would run in production. @fig-cloud answers that for a public cloud.

We chose *Amazon Web Services*, with *AWS IoT Core* as the entry point. It is the broadest IoT
offer of the large providers in 2026, and its managed broker accepts exactly what we measured:
MQTT with QoS 0 and 1 (QoS 2 is not supported) and HTTPS publishing. Microsoft Azure IoT Hub is a
close alternative, stronger for AMQP and edge devices. Two other options are gone: Microsoft
stopped new Azure IoT Central applications in September 2026 and retires the service in 2029,
and Google retired Cloud IoT Core in 2023. AWS has also retired IoT Events and IoT Analytics, so
our Alarm rules would run in Lambda functions or in the Backend itself, not in those services.

#figure(
  image("/report/figures/cloud.svg", width: 100%),
  caption: [Each part of our testbed and the AWS service that would replace it. Perception and
    transport are shared; the processing and application layers keep one row per Backend.],
) <fig-cloud>

- *Perception.* Real Stations would use the AWS IoT Device SDK and authenticate with X.509
  certificates over mutual TLS. Our simulated Stations use no TLS, which future work adds.
- *Transport.* AWS IoT Core replaces Mosquitto and the HTTP endpoints, and a real cellular link
  replaces netem. The Telemetry Message and the topic `stations/<id>/telemetry` stay the same,
  because the contract never named a broker.
- *Custom.* An IoT Core rule sends each message to an AWS Lambda function that runs the Alarm
  engine and writes to Amazon RDS for PostgreSQL. API Gateway's WebSocket API takes the place of
  our broadcast, and Amazon S3 with CloudFront serves the static dashboard.
- *TIG.* An IoT Core rule writes into Amazon Timestream for InfluxDB through the rule engine's
  InfluxDB action (August 2026), which replaces Telegraf. Amazon Managed Grafana keeps our
  generated dashboard and Alarm rules.
- *ThingsBoard.* It runs on Amazon EKS from the same images, or as ThingsBoard Cloud, the vendor's
  hosted edition. It keeps its own MQTT and HTTP endpoints, so it does not need IoT Core.
- *Operation.* Amazon ECS or EKS replaces Docker Compose. CloudWatch replaces `docker stats` for
  resource use, and Amazon SNS can send Alarm notifications by e-mail or SMS.

The measured trade-offs carry over. Only one part of each latency would change: our Backends'
processing stays the same, but a real cellular link and TLS add their own delay. MQTT stays the
frugal protocol, and TCP still turns packet loss into delay. The choice between building,
configuring and assembling also stays, now priced per message and per hour instead of in RAM.

== Future work

- *Close the loop with an actuator.* The command path of chapter 4 runs from the application back to
  the device. A planned extension is an intake shut-off valve on each Station, closed when a
  turbidity Alarm turns Critical, in all three Backends.
- *Fix and re-measure the Custom MQTT path* with batched inserts or several consumers, and extend
  the load test to a few hundred Stations.
- *Impair both directions* of the link, and add TLS, to approach a real cellular deployment.
- *Deploy to AWS* as in @sec-aws, to replace the emulated network with a real one, measure what
  TLS and a real cellular link add, and compare the monthly cost of each Backend.
- *Move processing to the edge*, running the Alarm rules on a gateway near the Stations, as the
  fog and edge layers of the course suggest, and measure what it saves.
