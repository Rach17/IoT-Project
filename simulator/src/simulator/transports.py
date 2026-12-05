"""One transport per protocol. A transport belongs to one Station and holds its one connection.

`send` is attempted once: nothing here retries a Telemetry Message. What TCP resends by itself is
part of what is measured.
"""

import socket
from contextlib import suppress

import aiomqtt
import httpx

from simulator.encoders import Encoded

TIMEOUT_S = 10.0


class SendError(Exception):
    """A Telemetry Message that was not confirmed sent."""


class HttpTransport:
    """Sends one POST at a time: HTTP/1.1 cannot overlap requests on a connection."""

    overlapping = False

    def __init__(self, base_url: str, *, keepalive: bool, timeout: float = TIMEOUT_S) -> None:
        headers = {"Content-Type": "application/json"}
        if not keepalive:
            headers["Connection"] = "close"
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers=headers,
            timeout=timeout,
            # No idle expiry, so a slow rate does not quietly open new connections.
            limits=httpx.Limits(
                max_connections=1,
                max_keepalive_connections=1 if keepalive else 0,
                keepalive_expiry=None,
            ),
            # A proxy from the environment would change the path that is measured.
            trust_env=False,
        )

    async def __aenter__(self) -> "HttpTransport":
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self._client.aclose()

    async def ready(self) -> None:
        """Nothing to do: connecting is part of a request."""

    async def send(self, encoded: Encoded) -> None:
        try:
            response = await self._client.post(encoded.http_path, content=encoded.body)
        except httpx.HTTPError as error:
            raise SendError(f"{type(error).__name__}: {error}") from error
        if not response.is_success:
            raise SendError(f"HTTP {response.status_code}")


class MqttTransport:
    """Publishes over one connection, made on entry. With QoS 1, `send` returns on the PUBACK,
    and several publishes may be waiting for theirs at once.

    `ready` makes a lost connection again, before the next Telemetry Message is stamped. Nothing
    is resent.
    """

    overlapping = True

    def __init__(
        self,
        host: str,
        port: int,
        *,
        qos: int,
        client_id: str,
        username: str | None = None,
        timeout: float = TIMEOUT_S,
    ) -> None:
        self._qos = qos
        self._options = {
            "hostname": host,
            "port": port,
            "identifier": client_id,
            "username": username,
            "timeout": timeout,
            # Above paho's 20, so that a slow network does not hold publishes back in the client.
            "max_inflight_messages": 1000,
            # As asyncio does for HTTP: without it, Nagle's algorithm holds a small publish back
            # until the one before it is acknowledged by TCP.
            "socket_options": [(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)],
        }
        self._client: aiomqtt.Client | None = None

    async def __aenter__(self) -> "MqttTransport":
        await self.ready()
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        if self._client is not None:
            await self._disconnect(self._client)

    async def send(self, encoded: Encoded) -> None:
        client = self._client
        if client is None:
            raise SendError("not connected")
        try:
            await client.publish(encoded.mqtt_topic, encoded.body, qos=self._qos)
        except aiomqtt.MqttCodeError as error:
            await self._disconnect(client)
            raise SendError(str(error)) from error
        except aiomqtt.MqttError as error:
            raise SendError(str(error)) from error

    async def ready(self) -> None:
        """Connect, unless there is a live connection already."""
        # Two private attributes, so aiomqtt's version is pinned. The public ways cost more:
        # noticing a loss takes a task per Station iterating `messages`, and closing after a
        # failed connection with `__aexit__` waits for one more timeout.
        if self._client is not None and self._client._disconnected.done():
            await self._disconnect(self._client)
        if self._client is None:
            client = aiomqtt.Client(**self._options)
            # Overlapping publishes are intended; do not warn about them.
            client.pending_calls_threshold = 1000
            try:
                await client.__aenter__()
            except aiomqtt.MqttError as error:
                # aiomqtt leaves the socket open when no CONNACK comes.
                client._client.disconnect()
                raise SendError(f"cannot connect: {error}") from error
            self._client = client

    async def _disconnect(self, client: aiomqtt.Client) -> None:
        if client is not self._client:
            return
        self._client = None
        lost = client._disconnected
        if lost.done() and not lost.cancelled():
            lost.exception()  # looked at, or asyncio logs it as never retrieved
        with suppress(aiomqtt.MqttError):
            await client.__aexit__(None, None, None)
