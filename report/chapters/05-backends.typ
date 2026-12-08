#import "../template.typ": *

= The three Backends <ch-backends>

Each Backend implements the same requirements in a different style: Custom is *written*,
ThingsBoard is *configured inside a platform*, and TIG is *assembled from parts*. Each takes MQTT on
port 1883 and HTTP, stores every Reading, raises the Alarms of @ch-design, and shows a dashboard.

== Custom: a service we wrote

#figure(
  image("/report/figures/custom.svg", width: 92%),
  caption: [The Custom Backend.],
) <fig-custom>

The Custom Backend is a FastAPI application backed by PostgreSQL 17 (@fig-custom). It accepts
`POST /api/telemetry` (204, or 422 for an invalid message) and subscribes to
`stations/+/telemetry` on a Mosquitto broker with QoS 1 and a persistent session, so publishes made
while it restarts are delivered when it is back. Each message is validated with the shared
`contracts` model and inserted into a `telemetry_message` table whose key (`station_id`, `ts`,
`seq`) makes a resent QoS 1 publish harmless. The first time a message is stored, it is broadcast
on the WebSocket `/ws/telemetry`; a subscriber that falls 10 000 messages behind is disconnected
rather than slowing ingestion.

After the broadcast, an in-memory *Alarm engine* evaluates the message: the Severity of each
Parameter, and the Trend slope kept as running least-squares sums, checked against the reference
function of the contract. Alarms are rows of an `alarm` table, updated in place as their Severity
moves, and served by `GET /api/alarms`. Thresholds live in a `thresholds` table, seeded from the
shared YAML file on first start and changed at runtime with `PUT /api/thresholds`.

The dashboard is static HTML, CSS and plain JavaScript (about 700 lines, no build step, no CDN)
served by the same application. It loads each Station's history from the REST API, then follows
`/ws/telemetry` live, draws a chart per Parameter with its threshold bands, and polls the Alarms
once per second. It never computes a Severity itself: it shows the Backend's. The application
takes its store and its MQTT source as parameters, so its tests run against an in-memory store
without a database or a broker.

== ThingsBoard: a platform we configured

#figure(
  image("/report/figures/thingsboard.svg", width: 92%),
  caption: [ThingsBoard. Everything from transport to dashboard runs inside the platform.],
) <fig-thingsboard>

ThingsBoard Community Edition 4.3 is a complete IoT platform: device registry, MQTT and HTTP
transports, a rule engine, storage, alarms and a dashboard builder (@fig-thingsboard). Our work is
configuration, written as code: a provisioning script (`thingsboard-provision`) uses the REST API
to create the devices `st-01` to `st-50`, each with its `station_id` as access token, a `Station`
device profile and a `Water quality` customer, and installs the rule chain, the Trend Alarm fields
and the dashboard from JSON files in the repository. Running it again is safe.

Two platform behaviours forced design decisions:

- *Where the thresholds live* (ADR 0007). The obvious place, the tenant's own attributes, cannot be
  written by a tenant administrator in this version (HTTP 403). The thresholds are therefore server
  attributes of the `Water quality` customer that owns every Station, one number each, so a runtime
  change is one edit, made in a form on the dashboard.
- *How Alarms are raised* (ADR 0008). ThingsBoard 4.3's new *alarm calculated fields* never lower an
  active Alarm's Severity, which breaks our lifecycle rule. Threshold Alarms therefore live in the
  `Station` rule chain: after saving the Readings it fetches the thresholds, a TBEL script gives
  each Parameter its Severity, and the alarm nodes create, update or clear one Alarm per
  Parameter. Trend Alarms do use calculated fields: a script field computes the least-squares
  slope over a rolling window held in memory and stores it as telemetry, and an alarm field opens
  the Warning while its magnitude exceeds the rate.

The least-squares slope in TBEL matches the Python reference to about 10#super[−10].

== TIG: open-source parts we assembled

#figure(
  image("/report/figures/tig.svg", width: 92%),
  caption: [TIG. Telegraf batches Readings into InfluxDB, Grafana queries it for the dashboard and
    the Alarm rules.],
) <fig-tig>

TIG is Telegraf, InfluxDB and Grafana, the usual open-source stack for time-series monitoring
(@fig-tig). Telegraf subscribes to the Mosquitto broker and listens for HTTP posts, parses the JSON,
and writes a `reading` measurement tagged by `station_id`, timestamped by `ts`, into InfluxDB 2.7.
It collects and flushes every second. Grafana 12 reads InfluxDB with Flux queries for its
dashboard and its alert rules.

Grafana's rules hold literal numbers and cannot read our thresholds file, so a small generator
(`tig_backend.grafana`) writes the six rules and the dashboard from `config/thresholds.yaml`, and a
test fails if the committed copies are stale (ADR 0009). Each Threshold rule turns a Station's
newest Reading into a level 0, 1 or 2 and fires while it is above 0, with the Severity in an
annotation, so the Severity moves inside one alert instance. Each Trend rule computes the
least-squares slope in Flux, which matches Python to about 10#super[−12]. Grafana evaluates rules
at most every 10 seconds, and provisioned rules are read-only in its interface: changing a
threshold means editing the file, regenerating and restarting Grafana, the slowest of the three
Backends for this task.

== Dashboards

#figure(
  image("/docs/screenshots/custom-dashboard.png", height: 8.5cm),
  caption: [Custom dashboard: a chart per Parameter with its threshold bands, the latest Reading and
    the active Alarms.],
)

#figure(
  grid(
    columns: 2,
    column-gutter: 8pt,
    image("/docs/screenshots/thingsboard-dashboard.png", width: 100%),
    image("/docs/screenshots/tig-grafana-dashboard.png", width: 100%),
  ),
  caption: [ThingsBoard's dashboard (left) and Grafana's (right), both built with each tool's own
    widgets.],
)

== Building effort

Effort is part of the comparison. @tab-effort counts what each Backend needed beyond its images.
ThingsBoard's code is mostly a provisioning script, but its rule chain and dashboard are large JSON
exports edited in the platform's interface; TIG is the smallest, because Telegraf and Grafana do the
work; Custom is the largest, because every behaviour is ours.

#figure(
  table(
    columns: (1fr, 2fr),
    table.header[Backend][What we wrote],
    [Custom], [840 lines of Python (API, store, MQTT, Alarm engine), 700 lines of dashboard, SQL schema],
    [ThingsBoard], [443 lines of Python (provisioning, Trend fields), rule chain and dashboard as JSON exports],
    [TIG], [381 lines of Python (rule and dashboard generator), 78 lines of Telegraf configuration],
  ),
  caption: [What each Backend took to build, on top of the shared contract (325 lines).],
) <tab-effort>
