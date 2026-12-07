# Water-Quality Monitoring: one IoT chain, built several ways

Simulated water-quality **Stations** send **Telemetry Messages** (temperature, pH, turbidity) to three **Backends**:

- **ThingsBoard**, a ready-made IoT platform
- **Custom**, our own FastAPI + PostgreSQL backend with a web dashboard
- **TIG**: Telegraf, InfluxDB and Grafana

Each Backend stores the Readings, displays them and raises **Alarms**. We send over MQTT and HTTP, under emulated network conditions, and compare the pipelines on latency, loss, bandwidth and resource use.

This is a university IoT module project: 5 people, 5 days. The graded deliverables are a report (Typst, about 20 pages) and a talk (reveal.js, about 15 minutes).

> **Status:** the design is settled and all three Backends work. The simulator sends Telemetry Messages over MQTT and HTTP, from the host or from its container under an emulated Network Profile. ThingsBoard (once provisioned), TIG and the Custom Backend each store them, raise Threshold and Trend Alarms, and show a dashboard. The Custom Backend also broadcasts what it stores over WebSocket. The bench measures latency, loss, bytes per message and Backend CPU and RAM, runs the whole experiment matrix and draws the charts. The architecture diagrams are rendered. The report and the slides are still to do. Each step has a GitHub issue.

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

## Diagrams

