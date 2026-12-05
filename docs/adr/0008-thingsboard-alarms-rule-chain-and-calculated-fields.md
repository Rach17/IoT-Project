# ThingsBoard keeps Threshold Alarms in a rule chain and Trend Alarms in calculated fields

ThingsBoard 4.3 replaced the device profile's alarm rules with calculated fields of type ALARM. They are the obvious tool for our Alarms, but one of their rules breaks the contract: an active Alarm's Severity may go up, never down. ThingsBoard skips the update when Severity would decrease (`AlarmCalculatedFieldState`, "severity is decreased"). We checked this on tb-node 4.3.1.9: a temperature going from -2 °C to 12 °C kept its Threshold Alarm Critical. The contract says a Threshold Alarm's Severity moves up and down within the same Alarm (ADR 0003).

- **Threshold Alarms live in the `Station` rule chain** (`backends/thingsboard/rule-chains/station.json`), which is the Station device profile's default rule chain. After saving the Readings, it fetches the thresholds from the Water quality Customer (ADR 0007). A TBEL script then gives each Parameter its Severity with `<` and `>`, and sends one message per Parameter. A Compliant Parameter goes to Clear Alarm. Any other goes to Create Alarm with the Severity `${severity}`, which updates the active Alarm of the same type in place, whether its Severity rises or falls. The Alarm types are `temperature threshold`, `ph threshold` and `turbidity threshold`.
- **Trend Alarms live in two calculated fields per Parameter** on the Station profile (`thingsboard_backend.trend`). A SCRIPT field computes the slope of ADR 0006 over a rolling argument and stores it as telemetry `<parameter>_trend`, in physical units per hour. It stores nothing when the window is less than 80 % full. An ALARM field then opens a Warning `<parameter> trend` while `|slope| > <parameter>_trend_per_hour` and clears it when it is not. A Trend Alarm is always a Warning, so the rule that Severity never falls does not apply.
- **Provisioning installs all of it** (`thingsboard-provision`): the rule chain, the six calculated fields and the `Water quality` dashboard (`backends/thingsboard/dashboards/water-quality.json`). It overwrites them each run. A calculated field that has not changed is left alone, so its rolling window keeps its Readings.

## Considered Options

- **ALARM calculated fields for both kinds**: one tool and no rule chain, but Severity never decreases.
- **A Threshold Alarm that clears and reopens when Severity falls**: works with ALARM fields, but then a Parameter going from Critical to Warning has two Alarms, which the contract forbids.
- **Trend Alarms in the rule chain**: one place for every Alarm, but each Reading would have to fetch the window of Readings from the database. The rolling argument of a calculated field holds them in memory.
- **One ALARM field per Parameter with the slope written in its TBEL conditions**: one field fewer per Parameter, but the slope code would appear in both the open and the clear rule, and the dashboard would have no slope to show.

## Consequences

- The ALARM fields do not appear when you list a profile's calculated fields without a type: on 4.3.1.9 `GET /api/calculatedField/DEVICE_PROFILE/{id}` leaves them out, whatever its documentation says. Provisioning lists them type by type.
- The rule engine handles a Station's messages in parallel. Two Readings that arrive a few milliseconds apart can update the Threshold Alarm in either order, so it may briefly show the older Reading's Severity until the next Reading arrives. At 5 msg/s this has not been seen. The integration test waits for each Reading to be handled before it sends the next.
- With no hysteresis (ADR 0003), a Parameter that hovers around a threshold opens and clears a new Threshold Alarm at each crossing. This is the contract, and every Backend does the same.
- A threshold changed at runtime takes effect on the next Reading. It does not re-evaluate the active Alarms. A changed Trend rate is applied at once, because the ALARM field re-evaluates when its arguments change.
