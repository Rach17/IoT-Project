#import "../template.typ": *

#pagebreak()
#heading(numbering: none)[References]

#set par(justify: false)
#set enum(numbering: n => text(fill: blue, weight: 700, "[" + str(n) + "]"))

+ I. Ameur, _Internet of Things, chapter 3: Architecture & Protocols_. Course slides, USTHB, Faculty
  of Computer Science, AI&DS Department, 2026/2027.
+ I. Ameur, _Internet of Things, chapter 4: Designing and Developing an IoT System_. Course slides,
  USTHB, Faculty of Computer Science, AI&DS Department, 2026/2027.
+ OASIS, _MQTT Version 3.1.1_, OASIS Standard, 2014.
+ R. Fielding, M. Nottingham, J. Reschke (eds.), _HTTP Semantics_, RFC 9110, IETF, 2022.
+ oneM2M, _Functional Architecture_, Technical Specification TS-0001.
+ ThingsBoard, _ThingsBoard Community Edition documentation_: rule engine, calculated fields, alarms.
  https://thingsboard.io/docs/
+ InfluxData, _Telegraf_ and _InfluxDB 2.7_ documentation. https://docs.influxdata.com/
+ Grafana Labs, _Grafana alerting_ documentation. https://grafana.com/docs/grafana/latest/alerting/
+ Eclipse Foundation, _mosquitto.conf_ manual page. https://mosquitto.org/man/mosquitto-conf-5.html
+ S. Hemminger et al., _tc-netem(8)_: network emulator, Linux manual page.
+ FastAPI documentation. https://fastapi.tiangolo.com/
+ Amazon Web Services, _AWS IoT Core Developer Guide_: MQTT, HTTPS, rules and rule actions.
  https://docs.aws.amazon.com/iot/latest/developerguide/
+ Amazon Web Services, _AWS IoT Core now supports native InfluxDB routing for time-series data_,
  August 2026. https://aws.amazon.com/about-aws/whats-new/2026/08/aws-iot-core-influxdb/
+ Amazon Web Services, _AWS IoT Events end of support_.
  https://docs.aws.amazon.com/iotevents/latest/developerguide/iotevents-end-of-support.html
+ M. Nygard, _Documenting Architecture Decisions_, 2011 (the ADR format used in `docs/adr/`).
