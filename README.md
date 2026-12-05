# Water-Quality Monitoring: one IoT chain, built several ways

Simulated water-quality **Stations** send **Telemetry Messages** (temperature, pH, turbidity) to three **Backends**:

- **ThingsBoard**, a ready-made IoT platform
- **Custom**, our own FastAPI + PostgreSQL backend with a web dashboard
- **TIG**: Telegraf, InfluxDB and Grafana

Each Backend stores the Readings, displays them and raises **Alarms**. We send over MQTT and HTTP, under emulated network conditions, and compare the pipelines on latency, loss, bandwidth and resource use.

This is a university IoT module project: 5 people, 5 days. The graded deliverables are a report (Typst, about 20 pages) and a talk (reveal.js, about 15 minutes).

> **Status:** the design is settled, and the Python workspace and the shared `contracts` package are in place. The other components are still stubs. The Docker Compose stack and CI come next; each step has a GitHub issue.

## Read these first

| Document | Why |
|---|---|
| [`GLOSSARY.md`](GLOSSARY.md) | The project's vocabulary. Use its terms everywhere: in code, commits, the report and the slides. |
| [`docs/adr/`](docs/adr/) | Decisions already taken, and why. Don't reopen one without writing a new ADR. |
| [`CLAUDE.md`](CLAUDE.md) | The full technical contract: message format, thresholds, Alarm rules, experiment protocol. |

Words to get right from day one:

| Use | Not |
|---|---|
| Reading | measurement |
| Telemetry Message | frame |
| Alarm | alert |
| Station | device |
| Parameter | metric |

## Prerequisites

- **Docker** with the Compose plugin (v2+). ThingsBoard alone needs about 2–3 GB of RAM, so only one Backend runs at a time.
- **[uv](https://docs.astral.sh/uv/)**. It installs the right Python (3.12) by itself, so you don't need to install Python.
- Git, and a GitHub account with access to the repo.

## Getting started

```bash
git clone git@github.com:Rach17/IoT-Project.git
cd IoT-Project
uv sync                      # creates .venv with Python 3.12, all workspace packages and dev tools
uv run pytest                # should pass
uv run ruff check            # should print "All checks passed!"
```

There's no need to activate the virtualenv: `uv run <command>` always uses it.

## Everyday commands

| Task | Command |
|---|---|
| Install / update dependencies | `uv sync` |
| Lint | `uv run ruff check` |
| Check formatting / fix it | `uv run ruff format --check` / `uv run ruff format` |
| Unit tests | `uv run pytest` |
| One test | `uv run pytest tests/simulator/test_smoke.py::test_package_imports` |
| Integration tests (need Docker services up) | `uv run pytest -m integration` |
| Add a dependency to one package | `uv add --package simulator aiomqtt` |
| Add a dev tool | `uv add --dev <tool>` |
| Regenerate the Telemetry Message JSON Schema | `uv run python -m contracts.schema > contracts/telemetry-message.schema.json` |

Docker Compose commands will be added here once the stack exists. The plan is one `docker-compose.yml` with one profile per Backend (`thingsboard`, `custom`, `tig`).

## Repository layout

The Python code is a **uv workspace**. Each component is its own package, and they all share one lockfile (`uv.lock`).

```
contracts/            shared contract: Telemetry Message model and JSON Schema, thresholds rules, topics/paths, sent-log record
simulator/            Stations: Sensors, scenario engine, encoders, MQTT/HTTP transports, CLI
backends/custom/      Custom Backend (Python package `custom_backend`): FastAPI, PostgreSQL, WebSocket, dashboard
backends/thingsboard/ rule chains, dashboards, provisioning script (planned)
backends/tig/         Telegraf, InfluxDB and Grafana provisioning (planned)
bench/                latency client, pcap analysis, docker-stats sampler, charts
tests/                all tests, one folder per package: tests/contracts/, tests/simulator/, ...
config/               thresholds.yaml (starting thresholds) and severity-cases.yaml (expected results)
scenarios/            YAML Scenarios: nominal, turbidity spike, thermal drift + acidification (planned)
docs/adr/             Architecture Decision Records
docs/diagrams/        D2 sources rendered to SVG (planned)
report/               Typst report (planned)
slides/               reveal.js talk (planned)
```

Each package keeps its code in `<package>/src/<module>/`. A package that needs the shared contract depends on `contracts`. Don't copy its types or values into your own code.

## Who owns what

| Role | Area | Main folders |
|---|---|---|
| P1 | Simulator and network emulation | `simulator/`, `scenarios/` |
| P2 | ThingsBoard | `backends/thingsboard/` |
| P3 | Custom Backend | `backends/custom/` (API, database) |
| P4 | Custom dashboard and TIG | `backends/custom/` (dashboard), `backends/tig/` |
| P5 | Bench, report, slides | `bench/`, `report/`, `slides/` |

`contracts/` belongs to everyone. A change there affects every component, so tag every owner it touches on the PR.

**Schedule:**

| Day | Work |
|---|---|
| D1 | Contracts and Compose skeleton |
| D2–D3 | Build. The integration freeze is at the end of D3. |
| D4 | Measurement campaign and screenshots |
| D5 | Report, slides and rehearsal |

## How to contribute

1. **Branch from an up-to-date `main`.** Name the branch after the kind of change: `feat/simulator-mqtt`, `fix/alarm-clearing`, `docs/adr-0003`, `chore/ci`.
2. **Keep PRs small.** One topic per PR, mergeable within the day. A PR that is half-done but working beats a perfect one on D3.
3. **Before pushing,** run `uv run ruff format`, then `uv run ruff check` and `uv run pytest`. CI runs the same checks.
4. **Open a PR, and get one review from another person.** Say what changed, why, and how you tested it.
5. **`main` must always work.** After your merge, `uv sync && uv run pytest` must pass, and so must `docker compose up` once the stack exists. If you break `main`, fixing it comes before anything else.

**Commit messages:** a short imperative subject line, like `Add MQTT transport with QoS 0/1`. Add a body when the *why* isn't obvious.

## Rules every component must follow

The full details are in [`CLAUDE.md`](CLAUDE.md). These are the rules that are easiest to break:

- **Everything is in English:** identifiers, comments, docs, report and slides.
- **The canonical Telemetry Message** is `{"station_id", "seq", "ts", "temperature", "ph", "turbidity"}`. `ts` is wall-clock epoch milliseconds (UTC), even when a Scenario is accelerated. Backend-specific formats, such as ThingsBoard's `{"ts", "values"}`, are produced by encoders in the simulator, never by changing the contract.
- **Thresholds come from `config/thresholds.yaml`.** Never hard-code a threshold in a Backend. All three Backends must alarm on exactly the same values: a value exactly on a threshold gets the milder Severity, and `config/severity-cases.yaml` lists the expected results ([ADR 0003](docs/adr/0003-contract-rules.md)).
- **Alarm rules:** at most one active Threshold Alarm and one active Trend Alarm per (Station, Parameter). A Threshold Alarm changes severity in place, and clears when the Parameter is Compliant again.
- **Tests go in `tests/<package>/`, never inside a package folder.** Pytest runs in importlib mode, and a test under, for example, `contracts/tests/` would hide the real `contracts` package.
- **Pin every Docker image to an exact version** (`postgres:17.x`, never `postgres:latest`), so that measurements can be reproduced.
- **Record new decisions as an ADR** in `docs/adr/`, numbered in sequence, with a short context, the decision and the options considered.
