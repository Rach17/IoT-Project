# Emulate the network with tc netem in the simulator's container, uplink only

On one machine the links are too fast to tell the Pipelines apart, so the Network Profiles of ADR 0001 have to be emulated. They are applied by `tc netem` inside the simulator's own container: its entrypoint reads `NETWORK_PROFILE` (`ideal`, `4g` or `degraded`, as written in the sent-log) and sets up the container's network interface before the simulator starts. This takes the place of the separate network-emulation container that ADR 0001 mentions. Only packets leaving the simulator's container are delayed and dropped, so only the uplink from the Stations to the Backend is emulated. The Backends and their internal traffic (broker, database) are left untouched and need no change, so all three face exactly the same conditions. Only the simulator's container gets the `NET_ADMIN` capability.

## Considered Options

- **Pumba**: applies netem to a container from outside, but needs the Docker socket and is one more tool to pin and to time around each run.
- **netem on the Backend side**: to be repeated for each Backend, and it would also slow traffic between a Backend's own containers.
- **netem on the host's interfaces**: needs root on the host, and the interface names change with each container.
- **Both directions**: closer to a real link, but needs a second netem on the Backend side or an intermediate device. Not worth it for a comparison between Pipelines.

## Consequences

- Delays are one-way. Whatever the Backend sends back (TCP acknowledgements, MQTT `PUBACK`, HTTP responses) is neither delayed nor lost. The report states this.
- Every outgoing packet pays the delay, TCP handshakes included, so HTTP with a new connection per request waits for it about twice before the Telemetry Message arrives, and keep-alive once.
- Under the degraded profile one HTTP request therefore takes at least as long as the 200 ms between two messages at 5 msg/s, so a Station that waits for each response falls behind, and its queueing would count as End-to-end Latency. ADR 0005 says what the simulator does about it.
- TCP resends lost packets, so emulated loss mostly shows up as latency. A Telemetry Message goes missing only when a connection or a request fails, or when the simulator's container stops too early: packets still held by netem or waiting to be resent disappear with it, even if the send is logged as successful. The simulator has to let them leave before it exits: it waits `--linger` seconds (5 by default) after its last send. Only QoS 0 publishes and sends whose reply never came can still be held then, since the others end on the Backend's reply. Under the degraded profile a packet lost three times running is resent within about 3 s, and that happens to about 1 packet in 8000.
- Runs under a Network Profile must use the containerised simulator, which reaches the Backend by its Compose service name. A simulator started on the host sees no emulation.
- The latency subscriber (ADR 0002) runs outside that container, so the way back from the Backend is not emulated either. Containers and host share one clock.
- The host needs a Linux kernel with the `sch_netem` module.
