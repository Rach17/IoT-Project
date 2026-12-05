"""Stand-ins for the Backends' front doors: an HTTP server and an MQTT 3.1.1 broker that record
what reaches them over real sockets."""

import asyncio
from contextlib import asynccontextmanager

import pytest


class FakeServer:
    def __init__(self) -> None:
        self.port = 0
        self.connections = 0
        self.usernames: list[str | None] = []
        # HTTP: (path, body). MQTT: (topic, payload).
        self.received: list[tuple[str, bytes]] = []
        self.qos: list[int] = []
        self.status = 204
        self.acknowledge = True
        self.delay = 0.0
        self.writers: list[asyncio.StreamWriter] = []


async def _http(fake: FakeServer, reader, writer) -> None:
    while True:
        head = (await reader.readuntil(b"\r\n\r\n")).decode().split("\r\n")
        path = head[0].split()[1]
        headers = dict(line.lower().split(": ", 1) for line in head[1:] if line)
        body = await reader.readexactly(int(headers["content-length"]))
        fake.received.append((path, body))
        await asyncio.sleep(fake.delay)
        writer.write(f"HTTP/1.1 {fake.status} X\r\ncontent-length: 0\r\n\r\n".encode())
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


async def _mqtt(fake: FakeServer, reader, writer) -> None:
    while True:
        first, data = await _packet(reader)
        kind = first >> 4
        if kind == 1:  # CONNECT: protocol name, level, flags, keep-alive, client id, username
            flags = data[7]
            _, at = _string(data, 10)
            fake.usernames.append(_string(data, at)[0] if flags & 0x80 else None)
            writer.write(b"\x20\x02\x00\x00")
        elif kind == 3:  # PUBLISH
            qos = (first >> 1) & 3
            topic, at = _string(data, 0)
            packet_id = data[at : at + 2] if qos else b""
            fake.received.append((topic, data[at + len(packet_id) :]))
            fake.qos.append(qos)
            if qos and fake.acknowledge:
                writer.write(b"\x40\x02" + packet_id)
        elif kind == 14:  # DISCONNECT
            return
        await writer.drain()


@asynccontextmanager
async def _serve(handler):
    fake = FakeServer()

    async def on_connect(reader, writer):
        fake.connections += 1
        fake.writers.append(writer)
        try:
            await handler(fake, reader, writer)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(on_connect, "127.0.0.1", 0)
    fake.port = server.sockets[0].getsockname()[1]
    try:
        yield fake
    finally:
        server.close()


@pytest.fixture
def http_server():
    return lambda: _serve(_http)


@pytest.fixture
def mqtt_broker():
    return lambda: _serve(_mqtt)
