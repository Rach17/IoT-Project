# Measure end-to-end latency by loopback subscription on the simulator's machine

End-to-end latency is the time from a reading's `ts` (real wall-clock time, never simulated time) to the moment the same reading comes back from the backend to a client subscribed to it (WebSocket) on the machine that runs the simulator. Both instants are read from the same clock, so no clock synchronisation is needed, and the measured path includes ingestion, persistence and broadcast. As a result, every backend must offer a live subscription: ThingsBoard has one built in, and the Custom backend must provide a WebSocket broadcast for this reason alone. TIG has no clean push path, so its latency is measured by polling InfluxDB, which is less precise; the report states this.

## Consequences

- The scenario acceleration factor only compresses the scenario script. `ts` stays real time, which is why the slope measured for a Trend Alarm is divided by the acceleration factor (ADR 0003).
- Measurement runs (latency, bandwidth, load) always run without acceleration.
