import asyncio
import json
import sys

import pytest

from bench import cli
from bench.analysis import Arrival, Key
from bench.sources import now_ms

T0 = 1_800_000_000_000


class FakeSource:
    """Sees every Telemetry Message of the run at once, and holds all but the last."""

    async def listen(self, arrivals: list[Arrival], ready: asyncio.Event) -> None:
        ready.set()
        for seq in range(3):
            arrivals.append(Arrival("st-01", seq, T0 + seq, T0 + seq + 10))
        await asyncio.sleep(3600)

    async def held(self, start_ms: int) -> set[Key]:
        return {("st-01", seq, T0 + seq) for seq in range(2)}


def writer_script(runs_dir, run_id: str, *, exit_code: int = 0) -> list[str]:
    record = {
        "station_id": "st-01", "backend": "custom", "protocol": "mqtt", "variant": "qos1",
        "network_profile": "ideal", "bytes": 90, "ok": True, "error": None,
    }  # fmt: skip
    code = (
        "import json, pathlib, sys\n"
        f"d = pathlib.Path({str(runs_dir)!r}) / {run_id!r}; d.mkdir(parents=True)\n"
        f"r = {record!r}\n"
        "(d / 'sent.jsonl').write_text(''.join("
        f"json.dumps({{**r, 'seq': n, 'ts': {T0} + n}}) + '\\n' for n in range(3)))\n"
        f"sys.exit({exit_code})"
    )
    return [sys.executable, "-c", code]


@pytest.fixture
def fake_source(monkeypatch):
    monkeypatch.setattr(cli, "_source", lambda args: FakeSource())


def measure(tmp_path, run_id, command):
    return cli.main(
        ["measure", "--backend", "custom", "--run-id", run_id, "--grace", "0",
         "--runs-dir", str(tmp_path), "--", *command]
    )  # fmt: skip


def test_measure_writes_the_run_files_and_report_repeats_them(tmp_path, fake_source, capsys):
    assert measure(tmp_path, "r1", writer_script(tmp_path, "r1")) == 0
    run_dir = tmp_path / "r1"
    figures = json.loads((run_dir / "latency.json").read_text())
    assert (figures["sent"], figures["held"], figures["loss"]) == (3, 2, 1)
    assert figures["latency"]["count"] == 3
    assert len((run_dir / "received.jsonl").read_text().splitlines()) == 3
    first = capsys.readouterr().out

    assert cli.main(["report", "r1", "--runs-dir", str(tmp_path)]) == 0
    assert capsys.readouterr().out == first


def test_an_interrupted_command_is_not_measured(tmp_path, fake_source, capsys):
    assert measure(tmp_path, "r2", writer_script(tmp_path, "r2", exit_code=130)) == 1
    assert "run it again" in capsys.readouterr().err
    assert not (tmp_path / "r2" / "latency.json").exists()


def test_a_command_that_writes_no_sent_log_is_refused(tmp_path, fake_source, capsys):
    assert measure(tmp_path, "r3", [sys.executable, "-c", "pass"]) == 1
    assert "run it again" in capsys.readouterr().err


def test_an_existing_sent_log_is_not_measured_over(tmp_path, fake_source):
    (tmp_path / "r4").mkdir()
    (tmp_path / "r4" / "sent.jsonl").write_text("")
    with pytest.raises(SystemExit):
        measure(tmp_path, "r4", [sys.executable, "-c", "pass"])


def test_now_ms_is_wall_clock_milliseconds():
    assert 10**12 < now_ms() < 10**13
