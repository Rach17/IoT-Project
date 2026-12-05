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


def run_against(fake, config, log, **settings):
    async def exercise():
        async with fake() as endpoint:
            vars(endpoint).update(settings)
            summary = await run(replace(config, port=endpoint.port), STILL, log)
        return endpoint, summary

    return asyncio.run(exercise())


@pytest.mark.parametrize("config", [HTTP, MQTT], ids=["http", "mqtt"])
def test_every_send_of_every_station_is_in_the_sent_log(tmp_path, fake_for, config):
    log = tmp_path / "id" / "sent.jsonl"
    protocol = config.protocol
    config = replace(config, stations=2, network_profile="4g")

    endpoint, summary = run_against(lambda: fake_for(protocol), config, log)

    logged = records(log)
    assert sorted((r.station_id, r.seq) for r in logged) == [
        (station, seq) for station in ("st-01", "st-02") for seq in range(3)
    ]
    assert all(r.ok and r.network_profile == "4g" and r.variant == config.variant for r in logged)
    received = {
        (m["station_id"], m["seq"]): (m["ts"], len(body))
        for _, body in endpoint.received
        for m in [json.loads(body)]
    }
    assert received == {(r.station_id, r.seq): (r.ts, r.bytes) for r in logged}
    assert endpoint.connections == 2
    assert (summary.attempted, summary.failed) == (6, 0)


def test_a_failed_send_is_logged_and_the_run_goes_on(tmp_path, fake_http):
    log = tmp_path / "sent.jsonl"

    endpoint, summary = run_against(fake_http, HTTP, log, status=500)

    assert [(r.seq, r.ok, r.error) for r in records(log)] == [
        (seq, False, "HTTP 500") for seq in range(3)
    ]
    assert len(endpoint.received) == 3
    assert summary.failed == 3


def test_http_behind_schedule_stamps_ts_when_it_really_sends(tmp_path, fake_http):
    log = tmp_path / "sent.jsonl"

    _, summary = run_against(fake_http, HTTP, log, delay=0.1)

    stamps = [r.ts for r in records(log)]
    assert all(later - earlier >= 95 for earlier, later in zip(stamps, stamps[1:], strict=False))
    assert summary.achieved_rate < 15


def test_mqtt_does_not_wait_for_a_puback_before_the_next_publish(tmp_path, fake_broker):
    log = tmp_path / "sent.jsonl"

    run_against(fake_broker, replace(MQTT, timeout_s=0.3), log, acknowledge=False)

    stamps = [r.ts for r in records(log)]
    assert max(stamps) - min(stamps) < 200
    assert [r.ok for r in records(log)] == [False] * 3


@pytest.mark.parametrize("config", [HTTP, MQTT], ids=["http", "mqtt"])
def test_sends_cut_off_by_an_interruption_are_logged(tmp_path, fake_for, config):
    log = tmp_path / "sent.jsonl"

    async def exercise():
        async with fake_for(config.protocol) as endpoint:
            endpoint.fall_silent()
            task = asyncio.create_task(run(replace(config, port=endpoint.port), STILL, log))
            async with asyncio.timeout(5):  # fail, not hang, if the run died
                while not endpoint.received:
                    await asyncio.sleep(0.01)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(exercise())

    logged = records(log)
    assert logged
    assert all(r.error == "interrupted" and not r.ok for r in logged)


def test_an_existing_sent_log_is_never_overwritten(tmp_path, fake_http):
    log = tmp_path / "sent.jsonl"
    log.write_text("earlier run\n")

    with pytest.raises(FileExistsError):
        run_against(fake_http, HTTP, log)

    assert log.read_text() == "earlier run\n"


def test_an_unreachable_broker_stops_the_run_before_it_starts(tmp_path):
    log = tmp_path / "sent.jsonl"

    with pytest.raises(SendError):
        asyncio.run(run(replace(MQTT, port=1), STILL, log))

    assert not log.exists()


def test_after_a_stall_a_station_does_not_make_up_lost_time_in_a_burst(tmp_path, fake_http):
    log = tmp_path / "sent.jsonl"

    _, summary = run_against(fake_http, replace(HTTP, rate=20, count=8), log, delays=[0.0, 0.3])

    stamps = [r.ts for r in records(log)]
    gaps = [later - earlier for earlier, later in zip(stamps, stamps[1:], strict=False)]
    assert min(gaps) >= 40  # one interval is 50 ms
    assert summary.achieved_rate < 16


def test_a_failed_reconnection_is_logged_with_its_cause_and_leaves_no_socket_open(
    tmp_path, fake_broker
):
    log = tmp_path / "sent.jsonl"
    config = replace(MQTT, rate=10, timeout_s=0.2)

    async def exercise():
        async with fake_broker() as broker:
            task = asyncio.create_task(run(replace(config, port=broker.port), STILL, log))
            async with asyncio.timeout(5):  # fail, not hang, if the run died
                while not broker.received:
                    await asyncio.sleep(0.005)
            broker.connack = False
            broker.writers[0].close()
            await task
            await asyncio.sleep(0.05)
            return broker.connections, broker.open

    assert asyncio.run(exercise()) == (3, 0)
    first, *others = records(log)
    assert first.ok
    assert [r.error.startswith("cannot connect: ") for r in others] == [True, True]
