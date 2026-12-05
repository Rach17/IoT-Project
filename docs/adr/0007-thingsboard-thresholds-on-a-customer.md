# ThingsBoard keeps the thresholds as server attributes of the Customer that holds the Stations

ThingsBoard's Alarm rules (#10) need the thresholds of `config/thresholds.yaml` and the Acceleration Factor, and the team must be able to change a threshold at runtime in ThingsBoard's own tool (ADR 0003). The provisioning script (`thingsboard-provision`) logs in as the tenant administrator, so these values must live somewhere that account can write.

- **Provisioning puts every Station device in one Customer, `Water quality`, and writes the values as that Customer's server attributes**, one number per attribute, because a rule takes each dynamic value from one attribute: `temperature_warning_below`, `ph_critical_above`, `turbidity_trend_per_hour`, `trend_window_minutes`, `acceleration_factor`, and so on. A threshold the file leaves out (turbidity has no lower one) has no attribute.
- **The rules read them from the device's owner**: the Station rule chain of the Threshold Alarms with its customer-attributes node, and the calculated fields of the Trend Alarms as arguments from the current owner (ADR 0008). A change at runtime is one edit on the Customer, in the Customer's attributes or the dashboard's Thresholds form.
- **Provisioning writes the starting values each time it runs**, over any runtime change, so that a fresh start and a change of `ACCELERATION_FACTOR` both need only one command.

## Considered Options

- **The tenant's server attributes**: the first choice, as every rule can read them, but ThingsBoard 4.3.1.9 lets a tenant administrator read them and not write them (HTTP 403). Writing them as the system administrator would make every runtime change need that account too.
- **Each device's server attributes**: every rule can read them, but a runtime change means 50 edits, and the devices could disagree.
- **Thresholds written into the alarm rules as constants**: no attributes at all, but a runtime change means editing the rules, and the provisioning of #9 would depend on the rule design of #10.
