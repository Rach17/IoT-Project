#import "../template.typ": *

#pagebreak()
#heading(numbering: none)[Appendix A · Full results]

Means over three repetitions, read from `results/summary.md` when this report is compiled. CPU in
percent of one core, RAM in MiB; latencies in milliseconds.

#let rows = (
  read("/results/summary.md")
    .split("\n")
    .filter(l => l.starts-with("| ") and not l.starts-with("| Backend") and not l.starts-with("|--"))
    .map(l => l.trim("|").split("|").map(c => c.trim()))
)

#let names = (custom: "Custom", thingsboard: "ThingsBoard", tig: "TIG")
#let variants = (qos0: "QoS 0", qos1: "QoS 1", keepalive: "keep-alive", new_connection: "new conn.")

#figure(
  {
    set text(size: 7.8pt)
    table(
      columns: 12,
      align: (left, left, left) + (right,) * 9,
      inset: (x: 4pt, y: 2.6pt),
      table.header[Backend][Variant][Profile][St.][p50][p95][p99][max][loss %][B/msg][CPU %][RAM],
      ..rows
        .map(r => (
          names.at(r.at(0), default: r.at(0)),
          variants.at(r.at(1), default: r.at(1)),
          r.at(2),
          ..r.slice(3),
        ))
        .flatten(),
    )
  },
  caption: [Every condition of the campaign and of the load test.],
) <tab-all>

#heading(numbering: none)[Appendix B · Reproducing the results]

Everything needed is in the repository; Docker and uv are the only prerequisites.

```bash
uv sync                                     # Python 3.12, every package
uv run pytest                               # unit tests
uv run --env-file .env bench matrix         # 108 runs, about 2 h
uv run --env-file .env bench matrix --load  # the load test
uv run bench charts                         # charts from runs/
uv run python docs/figures/render.py        # report and talk figures
typst compile --root . --font-path report/fonts report/main.typ
```

A demonstration of the Alarms plays the three Scenarios side by side at ×60:

```bash
ACCELERATION_FACTOR=60 docker compose up -d --wait
ACCELERATION_FACTOR=60 uv run --env-file .env simulator --backend custom \
  --protocol mqtt --scenario turbidity-spike --first-station 2 --count 600
```

#heading(numbering: none)[Appendix C · Architecture decisions]

#table(
  columns: (auto, 1fr),
  table.header[ADR][Decision],
  [0001], [Compare 2 protocols × 3 Backends, all local, over an emulated network],
  [0002], [Measure End-to-end Latency by a loopback subscription on the simulator's machine],
  [0003], [One set of rules for messages, Severity and Trend Alarms in every Backend],
  [0004], [Emulate the network with `tc netem` in the simulator's container, uplink only],
  [0005], [A Station keeps one connection; if it falls behind, it sends late rather than hide a queue],
  [0006], [The Trend slope is a least-squares fit over the raw Readings of a well-filled window],
  [0007], [ThingsBoard keeps the thresholds as attributes of the customer that holds the Stations],
  [0008], [ThingsBoard keeps Threshold Alarms in a rule chain and Trend Alarms in calculated fields],
  [0009], [Grafana's Alarm rules and dashboard are generated from the starting thresholds],
)
