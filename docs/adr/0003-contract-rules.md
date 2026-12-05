# One set of rules for messages, Severity and Trend Alarms in every Backend

The three Backends are built by different people in different tools, and the comparison only holds if they accept the same Telemetry Messages and raise the same Alarms. The shared rules are:

- **A value exactly on a Threshold gets the milder Severity.** 25.0 °C is Compliant, 30.0 °C is Warning. Every rule is written with `>` and `<`. Turbidity is therefore Compliant up to and including 5 NTU. The same holds for Trend Alarms: a rate exactly equal to its threshold does not open one.
- **Only physically impossible Telemetry Messages are rejected**: unknown or missing fields, a `station_id` that is not `st-` followed by at least two digits, a negative `seq`, a `ts` that is not a 13-digit integer (epoch milliseconds, so seconds and microseconds are caught), a Reading that is not a finite number, pH outside 0–14, negative turbidity. Temperature has no bound. A rejected message counts as loss, so a valid Scenario must never be turned away.
- **Under an Acceleration Factor, the measured slope is converted, not the threshold.** A Backend divides the slope measured on real `ts` by the factor, compares it with the physical per-hour rate, and covers 15 / factor real minutes with its sliding window. Falling and rising slopes both count. Everything shown to a user stays in physical units.
- **`config/thresholds.yaml` holds starting values only.** Each Backend loads them when it is set up and offers runtime changes in its own tool.

Python code applies these rules through `contracts`. ThingsBoard and Grafana cannot, so their Severity rules are checked against `config/severity-cases.yaml`.

## Considered Options

- **A value on a Threshold gets the more severe Severity**: equally consistent, but it contradicts the "15–25 is Compliant" reading of the ranges.
- **Multiplying the thresholds by the factor**: the same Alarms, but users would see distorted numbers such as 120 °C/h.
- **A shared runtime configuration service for thresholds**: one place to change them, but it is another component, and ThingsBoard and Grafana would still need their own glue.

## Consequences

- How the slope is computed over the window is not decided here: ADR 0006 decides it.
- The rejection rules are enforced where `contracts` is used. ThingsBoard and Telegraf do not reproduce them: the simulator only sends valid messages, so it would not change any result, and it would add a processing step to what is measured. The report states this difference. Revisit it if a Scenario ever sends invalid messages.
- The JSON Schema is slightly looser than the model: it counts `1.0` as an integer. This is accepted, because a sender that builds its messages with the model never writes one.
- A quickly falling turbidity, as after a spike, also opens a Trend Alarm.
- The Acceleration Factor has one source for the simulator and every Backend: the variable `ACCELERATION_FACTOR`, default 1 in `.env`. Compose hands it to a container only if the service lists it, so each service that plays a Scenario or raises Alarms must. A process started on the host does not read `.env` by itself: run it with `uv run --env-file .env`. ThingsBoard's provisioning script reads it and stores it with the thresholds, as a server attribute of the Customer that holds the Stations (ADR 0007). It is fixed for a run: changing it means restarting, and for ThingsBoard provisioning again. It is not carried in the Telemetry Message, whose fields are fixed, nor in `thresholds.yaml`, which describes the water and not the run.
