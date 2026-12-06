# The Trend Alarm slope is a least-squares fit over the raw Readings of a well-filled window

ADR 0003 fixed the window (15 Scenario minutes), the physical rates, the strict `>` and the division by the Acceleration Factor, but not how the slope is computed. Three Backends built in three tools must raise the same Trend Alarms on the same Readings, so they all compute it the same way:

- **The slope is the ordinary least-squares slope of the Readings against `ts`**, over every Reading of one (Station, Parameter) whose `ts` is in the window. Compute it with `ts` in seconds counted from the window's first Reading, not raw epoch milliseconds, so the sums keep their precision in every tool. Multiply by 3600 for a rate per hour, then apply ADR 0003: divide by the Acceleration Factor and compare its absolute value with `trend_per_hour` using `>`.
- **The window ends at the newest Reading and covers 15 ÷ factor real minutes back from it**, its start included. A Backend that evaluates on a schedule rather than on each Reading ends the window at the evaluation time instead.
- **Readings go in raw.** Nobody averages them into buckets first.
- **A slope counts only when the window is at least 80 % full**: the newest and oldest Readings in it must be at least 12 Scenario minutes apart (12 × 60 ÷ factor real seconds). A window that is less full than that gives no result: no Trend Alarm opens, and an active one keeps its state.
- **A Trend Alarm clears when a counted slope no longer exceeds its rate** (GLOSSARY: "clears when the change slows down").
- **Two Backends agree when they raise Trend Alarms on the same Parameters, opening and clearing within about 10 s of real time of each other.** Each evaluates at its own pace: Custom and ThingsBoard on each Reading, Grafana on its alert rule schedule. Nobody adds a timer to match the others.

## Fallback

If the least-squares slope cannot be built correctly in Flux (TIG) or TBEL (ThingsBoard), all three Backends switch together to the **difference of half-window means**: the mean of the Readings in the newer half of the window minus the mean of the older half, divided by the time between the mean `ts` of the two halves. On our Scenarios it opens the same Trend Alarms within about a Scenario minute of least squares, and it needs only averages. One method for everyone is the rule; a Backend never uses a different one alone.

**Status (2026-12-05):** the fallback is not needed. On the pinned images, least squares matches Python to about 1e-10 in TBEL and 1e-12 in Flux, and a Grafana alert rule on the Flux query fires and clears as expected. The fallback stays in the ADR in case an image is changed.

## Considered Options

- **Last minus first**: the simplest, but it rests on two noisy Readings. In simulation at 5 msg/s and factor 60, it opened and closed the Trend Alarm about seven times per Parameter in the thermal drift Scenario, where the other methods opened it once.
- **Difference of half-window means**: as stable as least squares on our Scenarios and easier to write with averages, but a home-made estimator the report would have to justify. Kept as the fallback.
- **Averaging into fifteen one-minute buckets first**: every Backend would get the same small input at any rate, but it adds a step everywhere, the buckets are 1 s long at factor 60, and it is not known whether ThingsBoard can make them.
- **No minimum fill**: the earliest detection, but between 44 and 172 false Trend Alarms on the nominal Scenario over 20 runs of 4 h (all Parameters together), depending on the method and rate.
- **A 50 % minimum fill**: no false Trend Alarms with least squares in the same simulation, but less margin against noise than 80 %.
- **A minimum number of Readings**: it depends on the send rate, so the same window would count at one rate and not at another.
- **Every Backend evaluating every 10 s**: closer agreement, but Custom and ThingsBoard would need a timer that nothing else asks for.
- **Exact agreement**: not achievable across these tools.

## Consequences

- **ThingsBoard (tb-node 4.3.1.9, verified):** the default tenant profile allows 1000 points per rolling argument, and the script sees the newest 1000 beyond that, with no error. Provisioning sets each argument's "Max values" to 1000. A full window must fit: send rate × 900 ÷ factor ≤ 1000, so at 5 msg/s the factor must be 5 or more. At about 3100 points a script stopped, which we attribute to `TBEL_MAX_TOTAL_ARGS_SIZE` (100 000); this is an inference, so we stay at 1000.
- **TBEL pitfalls (verified):** read a rolling argument with `foreach (p : temperature)`; `.values` and `.size()` fail. A script that errors three times is blocked for 60 s by default, so the script returns early when there are too few points.
- **Grafana and Flux (verified, Grafana 12.4.16 and InfluxDB 2.7.12):** the shortest evaluation interval is 10 s; Grafana rejects 1, 5 and 15 s. The query must not end with `|> group()`: one table per Station (grouped by `station_id`) gives one alert instance each, while an ungrouped table fails with "input data must be a wide series but got type long" (re-checked on the provisioned rules, 2026-12-06). The rule sets `noDataState: KeepLast` and a high `missingSeriesEvalsToResolve`, so a silent Station's firing Alarm keeps its state, as the minimum-fill rule requires.
- **Not yet tested:** the Telegraf flush interval. At factor 60 the window is 15 s and must span 12 s, so Telegraf must flush every 1–2 s or Trend Alarms may not open. Grafana file provisioning is tested (ADR 0009), and so is a Trend Alarm opening in Grafana. ThingsBoard raises its Trend Alarms from the slope with one calculated field per Parameter, so three Parameters in one field was not needed (ADR 0008).
- Measurement runs (60 s at factor 1) never fill the window, so they never open a Trend Alarm. Trend Alarms are shown in demo runs with the alarm Scenarios and a factor such as 60.
- After startup, or after a gap long enough to empty the window, no Trend Alarm can open for 12 Scenario minutes. The alarm Scenarios start changing at minute 20, after the window has filled.
- The turbidity spike may show as one Trend Alarm or two (the rise, then the fall), depending on whether an evaluation lands near the peak. Both are accepted.
- Grafana's shortest alert evaluation interval, believed to be 10 s, is 10 Scenario minutes at factor 60. If that proves too coarse, the demo uses a lower factor.
- Shared Trend Alarm cases, Readings with the expected open and clear times, go next to the Severity cases so each Backend can check its rule against them.
