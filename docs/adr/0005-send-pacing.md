# A Station keeps one connection; if it falls behind, it sends late rather than hide a queue

Under the degraded Network Profile one HTTP request takes at least as long as the 200 ms between two Telemetry Messages at 5 msg/s (ADR 0004). A Station therefore behaves as its protocol allows on a single connection:

- **HTTP waits for each response** before the next request, since HTTP/1.1 cannot usefully overlap requests on one connection. New connection per request is sequential too.
- **MQTT does not wait.** QoS 1 publishes overlap on the one connection, each completing on its own `PUBACK`.
- **`ts` is stamped just before the real send**, never at the scheduled time. A late Station does not count its waiting as End-to-end Latency.
- **Lost time is not made up.** A send more than a tenth of an interval late moves the rest of the schedule, so a Station recovering from a stall does not send a burst.
- **A lost MQTT connection is made again before the next Telemetry Message is stamped.** The attempt delays the schedule, by up to the timeout, and is not counted as latency. If it fails, that Telemetry Message is logged as failed with the reason. Nothing is resent.
- **No Telemetry Message is skipped or resent.** A run sends the same count under every profile; a late one just takes longer.

The cost is that a Station that has been held up offers less than the asked rate. The simulator prints the achieved rate of its slowest Station, and the report gives it next to the latencies.

## Considered Options

- **A pool of connections, so HTTP keeps the rate**: the offered load is the same everywhere, but keep-alive would no longer mean one connection per Station.
- **MQTT QoS 1 waiting for each `PUBACK`**: both protocols would be paced alike, but it hides a real difference between them and holds MQTT back for no reason of its own.
- **Stamping `ts` at the scheduled time**: the queue would show as latency that grows with the length of the run, so percentiles would depend on the message count.
- **Skipping late messages**: the rate holds, but they would look like loss.
- **Catching up after a stall**: the run keeps its length, but the Backend receives a burst that no Station would produce, and the printed rate hides the stall.

## Consequences

- Under the degraded profile, HTTP runs offer less load than MQTT runs. Compare their resource use with that in mind.
- The sent-log gets its line when a send ends. Interrupting the simulator (Ctrl-C, SIGTERM, SIGHUP) logs the sends under way as `interrupted`; SIGKILL loses their lines, although they may have arrived.
- `ok` does not say what arrived. A publish whose `PUBACK` timed out may still be delivered (`ok: false`), and a QoS 0 publish may be lost after it was written (`ok: true`).
- Loss is therefore Stations × count, minus the distinct (`station_id`, `seq`) the Backend holds. Gaps in `seq` alone miss what was lost at the end of a run. A run that was interrupted or killed is run again.
- With several Stations, their schedules are spread over one send interval, not started in the same instant.
- Readings do not depend on lateness: a Station's Scenario time is still `seq / rate`.
