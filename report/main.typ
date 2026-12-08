// Build from the repository root:
//   typst compile --root . --font-path report/fonts report/main.typ
#import "template.typ": *

#cover(
  title: "Water-quality monitoring",
  subtitle: "From simulated sensors to cloud dashboards: \nthree Backends compared",
  topic: "From IoT device simulation to cloud application",
  application: "Water-quality monitoring with simulated sensors and a cloud dashboard",
  team: (
    "Adel HADJ ARAB",
    "Abderrahmane RACHEDI",
    "Rayane BELHOUCINE",
    "Mohamed DERRAHI",
    "Nabil Houssam OUANDELOUS",
  ),
  supervisor: "Imane AMEUR",
  meta: (
    "University of Science and Technology Houari Boumediene (USTHB)",
    "Faculty of Computer Science",
    "Internet of Things · 5th year engineers",
    "Project report",
    "Academic year 2026/2027",
    "December 2026",
  ),
)

#show: report.with(short-title: "Water-quality monitoring · from sensor to cloud")

#counter(page).update(2)

#v(1.2cm)
#text(font: display, weight: 800, size: 22pt, fill: blue, "ABSTRACT")
#v(10pt)

We built one IoT chain three times and measured the difference. Simulated water-quality
Stations send temperature, pH and turbidity Readings over MQTT or HTTP, through an emulated
network, to one of three Backends: *ThingsBoard*, a ready-made IoT platform; *Custom*, our own
FastAPI service with PostgreSQL and a web dashboard; and *TIG*, an assembly of Telegraf, InfluxDB
and Grafana. All three store the Readings, show them on a dashboard and raise the same Threshold
and Trend Alarms, because they share one written contract.

A bench measured 144 runs: 3 Backends × 4 protocol variants × 3 Network Profiles × 3 repetitions,
plus a load test with 10 and 50 Stations. Under ideal conditions the Custom Backend delivers a
Reading in 8 ms (median), ThingsBoard in 63 ms and TIG in about 600 ms, the last bounded by
Telegraf's one-second flush. On a degraded link the network dominates every Backend. No Telemetry
Message was lost in any single-Station run, even with 5 % packet loss, because TCP resends what
the network drops; the only loss, 4 %, appeared when 50 Stations sent over MQTT to the Custom
Backend, whose message consumer could not keep up. MQTT costs 250–330 bytes per message against 700–1460 for HTTP. ThingsBoard needs
about 1.5 GiB of RAM where Custom needs 80 MiB.

The lesson is not that one stack wins: a ready-made platform buys features and scale for memory,
a custom service buys latency and control for development effort, and a time-series stack buys
dashboards for freshness.

#v(1fr)
#note[How to read this report][
  Words with a capital letter (Station, Reading, Telemetry Message, Alarm, Backend, Pipeline,
  Network Profile) are defined in the project glossary and keep one meaning throughout. Design
  decisions are recorded as Architecture Decision Records (ADRs) in `docs/adr/` and cited as
  "ADR 0004". Code, data and every figure are in the project repository.
]

#pagebreak()
#v(1.2cm)
#text(font: display, weight: 800, size: 22pt, fill: blue, "CONTENTS")
#v(12pt)
#{
  set text(size: 9.5pt)
  set par(leading: 0.5em)
  show outline.entry.where(level: 1): it => {
    v(4pt)
    strong(it)
  }
  outline(title: none, indent: 1.2em, depth: 2)
}

#include "chapters/01-introduction.typ"
#include "chapters/02-background.typ"
#include "chapters/03-design.typ"
#include "chapters/04-simulation.typ"
#include "chapters/05-backends.typ"
#include "chapters/06-method.typ"
#include "chapters/07-results.typ"
#include "chapters/08-conclusion.typ"
#include "chapters/09-references.typ"
#include "chapters/10-appendix.typ"
