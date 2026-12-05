"""Stand-ins for the Backends' front doors: an HTTP endpoint and an MQTT 3.1.1 broker that record
what reaches them over real sockets."""

import asyncio
from contextlib import asynccontextmanager

import pytest


class FakeEndpoint:
    def __init__(self) -> None:
        self.port = 0
        self.connections = 0  # accepted so far
        self.open = 0  # not yet closed by either side
        self.writers: list[asyncio.StreamWriter] = []
        # HTTP: (path, body). MQTT: (topic, body).
        self.received: list[tuple[str, bytes]] = []

    async def converse(self, reader, writer) -> None:
        raise NotImplementedError

    def fall_silent(self) -> None:
        """Keep receiving, but never answer a Telemetry Message again."""
        raise NotImplementedError


class FakeHttp(FakeEndpoint):
    def __init__(self) -> None:
        super().__init__()
        self.status = 204
        self.delay = 0.0
        self.delays: list[float] = []  # for the first responses, ahead of `delay`

    def fall_silent(self) -> None:
        self.delay = 30

    async def converse(self, reader, writer) -> None:
        while True:
            head = (await reader.readuntil(b"\r\n\r\n")).decode().split("\r\n")
            path = head[0].split()[1]
            headers = dict(line.lower().split(": ", 1) for line in head[1:] if line)
            body = await reader.readexactly(int(headers["content-length"]))
            self.received.append((path, body))
            await asyncio.sleep(self.delays.pop(0) if self.delays else self.delay)
            writer.write(f"HTTP/1.1 {self.status} X\r\ncontent-length: 0\r\n\r\n".encode())
            await writer.drain()
            if headers.get("connection") == "close":
                return


async def _packet(reader) -> tuple[int, bytes]:
    first = (await reader.readexactly(1))[0]
    length, shift = 0, 0
    while True:
        byte = (await reader.readexactly(1))[0]
        length |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return first, await reader.readexactly(length)


def _string(data: bytes, at: int) -> tuple[str, int]:
    end = at + 2 + int.from_bytes(data[at : at + 2])
    return data[at + 2 : end].decode(), end


class FakeBroker(FakeEndpoint):
    def __init__(self) -> None:
        super().__init__()
        self.usernames: list[str | None] = []
        self.qos: list[int] = []
        self.connack = True
        self.acknowledge = True

    def fall_silent(self) -> None:
        self.acknowledge = False

    async def converse(self, reader, writer) -> None:
        while True:
            first, data = await _packet(reader)
            kind = first >> 4
            if kind == 1:  # CONNECT: protocol name, level, flags, keep-alive, client id, username
                flags = data[7]
                _, at = _string(data, 10)
                self.usernames.append(_string(data, at)[0] if flags & 0x80 else None)
                if self.connack:
                    writer.write(b"\x20\x02\x00\x00")
            elif kind == 3:  # PUBLISH
                qos = (first >> 1) & 3
                topic, at = _string(data, 0)
                packet_id = data[at : at + 2] if qos else b""
                self.received.append((topic, data[at + len(packet_id) :]))
                self.qos.append(qos)
                if qos and self.acknowledge:
                    writer.write(b"\x40\x02" + packet_id)
            elif kind == 14:  # DISCONNECT
                return
            await writer.drain()


@asynccontextmanager
async def _serve(endpoint: FakeEndpoint):
    async def on_connect(reader, writer):
        endpoint.connections += 1
        endpoint.open += 1
        endpoint.writers.append(writer)
        try:
            await endpoint.converse(reader, writer)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            endpoint.open -= 1
            writer.close()

    server = await asyncio.start_server(on_connect, "127.0.0.1", 0)
    endpoint.port = server.sockets[0].getsockname()[1]
    try:
        yield endpoint
    finally:
        server.close()


@pytest.fixture
def fake_http():
    return lambda: _serve(FakeHttp())


@pytest.fixture
def fake_broker():
    return lambda: _serve(FakeBroker())


@pytest.fixture
def fake_for():
    """The stand-in that speaks a protocol, `"http"` or `"mqtt"`."""
    return lambda protocol: _serve(FakeHttp() if protocol == "http" else FakeBroker())
