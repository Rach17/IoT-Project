import asyncio

import pytest

from simulator.encoders import Encoded
from simulator.transports import HttpTransport, MqttTransport, SendError

ENCODED = Encoded(b'{"seq":0}', mqtt_topic="stations/st-01/telemetry", http_path="/telemetry")


@pytest.mark.parametrize(("keepalive", "connections"), [(True, 1), (False, 3)])
def test_http_posts_the_payload_reusing_the_connection_only_with_keep_alive(
    fake_http, keepalive, connections
):
    async def exercise():
        async with fake_http() as endpoint:
            url = f"http://127.0.0.1:{endpoint.port}"
            async with HttpTransport(url, keepalive=keepalive) as transport:
                for _ in range(3):
                    await transport.send(ENCODED)
            return endpoint

    endpoint = asyncio.run(exercise())

    assert endpoint.received == [("/telemetry", ENCODED.body)] * 3
    assert endpoint.connections == connections


def test_http_reports_an_error_response_without_retrying(fake_http):
    async def exercise():
        async with fake_http() as endpoint:
            endpoint.status = 500
            url = f"http://127.0.0.1:{endpoint.port}"
            async with HttpTransport(url, keepalive=True) as transport:
                with pytest.raises(SendError, match="500"):
                    await transport.send(ENCODED)
            return endpoint

    assert len(asyncio.run(exercise()).received) == 1


def test_http_reports_an_unreachable_backend():
    async def exercise():
        async with HttpTransport("http://127.0.0.1:1", keepalive=True) as transport:
            await transport.send(ENCODED)

    with pytest.raises(SendError, match="ConnectError"):
        asyncio.run(exercise())


@pytest.mark.parametrize("qos", [0, 1])
def test_mqtt_publishes_every_message_over_one_connection(fake_broker, qos):
    async def exercise():
        async with fake_broker() as broker:
            async with MqttTransport(
                "127.0.0.1", broker.port, qos=qos, client_id="st-01", username="st-01"
            ) as transport:
                for _ in range(3):
                    await transport.send(ENCODED)
            await asyncio.sleep(0.05)
            return broker

    broker = asyncio.run(exercise())

    assert broker.received == [(ENCODED.mqtt_topic, ENCODED.body)] * 3
    assert broker.qos == [qos] * 3
    assert broker.connections == 1
    assert broker.usernames == ["st-01"]


def test_mqtt_qos1_reports_a_missing_acknowledgement_without_publishing_again(fake_broker):
    async def exercise():
        async with fake_broker() as broker:
            broker.acknowledge = False
            async with MqttTransport(
                "127.0.0.1", broker.port, qos=1, client_id="st-01", timeout=0.2
            ) as transport:
                with pytest.raises(SendError):
                    await transport.send(ENCODED)
            return broker

    assert len(asyncio.run(exercise()).received) == 1


def test_mqtt_reports_an_unreachable_broker_on_entry():
    async def exercise():
        async with MqttTransport("127.0.0.1", 1, qos=0, client_id="st-01"):
            pass

    with pytest.raises(SendError):
        asyncio.run(exercise())


def test_mqtt_connects_again_after_a_lost_connection_without_losing_the_next_message(fake_broker):
    async def exercise():
        async with fake_broker() as broker:
            async with MqttTransport("127.0.0.1", broker.port, qos=1, client_id="st-01") as t:
                broker.writers[0].close()
                await asyncio.sleep(0.05)
                await t.ready()
                await t.send(ENCODED)
            return broker

    broker = asyncio.run(exercise())

    assert (broker.connections, len(broker.received)) == (2, 1)


def test_mqtt_closes_the_socket_when_no_connack_comes(fake_broker):
    async def exercise():
        async with fake_broker() as broker:
            broker.connack = False
            transport = MqttTransport(
                "127.0.0.1", broker.port, qos=1, client_id="st-01", timeout=0.2
            )
            with pytest.raises(SendError, match="cannot connect"):
                await transport.ready()
            await asyncio.sleep(0.05)
            return broker.connections, broker.open

    assert asyncio.run(exercise()) == (1, 0)
