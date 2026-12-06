"""The Custom Backend's MQTT subscription to every Station's telemetry topic."""

import asyncio
import logging
from collections.abc import AsyncIterator

import aiomqtt

from contracts import routes
from custom_backend.app import MqttSource

log = logging.getLogger(__name__)

CLIENT_ID = "custom-backend"
RECONNECT_S = 1.0


def mqtt_source(host: str, port: int) -> MqttSource:
    """Publishes on `stations/+/telemetry`, for as long as it is iterated.

    The session is persistent: while the Backend restarts, the broker keeps the QoS 1 publishes
    for it, and a lost connection is made again without losing them.
    """

    async def source() -> AsyncIterator[tuple[str, bytes]]:
        while True:
            try:
                async with aiomqtt.Client(
                    host, port, identifier=CLIENT_ID, clean_session=False
                ) as client:
                    await client.subscribe(routes.TELEMETRY_TOPIC_FILTER, qos=1)
                    log.info("subscribed to %s on %s:%d", routes.TELEMETRY_TOPIC_FILTER, host, port)
                    async for message in client.messages:
                        payload = message.payload
                        if isinstance(payload, str):
                            payload = payload.encode()
                        elif not isinstance(payload, bytes | bytearray):
                            payload = b""  # an empty publish: refused as invalid
                        yield message.topic.value, bytes(payload)
            except aiomqtt.MqttError as error:
                log.warning("MQTT connection lost (%s); again in %.0f s", error, RECONNECT_S)
                await asyncio.sleep(RECONNECT_S)

    return source
