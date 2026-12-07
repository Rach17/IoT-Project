import asyncio
import signal
import sys
from pathlib import Path

import pytest

from contracts import SentRecord
from simulator.cli import main, parse_args

REPOSITORY = Path(__file__).parents[2]


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    monkeypatch.delenv("ACCELERATION_FACTOR", raising=False)
    monkeypatch.delenv("NETWORK_PROFILE", raising=False)
    monkeypatch.delenv("NETWORK_PROFILE_APPLIED", raising=False)


@pytest.mark.parametrize(
    ("argv", "variant", "port"),
    [
        (["--backend", "custom", "--protocol", "mqtt"], "qos1", 1883),
        (["--backend", "custom", "--protocol", "http"], "keepalive", 8000),
        (["--backend", "thingsboard", "--protocol", "http"], "keepalive", 8080),
        (["--backend", "tig", "--protocol", "http"], "keepalive", 8080),
    ],
)
def test_defaults_follow_the_pipeline_and_the_experiment_protocol(argv, variant, port):
    config = parse_args(argv).config

    assert (config.variant, config.host, config.port) == (variant, "localhost", port)
    assert (config.rate, config.stations, config.count) == (5, 1, 300)
    assert (config.acceleration_factor, config.network_profile) == (1, "ideal")


def test_the_environment_gives_the_acceleration_factor_and_network_profile(monkeypatch):
    monkeypatch.setenv("ACCELERATION_FACTOR", "60")
    monkeypatch.setenv("NETWORK_PROFILE", "degraded")
    monkeypatch.setenv("NETWORK_PROFILE_APPLIED", "degraded")  # by the container's entrypoint

    config = parse_args(["--backend", "tig", "--protocol", "mqtt", "--host", "mosquitto"]).config

    assert (config.acceleration_factor, config.network_profile) == (60, "degraded")


@pytest.mark.parametrize(
    "extra",
    [
        ["--variant", "keepalive"],
        ["--rate", "0"],
        ["--rate", "inf"],
        ["--stations", "0"],
        ["--count", "0"],
        ["--linger", "-1"],
        ["--scenario", "no-such-scenario"],
    ],
)
def test_bad_arguments_are_refused(extra):
    with pytest.raises(SystemExit) as refusal:
        parse_args(["--backend", "tig", "--protocol", "mqtt", *extra])

    assert refusal.value.code == 2


def test_bad_environment_values_are_refused(monkeypatch):
    monkeypatch.setenv("NETWORK_PROFILE", "5g")

    with pytest.raises(SystemExit):
        parse_args(["--backend", "tig", "--protocol", "mqtt"])


def test_on_the_host_a_network_profile_is_refused_as_nothing_would_be_emulated(monkeypatch, capsys):
    monkeypatch.setenv("NETWORK_PROFILE", "4g")

    with pytest.raises(SystemExit):
        parse_args(["--backend", "tig", "--protocol", "mqtt"])

    assert "nothing is emulated" in capsys.readouterr().err


def test_a_profile_other_than_the_one_the_entrypoint_applied_is_refused(monkeypatch, capsys):
    monkeypatch.setenv("NETWORK_PROFILE", "degraded")
    monkeypatch.setenv("NETWORK_PROFILE_APPLIED", "4g")

    with pytest.raises(SystemExit):
        parse_args(["--backend", "tig", "--protocol", "mqtt", "--host", "mosquitto"])

    assert "the container applied 4g" in capsys.readouterr().err


def test_in_the_container_the_backend_must_be_named_as_localhost_is_the_container(
    monkeypatch, capsys
):
    monkeypatch.setenv("NETWORK_PROFILE_APPLIED", "ideal")

    with pytest.raises(SystemExit):
        parse_args(["--backend", "tig", "--protocol", "mqtt"])

    assert "--host" in capsys.readouterr().err


def test_a_run_writes_runs_id_sent_jsonl(tmp_path, fake_http, capsys):
    async def exercise():
        async with fake_http() as endpoint:
            argv = ["--backend", "custom", "--protocol", "http", "--host", "127.0.0.1"]
            argv += ["--port", str(endpoint.port), "--count", "2", "--rate", "50", "--linger", "0"]
            argv += ["--run-id", "demo", "--runs-dir", str(tmp_path)]
            # `main` has its own event loop, so it runs in a thread beside the server's.
            return await asyncio.to_thread(main, argv)

    assert asyncio.run(exercise()) == 0

    lines = (tmp_path / "demo" / "sent.jsonl").read_text().splitlines()
    assert [SentRecord.model_validate_json(line).seq for line in lines] == [0, 1]
    assert "2 attempted, 0 failed" in capsys.readouterr().out


def test_first_station_names_the_run_s_first_station(tmp_path, fake_http):
    # So that runs with different Scenarios can play side by side, one Station each.
    async def exercise():
        async with fake_http() as endpoint:
            argv = ["--backend", "custom", "--protocol", "http", "--host", "127.0.0.1"]
            argv += ["--port", str(endpoint.port), "--count", "1", "--rate", "50", "--linger", "0"]
            argv += ["--stations", "2", "--first-station", "3"]
            argv += ["--run-id", "demo", "--runs-dir", str(tmp_path)]
            return await asyncio.to_thread(main, argv)

    assert asyncio.run(exercise()) == 0

    lines = (tmp_path / "demo" / "sent.jsonl").read_text().splitlines()
    stations = {SentRecord.model_validate_json(line).station_id for line in lines}
    assert stations == {"st-03", "st-04"}


def test_failures_and_an_unreachable_backend_give_a_non_zero_exit(tmp_path):
    argv = ["--backend", "custom", "--port", "1", "--count", "1", "--linger", "0"]
    argv += ["--runs-dir", str(tmp_path)]

    assert main([*argv, "--protocol", "http", "--run-id", "a"]) == 1
    assert main([*argv, "--protocol", "mqtt", "--run-id", "b"]) == 1


@pytest.mark.parametrize("stop", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_stopped_process_logs_the_send_under_way(tmp_path, fake_http, stop):
    async def exercise():
        async with fake_http() as endpoint:
            endpoint.fall_silent()
            command = "from simulator.cli import main; raise SystemExit(main())"
            argv = ["--backend", "tig", "--protocol", "http", "--host", "127.0.0.1"]
            argv += ["--port", str(endpoint.port), "--run-id", "stopped"]
            argv += ["--runs-dir", str(tmp_path)]
            # A test runner started in the background may itself ignore these signals.
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-c",
                command,
                *argv,
                cwd=REPOSITORY,
                preexec_fn=lambda: signal.signal(stop, signal.SIG_DFL),
            )
            try:
                async with asyncio.timeout(10):
                    while not endpoint.received:
                        await asyncio.sleep(0.01)
                    process.send_signal(stop)
                    return await process.wait()
            finally:
                if process.returncode is None:
                    process.kill()

    assert asyncio.run(exercise()) == 130
    [line] = (tmp_path / "stopped" / "sent.jsonl").read_text().splitlines()
    assert SentRecord.model_validate_json(line).error == "interrupted"
