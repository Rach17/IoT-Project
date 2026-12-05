import asyncio
import json
from dataclasses import replace

import pytest

from contracts import SentRecord
from simulator.run import RunConfig, run
from simulator.scenario import Scenario
from simulator.transports import SendError

STILL = Scenario.model_validate(
    {"temperature": {"baseline": 20.0}, "ph": {"baseline": 7.4}, "turbidity": {"baseline": 2.0}}
)
HTTP = RunConfig(
    backend="tig",
    protocol="http",
    variant="keepalive",
    host="127.0.0.1",
    port=0,
    rate=100,
    count=3,
    linger_s=0,
)
MQTT = replace(HTTP, backend="custom", protocol="mqtt", variant="qos1")


def records(log):
    return [SentRecord.model_validate_json(line) for line in log.read_text().splitlines()]


def run_against(server_factory, config, log, **settings):
    async def scenario():
        async with server_factory() as server:
            vars(server).update(settings)
            summary = await run(replace(config, port=server.port), STILL, log)
        return server, summary

    return asyncio.run(scenario())


@pytest.mark.parametrize("config", [HTTP, MQTT], ids=["http", "mqtt"])
def test_every_send_of_every_station_is_in_the_sent_log(tmp_path, http_server, mqtt_broker, config):
    log = tmp_path / "id" / "sent.jsonl"
    factory = http_server if config.protocol == "http" else mqtt_broker
    config = replace(config, stations=2, network_profile="4g")

    server, summary = run_against(factory, config, log)

    logged = records(log)
    assert sorted((r.station_id, r.seq) for r in logged) == [
        (station, seq) for station in ("st-01", "st-02") for seq in range(3)
    ]
    assert all(r.ok and r.network_profile == "4g" and r.variant == config.variant for r in logged)
    received = {
        (m["station_id"], m["seq"]): (m["ts"], len(body))
        for _, body in server.received
        for m in [json.loads(body)]
    }
    assert received == {(r.station_id, r.seq): (r.ts, r.bytes) for r in logged}
    assert server.connections == 2
    assert (summary.sent, summary.failed) == (6, 0)


def test_a_failed_send_is_logged_and_the_run_goes_on(tmp_path, http_server):
    log = tmp_path / "sent.jsonl"

    server, summary = run_against(http_server, HTTP, log, status=500)

    assert [(r.seq, r.ok, r.error) for r in records(log)] == [
        (seq, False, "HTTP 500") for seq in range(3)
    ]
    assert len(server.received) == 3
    assert summary.failed == 3


def test_http_behind_schedule_stamps_ts_when_it_really_sends(tmp_path, http_server):
    log = tmp_path / "sent.jsonl"

    _, summary = run_against(http_server, HTTP, log, delay=0.1)

    stamps = [r.ts for r in records(log)]
    assert all(later - earlier >= 95 for earlier, later in zip(stamps, stamps[1:], strict=False))
    assert summary.achieved_rate < 15


def test_mqtt_does_not_wait_for_a_puback_before_the_next_publish(tmp_path, mqtt_broker):
    log = tmp_path / "sent.jsonl"

    run_against(mqtt_broker, replace(MQTT, timeout_s=0.3), log, acknowledge=False)

    stamps = [r.ts for r in records(log)]
    assert max(stamps) - min(stamps) < 200
    assert [r.ok for r in records(log)] == [False] * 3


@pytest.mark.parametrize("config", [HTTP, MQTT], ids=["http", "mqtt"])
def test_sends_cut_off_by_an_interruption_are_logged(tmp_path, http_server, mqtt_broker, config):
    log = tmp_path / "sent.jsonl"
    factory = http_server if config.protocol == "http" else mqtt_broker

    async def scenario():
        async with factory() as server:
            server.delay, server.acknowledge = 5, False
            task = asyncio.create_task(run(replace(config, port=server.port), STILL, log))
            while not server.received:
                await asyncio.sleep(0.01)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(scenario())

    logged = records(log)
    assert logged
    assert all(r.error == "interrupted" and not r.ok for r in logged)


def test_an_existing_sent_log_is_never_overwritten(tmp_path, http_server):
    log = tmp_path / "sent.jsonl"
    log.write_text("earlier run\n")

    with pytest.raises(FileExistsError):
        run_against(http_server, HTTP, log)

    assert log.read_text() == "earlier run\n"


def test_an_unreachable_broker_stops_the_run_before_it_starts(tmp_path):
    log = tmp_path / "sent.jsonl"

    with pytest.raises(SendError):
        asyncio.run(run(replace(MQTT, port=1), STILL, log))

    assert not log.exists()