The sources are D2 files in [`docs/diagrams/`](docs/diagrams/). Run `docs/diagrams/render.sh` after you edit one (it needs [`d2`](https://d2lang.com)).

### The whole chain

Stations send Telemetry Messages through the emulated network to one Backend. The bench measures the run from outside.

![Overall chain](docs/diagrams/overview.svg)

### The three Backends

| Custom | ThingsBoard | TIG |
|---|---|---|
| ![Custom Backend](docs/diagrams/custom.svg) | ![ThingsBoard](docs/diagrams/thingsboard.svg) | ![TIG](docs/diagrams/tig.svg) |

### How the Python packages depend on each other

Each package imports `contracts`. No package imports another one. The `bench` tool runs the simulator as a command and talks to a Backend over the network.

![Package dependencies](docs/diagrams/dependencies.svg)

### How the latency of a message is measured

`tc netem` delays the uplink. The latency is the arrival time at the subscriber minus `ts`. The report gives p50, p95, p99 and max of 300 latencies.

![Latency measurement](docs/diagrams/latency.svg)

### What one `bench run` does

![One bench run](docs/diagrams/bench-run.svg)

### The Alarm rules

All three Backends implement the same rules.

![Alarm rules](docs/diagrams/alarms.svg)

## Prerequisites

- **Docker** Engine 25 or later with a current Compose plugin (tested with Engine 29 and Compose 5.7). ThingsBoard alone needs about 2–3 GB of RAM, so only one Backend runs at a time.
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
| Send a simulator run (`--help` lists the options) | `uv run --env-file .env simulator --backend custom --protocol mqtt` |
| Lint | `uv run ruff check` |
| Check formatting / fix it | `uv run ruff format --check` / `uv run ruff format` |
| Unit tests | `uv run pytest` |
| One test | `uv run pytest tests/simulator/test_smoke.py::test_package_imports` |
| Integration tests (need the Docker daemon; some need services up) | `uv run pytest -m integration` |
| ThingsBoard ingestion and Alarm tests (ThingsBoard up) | `uv run --env-file .env pytest -m integration tests/thingsboard_backend` |
| Custom Backend pipeline test (builds and starts it) | `uv run --env-file .env pytest -m integration tests/compose/test_custom_pipeline.py` |
| TIG pipeline test (starts TIG) | `uv run --env-file .env pytest -m integration tests/compose/test_tig_pipeline.py` |
| Regenerate Grafana's Alarm rules and dashboard | `uv run python -m tig_backend.grafana` |
| Measure latency and loss of one run (Backend up) | `uv run --env-file .env bench measure --backend custom --run-id R -- uv run --env-file .env simulator --backend custom --protocol mqtt --run-id R` |
| One experiment condition end to end | `uv run --env-file .env bench run --backend custom --variant qos1 --profile 4g` |
| The whole experiment matrix (about 2 h), or the load test | `uv run --env-file .env bench matrix` / `uv run --env-file .env bench matrix --load` |
| SVG charts from the finished runs | `uv run bench charts` |
| Add a dependency to one package | `uv add --package simulator aiomqtt` |
| Add a dev tool | `uv add --dev <tool>` |
| Regenerate the Telemetry Message JSON Schema | `uv run python -m contracts.schema > contracts/telemetry-message.schema.json` |

The tests in `tests/compose/` need the Docker CLI, but no running services, except the integration test there, which builds the simulator's image.

## Running a Backend

There is one `docker-compose.yml`, with one profile per Backend. `.env` sets the default profile (`custom`) and the local development credentials.

| Task | Command |
|---|---|
| Start the Custom Backend | `docker compose up -d --wait` |
| Start ThingsBoard | `docker compose --profile thingsboard up -d --wait` |
| Provision ThingsBoard (after each start with a new database or a new `ACCELERATION_FACTOR`) | `uv run --env-file .env thingsboard-provision` |
| Start TIG | `docker compose --profile tig up -d --wait` |
| Stop, keeping the data | `docker compose --profile '*' down` |
| Delete one Backend's data | `docker compose --profile tig down -v` |
| Status | `docker compose --profile '*' ps` |
| Logs | `docker compose --profile tig logs -f telegraf` |

**Run one Backend at a time, and stop it before starting another.** Stop with `--profile '*'`: a plain `docker compose down` only stops the default profile, and leaves TIG or ThingsBoard running.

`--wait` returns once every service is healthy. ThingsBoard creates its database on the first start, which takes about 3 minutes (about 1 minute afterwards). If that first start is interrupted or fails, delete its data and start again.

**ThingsBoard needs provisioning** before a run: `thingsboard-provision` logs in as the tenant administrator and creates the devices `st-01` to `st-50` (the access token of each is its station id), with the `Station` device profile, in the `Water quality` Customer. It writes the starting thresholds from `config/thresholds.yaml`, and `ACCELERATION_FACTOR`, as server attributes of that Customer, and installs the Alarm rule chain, the Trend Alarm calculated fields and the `Water quality` dashboard. Change a threshold at runtime in that dashboard's form. Running the command again is safe, but it writes the starting thresholds, the rule chain and the dashboard again over any runtime change.

**The Custom Backend** starts its own PostgreSQL and takes the starting thresholds from `config/thresholds.yaml` only when its `thresholds` table is empty. After that, change them with `PUT /api/thresholds`. `docker compose --profile custom down -v` starts again from the file. Close its dashboard during measurement runs, because it polls the Backend every second.

**TIG**: after you edit `backends/tig/telegraf.conf`, run `docker compose --profile tig restart telegraf`. `up` does not reload it.

Everything listens on this machine only:

| What | Address | Login |
|---|---|---|
| ThingsBoard web UI, REST and HTTP transport | http://localhost:8080 | `tenant@thingsboard.org` / `tenant`, or `sysadmin@thingsboard.org` / `sysadmin` |
| Telegraf HTTP input (TIG) | http://localhost:8080/telemetry | none (shares the port, so never runs with ThingsBoard) |
| Custom Backend: dashboard, REST API and WebSocket | http://localhost:8000 | none |
| MQTT: Mosquitto (Custom, TIG) or ThingsBoard | `localhost:1883` | none for Mosquitto |
| Custom Backend PostgreSQL | `localhost:5432` | see `.env` |
| Grafana | http://localhost:3000 | see `.env` |
| InfluxDB | http://localhost:8086 | see `.env` |

### Runs under a Network Profile

The Network Profiles (ideal; 4g: 50 ms ±10, 0.5 % loss; degraded: 200 ms, 5 % loss) are emulated by `tc netem` inside the simulator's container, on what leaves it only (ADR 0004). A simulator started on your machine sees no emulation and refuses any profile but `ideal`. Start the Backend first; the container reaches it by its service name:

| Task | Command |
|---|---|
| Send a run under a profile | `NETWORK_PROFILE=4g docker compose run --rm --build simulator --backend custom --protocol mqtt --host mosquitto` |
| Check a profile's delay | `NETWORK_PROFILE=degraded docker compose run --rm simulator ping -c 10 mosquitto` |

The sent-log lands in `./runs/<id>/`, owned by whoever owns `./runs` (create it first, or it belongs to root). The round trip of a ping is the profile's one-way delay, as replies are not delayed.

To play a Scenario faster than real life, set `ACCELERATION_FACTOR` (in `.env` or in your shell) and start the Backend again; ThingsBoard also needs `thingsboard-provision` again. Programs you run on your machine don't read `.env` by themselves: use `uv run --env-file .env`. Keep the factor at 1 for measurement runs.

## Repository layout

The Python code is a **uv workspace**. Each component is its own package, and they all share one lockfile (`uv.lock`).

```
docker-compose.yml    every Backend's services, one profile per Backend (.env: default profile, local credentials)
contracts/            shared contract: Telemetry Message model and JSON Schema, thresholds rules, topics/paths, sent-log record
simulator/            Stations: Sensors, scenario engine, encoders, MQTT/HTTP transports, CLI, container with netem
backends/custom/      Custom Backend (Python package `custom_backend`): FastAPI, PostgreSQL, WebSocket, Alarm engine, static web dashboard
backends/thingsboard/ ThingsBoard Backend (Python package `thingsboard_backend`): provisioning script, `Station` rule chain, dashboard
backends/tig/         Telegraf config, Grafana provisioning (dashboard, Alarm rules) and `tig_backend`, which generates it from config/thresholds.yaml
bench/                latency client, pcap analysis, docker-stats sampler, experiment matrix, charts
tests/                all tests, one folder per package (tests/contracts/, ...) and tests/compose/
config/               thresholds.yaml (starting thresholds), severity-cases.yaml (expected results), mosquitto.conf
scenarios/            YAML Scenarios: nominal, turbidity spike, thermal drift + acidification
docs/adr/             Architecture Decision Records
docs/diagrams/        D2 sources rendered to SVG (`render.sh`)
docs/screenshots/     dashboard screenshots of each Backend
results/              summary of the measurement results
runs/                 output of the runs (not in git)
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
5. **`main` must always work.** After your merge, `uv sync && uv run pytest` must pass, and so must `docker compose up`. If you break `main`, fixing it comes before anything else.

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
