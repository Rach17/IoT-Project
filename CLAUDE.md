# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

University IoT module project (5 people): simulated water-quality sensors → cloud backends → dashboards and alarms, built several ways and compared. Graded deliverables are a report (Typst, English, ~20 pages) and a talk (reveal.js, English, 10 min, 2 min per speaker). A live demo is optional.

- Vocabulary: `GLOSSARY.md`. Use its terms in code, docs, report and slides (Reading, not "measurement"; Alarm, not "alert"; Telemetry Message, not "frame").
- Decisions: `docs/adr/`. 0001 covers the comparison matrix and the all-local emulated network; 0002 covers how latency is measured; 0003 covers the shared contract rules; 0004 covers how the network is emulated; 0005 covers how a Station paces its sends; 0006 covers how the Trend Alarm slope is computed; 0007 covers where ThingsBoard keeps the thresholds; 0008 covers how ThingsBoard raises Alarms; 0009 covers how Grafana's Alarm rules are generated.
- Everything is in English, including identifiers, docs, report and slides.

## Current state

Design is settled. The uv workspace, the `contracts` package and the Compose stack exist. The simulator has its Sensors (`sensors.py`), Scenario engine (`scenario.py`, files in `scenarios/`), `Station` (`station.py`), encoders, transports, run loop, `simulator` CLI, and a container (`simulator/Dockerfile`, Compose service `simulator`) whose entrypoint (`simulator.netem`) applies `NETWORK_PROFILE` with netem (4g adds `rate 1gbit` so the jitter keeps packet order), then hands over to the owner of `./runs`. The CLI accepts a non-ideal profile only if that entrypoint applied it (`NETWORK_PROFILE_APPLIED`), and in the container `--host` must name the Backend's service. ThingsBoard has provisioning (`thingsboard_backend.provision`, CLI `thingsboard-provision`): devices `st-01`…`st-50`, each with its `station_id` as access token, the `Station` device profile and the `Water quality` Customer; the thresholds and `acceleration_factor` are that Customer's server attributes, one number each (`ph_warning_below`, `turbidity_trend_per_hour`, …), because a tenant administrator may not write the tenant's own attributes (HTTP 403 on 4.3.1.9). ThingsBoard's Alarms and dashboard are complete (ADR 0008), and provisioning installs them too. Threshold Alarms are in the `Station` rule chain (`backends/thingsboard/rule-chains/station.json`), the profile's default, because ThingsBoard's ALARM calculated fields never lower Severity. Trend Alarms are two calculated fields per Parameter (`thingsboard_backend.trend`): one stores the slope as `<parameter>_trend`, the other raises `<parameter> trend`. The `Water quality` dashboard (`backends/thingsboard/dashboards/water-quality.json`) has a form for editing the thresholds. To change the rule chain or the dashboard, edit it in the UI, export it over the JSON file, and strip the ids. The TIG pipeline exists (`backends/tig/telegraf.conf`): Telegraf reads MQTT `stations/+/telemetry` and HTTP POST `:8080/telemetry` (published on 127.0.0.1:8080, so never at once with ThingsBoard), and writes measurement `reading`, tag `station_id`, fields `seq`, `temperature`, `ph`, `turbidity`, timestamped by `ts`, into InfluxDB; Grafana is provisioned from `backends/tig/grafana/provisioning/` (datasource, `Water quality` dashboard, six alert rules: Threshold and Trend Alarms, ADR 0009); `backends/tig/` is the member `tig_backend`, whose generator writes the rules and dashboard from `config/thresholds.yaml`, and a test fails when they are stale. After editing `telegraf.conf`, run `docker compose --profile tig restart telegraf` (`up` does not reload it). The Custom Backend's service exists (`custom_backend`, Compose service `custom`, built from `backends/custom/Dockerfile`, published on 127.0.0.1:8000, one uvicorn process because the broadcast is in-process): it takes `POST /api/telemetry` (204, or 422 for an invalid Telemetry Message) and MQTT `stations/+/telemetry` (QoS 1, persistent session `custom-backend`, a publish on another Station's topic is dropped), stores each Telemetry Message once as a row of `telemetry_message` (key `station_id, ts, seq`, so a resent QoS 1 publish is not stored twice but another run's same `seq` is; schema in `schema.sql`, applied at start-up), broadcasts it the first time on WebSocket `/ws/telemetry` as the canonical JSON (a subscriber 10 000 messages behind is closed with code 1013), and serves `GET /api/stations` (latest message per Station) and `GET /api/stations/{station_id}/telemetry?since=<ms>&limit=` (most recent first cut, time order). The app takes a `Store` (`PostgresStore`, or `MemoryStore` in tests) and an MQTT source, so its tests need neither database nor broker. Every run's rows are kept, so loss for a run (ADR 0005) counts the distinct `seq` of rows with `ts` from the run's start (`since`). Because the MQTT session is persistent, publishes made while the service was down arrive when it is back, late but with their own `ts`; run only one instance at a time, as a second one with the same client id would take the session over. It raises Threshold and Trend Alarms on each new Telemetry Message, after broadcasting it (`custom_backend.alarms.AlarmEngine`, in memory; the Trend slope is kept as running least-squares sums and checked against `contracts.trend_rate_per_hour`, the Python reference of ADR 0006), keeps them in table `alarm` (one row per Alarm, updated in place; times are Reading `ts`), and serves `GET /api/alarms?active=&station_id=&limit=` (most recently opened first), `GET /api/thresholds` and `PUT /api/thresholds` (the whole `contracts.Thresholds` document, 422 if impossible, applied from the next Reading). The current thresholds live in table `thresholds`: `config/thresholds.yaml` (`--thresholds`, copied into the image) is read only when that table is empty, so after a change edit them through the API, or `docker compose --profile custom down -v` to start again from the file. Active Alarms are taken up again at start, but the Trend window starts empty. Its static web dashboard (`custom_backend/dashboard/`: HTML, CSS and plain JS, no build step and no CDN, packaged in the wheel) is served at `/` (http://127.0.0.1:8000/), mounted after every route: per Station it shows the latest Reading and a chart per Parameter, history from the read API then live from `/ws/telemetry`, with threshold bands from `/api/thresholds`; it polls `/api/alarms` every second for the active and recently cleared Alarms, and takes every Severity from them, never computing one itself. Alarms are not on the WebSocket, which carries only Telemetry Messages for latency. Close it during measurement runs, as its polling costs Backend CPU. A Station's Readings repeat exactly only if `elapsed_s` is the scheduled send time (`seq / rate`), not a clock reading. The bench's latency and loss exist (`bench` CLI, ADRs 0002 and 0005): `bench measure` subscribes to the Backend (WebSocket for Custom and ThingsBoard, InfluxDB polling every 100 ms for TIG, so TIG's latency includes Telegraf's flush and the poll), runs the simulator command after `--`, reads back what the Backend holds, and writes `received.jsonl`, `held.jsonl` and `latency.json` next to `sent.jsonl`; loss is sent minus held, never from `ok`. The ThingsBoard source subscribes with 4.x's typed `cmds` list (the older `entityDataCmds` closes the socket); its latest-value subscription does not push a resent message older than the latest one, so a few MQTT messages under loss are held but `unseen`, which leaves loss right but gives them no latency. At the integration freeze (issue #18) `bench run` gave results for every Pipeline (MQTT QoS 1 under 4g and HTTP keep-alive under degraded, into each Backend); QoS 0 and new connection per request first run in the campaign. `bench run` runs one condition end to end (ADR 0002, 0005): it runs the containerised simulator (`docker compose run`) under the Network Profile, a tcpdump sidecar (`nicolaka/netshoot`, started inside the simulator container's network namespace as soon as it exists, so it sees every packet the Station sends, resends included, and each reply; bytes are Ethernet frame lengths, TCP to or from the Backend's port, parsed by `bench.pcap`), `docker stats` on the Backend's containers (summed per run window, `bench.resources`) and `bench measure`, and writes `result.json` next to the other run files; `bench matrix` runs the whole matrix (Backends in turn, each brought up and, for ThingsBoard, provisioned; runs already done are skipped, so repeat the command after a failure; an unfinished run's directory is renamed `<id>.incomplete-N`); `bench charts` writes SVG charts (one per metric and profile, and the load test's lines) from every `runs/*/result.json`. The other components are still stubs. Record every new command below with its exact form.

## Commands

- `uv run --env-file .env simulator --backend custom --protocol mqtt`: send a run from the host (`--help` lists the rest); writes `runs/<id>/sent.jsonl`.
- `NETWORK_PROFILE=4g docker compose run --rm --build simulator --backend custom --protocol mqtt --host mosquitto`: send a run under a Network Profile from the container (the Backend must be up).
- `NETWORK_PROFILE=degraded docker compose run --rm simulator ping -c 10 mosquitto`: any command other than options runs as given, after the profile is applied.
- `uv run --env-file .env bench measure --backend custom --run-id R -- uv run --env-file .env simulator --backend custom --protocol mqtt --run-id R`: run the simulator and print p50/p95/p99/max latency and loss (`--stations N` for a multi-Station run; the Backend must be up and `R` the same in both); `uv run bench report R` prints them again from the saved files.
- `uv run --env-file .env bench run --backend custom --variant qos1 --profile 4g [--stations N --rep K --keep-backend --runs-dir runs/X]`: one condition end to end (about 75 s; run id `<backend>-<variant>-<profile>-s<N>-r<K>`; `--keep-backend` uses the Backend that is up and stops nothing; without it every other profile is stopped first; `--runs-dir` must be under `./runs`, the only folder the simulator's container can write to, and keeps trial runs apart from the campaign's, which `bench matrix` would otherwise skip as done).
- `uv run --env-file .env bench matrix [--backend B --profile P --reps 3 --load --keep-backend --runs-dir runs/X]`: the experiment matrix, 108 runs by default, or with `--load` the load test (1, 10, 50 Stations, ideal, QoS 1 and keep-alive); about 2 h for the whole matrix.
- `uv run bench charts [--runs-dir runs --out results/charts]`: SVG charts from the finished runs.
- `uv run python docs/figures/render.py`: redraw the report's and the talk's figures (diagrams, and charts from `results/summary.md`) into `report/figures/` and `slides/assets/figures.js`; stdlib only.
- `typst compile --root . --font-path report/fonts report/main.typ`: build the report PDF (fonts are vendored in `report/fonts/`; the appendix table is read from `results/summary.md`).
- `python3 -m http.server 8765` then http://localhost:8765/slides/: the talk (reveal.js 6, vendored in `slides/vendor/`, no network needed; `S` opens the speaker notes).
- `uv sync`: install every workspace member and the dev tools into `.venv` (Python 3.12, fetched by uv).
- `uv run ruff check` and `uv run ruff format --check`: lint and format check (`uv run ruff format` to fix).
- `uv run pytest`: unit tests (integration tests are skipped by default).
- `uv run pytest tests/simulator/test_smoke.py::test_package_imports`: a single test.
- `uv run --env-file .env thingsboard-provision`: provision ThingsBoard once it is up (`--stations`, `--url`, `--thresholds`), Alarms and dashboard included; safe to repeat, but it writes the starting thresholds, the rule chain and the dashboard again.
- `ACCELERATION_FACTOR=60 uv run --env-file .env thingsboard-provision`: the same, for a demo with Trend Alarms (a variable set in the shell wins over `.env`).
- `uv run --env-file .env pytest -m integration tests/thingsboard_backend`: provisions ThingsBoard (st-01 to st-03) and checks that a run over each protocol variant is stored, the Severity cases, a runtime threshold change and a Trend Alarm; needs ThingsBoard up, about 90 s.
- `uv run --env-file .env custom-backend`: run the Custom Backend on the host (127.0.0.1:8000; needs `custom-db` and `mosquitto` up, e.g. `docker compose up -d --wait custom-db mosquitto`, and the `custom` service stopped; `--thresholds <file>` names other starting thresholds, read only on an empty database).
- `docker compose --profile custom down -v`: delete the Custom Backend's data, so its next start takes the thresholds from `config/thresholds.yaml` again.
- `uv run --env-file .env pytest -m integration tests/compose/test_custom_pipeline.py`: builds and brings the Custom Backend up and checks that a run over each protocol variant is stored and broadcast over WebSocket (about 70 s; stop another Backend first).
- `uv run --env-file .env pytest -m integration tests/custom_backend/test_postgres_store.py`: checks the PostgreSQL Store in a database `<CUSTOM_DB_NAME>_test` of its own (starts `custom-db`, a few seconds).
- `uv run --env-file .env pytest -m integration tests/compose/test_tig_pipeline.py`: brings TIG up and checks that a run over each protocol variant is stored in InfluxDB (about 40 s; stop another Backend first).
- `ACCELERATION_FACTOR=60 uv run --env-file .env simulator --backend custom --protocol mqtt --scenario turbidity-spike --first-station 2 --count 600`: one Scenario on its own Station (`st-02`), so several Scenarios can play side by side, e.g. for a demo (the Backend must run with the same factor).
- `uv run --env-file .env pytest -m integration tests/compose/test_scenario_alarms.py`: for each Backend in turn, brings it up with ACCELERATION_FACTOR=60, plays the three Scenarios side by side over MQTT (st-41 to st-43) clears their Alarms with a short nominal run before and after, and checks the Alarms each Scenario raises, then brings it up again with the factor from `.env` (about 18 min; `-k custom`, `-k tig` or `-k thingsboard` for one Backend; stops every Backend).
- `uv run pytest -m integration`: integration tests, which need the Docker daemon (`tests/compose/test_network_emulation.py` builds the simulator and checks each profile's delay and loss by ping, in about 90 s; no Backend needed).
- CI (`.github/workflows/ci.yml`) runs `uv sync --locked`, both ruff checks and `uv run pytest` on every pull request; integration tests are not run there.
- `uv run python -m tig_backend.grafana`: regenerate Grafana's Alarm rules and dashboard after changing `config/thresholds.yaml` or the generator; then `docker compose --profile tig up -d` (restart Grafana to reload).
- `uv run --env-file .env pytest -m integration tests/compose/test_tig_alarms.py`: brings TIG up and checks the Severity cases and Trend slopes with the provisioned rules' queries, and a live Threshold Alarm in Grafana (about 30 s; stop another Backend first).
- `uv run python -m contracts.schema > contracts/telemetry-message.schema.json`: regenerate the JSON Schema after changing the Telemetry Message (a test fails if it is stale).
- `docker compose up -d --wait --build`: start the default Backend (`custom`, set in `.env`), rebuilding its service's image, and wait until healthy.
- `docker compose --profile thingsboard up -d --wait` (or `--profile tig`): start another Backend. Stop the running one first.
- `docker compose --profile '*' down`: stop everything. A plain `down` leaves the non-default profiles running.
- `docker compose --profile tig down -v`: also delete that Backend's data.
- `docker compose --profile '*' ps`: status. `docker compose --profile tig logs -f telegraf`: follow one service's logs.

## Workspace

uv workspace: members `contracts/` (shared contract, depended on by all others), `simulator/`, `backends/custom/` (package `custom_backend`), `backends/thingsboard/` (package `thingsboard_backend`), `backends/tig/` (package `tig_backend`) and `bench/`, each with code in `src/<module>/`. All tests live in the root `tests/<module>/` (and `tests/compose/`, which checks `docker-compose.yml` and needs the Docker CLI; its integration test needs the daemon), never inside a member: pytest runs in importlib mode, and a test path starting with a member's directory name (e.g. `contracts/tests/...`) shadows the installed package of the same name.

## Agreed stack (so far the Compose services, the simulator with its container and netem, the ThingsBoard and TIG Backends, and the Custom Backend's ingestion, storage and broadcast exist)

- Python 3.12 managed by **uv**, with **ruff** for linting and **pytest** for tests.
- One `docker-compose.yml` at the root, with Compose **profiles** so only one backend runs at a time. ThingsBoard needs ~2–3 GB and the dev machine has 15 GB.
- Backends: **ThingsBoard CE** 4.x; **Custom**: FastAPI + PostgreSQL 17 + a static web dashboard over WebSocket; **TIG**: Mosquitto 2 → Telegraf → InfluxDB 2.7 → Grafana OSS. Pin every image version.
- Protocols: MQTT (QoS 0 and 1) and HTTP (keep-alive and new connection per request). No TLS.
- Network emulation (`tc netem` in the simulator's container, uplink only, chosen by `NETWORK_PROFILE`; ADR 0004) applies the Network Profiles: ideal, 4G (~50 ms ±10, 0.5 % loss) and degraded (~200 ms, 5 % loss).
- Bandwidth comes from a tcpdump sidecar (`nicolaka/netshoot`) producing a pcap; resource use comes from `docker stats` sampling.

## Planned layout

```
docker-compose.yml    one profile per Backend; .env holds the default profile, ACCELERATION_FACTOR and local credentials
contracts/            Telemetry Message model and JSON Schema, thresholds rules, topics and paths, sent-log record
config/               thresholds.yaml (starting thresholds, read by every backend's provisioning), severity-cases.yaml, mosquitto.conf
tests/                one folder per workspace member, plus compose/
simulator/            sensor profiles, scenario engine, CLI, per-backend adapters
scenarios/            YAML scenarios (nominal, turbidity spike, thermal drift + acidification)
backends/custom/      FastAPI app, DB schema, web dashboard
backends/thingsboard/ exported rule chains and dashboards, provisioning script
backends/tig/         Telegraf, InfluxDB and Grafana provisioning config
bench/                latency client, pcap analysis, docker-stats sampler, SVG charts
docs/adr/  docs/diagrams/ (D2 sources rendered to SVG)
report/               Typst: main.typ + one file per chapter
slides/               reveal.js deck, reusing SVGs from bench/ and docs/diagrams/
```

## Contracts every component must respect

- Canonical Telemetry Message (adapters convert it per backend, e.g. ThingsBoard's `{"ts", "values"}`):
  `{"station_id": "st-01", "seq": 1234, "ts": <epoch ms UTC, real time>, "temperature": °C, "ph": pH, "turbidity": NTU}`
- `ts` is always wall-clock time, even when a scenario is accelerated. For Trend Alarms the slope measured on real `ts` is divided by the acceleration factor before it is compared with the physical rate, and the window covers 15 min ÷ factor of real time; only physical values are shown. The simulator and every Backend take the factor from `ACCELERATION_FACTOR` (default 1 in `.env`): list it on their Compose services, and run host processes with `uv run --env-file .env` (ADR 0003). Measurement runs use no acceleration.
- Severity thresholds (identical in every backend; `config/thresholds.yaml` holds the starting values, and each backend offers runtime changes in its own tool). A value exactly on a threshold gets the milder Severity (compare with `>` and `<`); check rules against `config/severity-cases.yaml`:

  | Parameter | Compliant | Warning | Critical |
  |---|---|---|---|
  | Temperature (°C) | 15–25 | 10–15 or 25–30 | <10 or >30 |
  | pH | 6.5–8.5 | 6.0–6.5 or 8.5–9.0 | <6.0 or >9.0 |
  | Turbidity (NTU) | ≤5 | 5–50 | >50 |

- Trend Alarms (physical rates over a 15 min sliding window): temperature >2 °C/h, pH >0.5/h, turbidity >20 NTU/h, rising or falling. Severity is always Warning. The slope is the least-squares fit of the raw Readings against `ts`, and counts only when the Readings span at least 80 % of the window (ADR 0006).
- Alarm lifecycle: at most one active Threshold Alarm and one active Trend Alarm per (Station, Parameter). A Threshold Alarm's severity moves up and down within the same alarm, and it clears automatically when the parameter returns to Compliant.
- The Custom backend must broadcast stored readings over WebSocket, because latency is measured through that broadcast (ADR 0002).

## Experiment protocol

Each run sends 300 messages at 5 msg/s from 1 station with the nominal scenario, repeated 3 times, across 3 backends × protocol variants × 3 Network Profiles. Report latency (p50/p95/p99/max), loss (sent count minus what the Backend holds, ADR 0005), bytes per message and backend CPU/RAM. The load test (1, 10, 50 stations) runs on the ideal profile with MQTT QoS 1 and HTTP keep-alive only.

## Team split

P1 simulator and network emulation · P2 ThingsBoard · P3 Custom backend · P4 Custom dashboard and TIG · P5 bench, report and slides integration. Work goes on feature branches with PRs reviewed by one other person; `main` must always come up with `docker compose up`.
