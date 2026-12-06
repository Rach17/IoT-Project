# Grafana's Alarm rules and dashboard are generated from the starting thresholds

Grafana cannot read `config/thresholds.yaml`, and its alert rules hold literal numbers. `tig_backend.grafana` (`uv run python -m tig_backend.grafana`) renders `backends/tig/grafana/provisioning/alerting/alarms.yaml` and `dashboards/water-quality.json` from that file, and a test fails when the committed copies are stale. Grafana provisions them, with the datasource and the dashboard provider, on a fresh start.

- **One Threshold rule per Parameter.** Its Flux query turns each Station's newest Reading (last 5 min) into a level, 0 Compliant, 1 Warning, 2 Critical, using `<` and `>` only. The rule fires while the level is above 0. A Station is one alert instance whatever its Severity, so Severity moves up and down in the same Alarm (ADR 0003), and the `severity` annotation says which. The result is checked against `config/severity-cases.yaml`.
- **One Trend rule per Parameter.** Its Flux query is the least-squares slope of ADR 0006 (relative `x`, `reduce`, 80 % fill, divided by the Acceleration Factor), as a size in physical units per hour; the rule fires above `trend_per_hour`.
- **Silent Stations keep their Alarm** (`noDataState: KeepLast`).
- **Grafana expands no variable in Alarm rules or dashboards**, only in datasource files. The generated files hold `@ACCELERATION_FACTOR@` and `@INFLUXDB_BUCKET@`; the Grafana service's start-up command copies the provisioning and replaces them from the environment. Changing the factor in `.env` needs `docker compose --profile tig up -d`.
- **Runtime threshold changes** are made by editing the thresholds in `config/thresholds.yaml`, regenerating, and restarting Grafana: provisioned rules are read-only in its UI. This is slower than ThingsBoard's form (ADR 0007) and Custom's, and the report should say so.
- **Fresh start:** the Alarm state Grafana stores survives a restart. Delete the `grafana-data` volume to forget it.

## Considered Options

- **Thresholds stored in InfluxDB and read by Flux**: runtime changes without a restart, but one more writer and a convention nothing else uses.
- **Rules written by hand**: the numbers would drift from `thresholds.yaml`.
- **Two rules per Parameter (Warning, Critical)**: a Parameter going from Critical to Warning would have two Alarms, which the contract forbids.
