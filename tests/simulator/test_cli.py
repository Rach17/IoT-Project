import asyncio

import pytest

from contracts import SentRecord
from simulator.cli import main, parse_args


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    monkeypatch.delenv("ACCELERATION_FACTOR", raising=False)
    monkeypatch.delenv("NETWORK_PROFILE", raising=False)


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

    config = parse_args(["--backend", "tig", "--protocol", "mqtt"]).config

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


def test_a_run_writes_runs_id_sent_jsonl(tmp_path, http_server, capsys):
    async def scenario():
        async with http_server() as server:
            argv = ["--backend", "custom", "--protocol", "http", "--host", "127.0.0.1"]
            argv += ["--port", str(server.port), "--count", "2", "--rate", "50", "--linger", "0"]
            argv += ["--run-id", "demo", "--runs-dir", str(tmp_path)]
            # `main` has its own event loop, so it runs in a thread beside the server's.
            return await asyncio.to_thread(main, argv)

    assert asyncio.run(scenario()) == 0

    lines = (tmp_path / "demo" / "sent.jsonl").read_text().splitlines()
    assert [SentRecord.model_validate_json(line).seq for line in lines] == [0, 1]
    assert "2 sent, 0 failed" in capsys.readouterr().out


def test_failures_and_an_unreachable_backend_give_a_non_zero_exit(tmp_path):
    argv = ["--backend", "custom", "--port", "1", "--count", "1", "--linger", "0"]
    argv += ["--runs-dir", str(tmp_path)]

    assert main([*argv, "--protocol", "http", "--run-id", "a"]) == 1
    assert main([*argv, "--protocol", "mqtt", "--run-id", "b"]) == 1
