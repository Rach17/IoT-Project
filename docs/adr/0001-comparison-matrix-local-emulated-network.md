# Compare 2 protocols × 3 backends, all local, over an emulated network

The project is a university module whose value lies in comparing approaches, so we build every combination of protocol (MQTT, HTTP) and backend (ThingsBoard, Custom, TIG): six pipelines. Building fewer would leave us unable to tell whether a difference in results comes from the protocol or from the backend. Everything runs locally in Docker Compose, with one backend started at a time (a 15 GB machine cannot run ThingsBoard next to the others cleanly). A real cloud VM is not used. Because latencies on localhost are too small to separate the protocols, a network-emulation container applies named Network Profiles (ideal, 4G, degraded) between the simulator and the backends.

## Considered Options

- **Two pipelines only** (for example, MQTT → ThingsBoard against HTTP → Custom): less work, but protocol and backend effects are confounded.
- **A cloud VM**: real network, but it costs money and setup time, and the conditions cannot be reproduced; the emulated profiles give repeatable conditions instead.
