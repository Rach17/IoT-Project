"""The `bench` command: turn a run into End-to-end Latency and loss figures.

    bench measure --backend custom --run-id R -- simulator --backend custom \
        --protocol mqtt --run-id R

`measure` subscribes to the Backend, runs the command after `--` (which must write the sent-log of
run R), reads back what the Backend holds, and writes `received.jsonl`, `held.jsonl` and
`latency.json` next to `sent.jsonl`. `bench report R` computes the figures again from those files.
"""

import argparse
import asyncio
import contextlib
import json
import os
import sys
from pathlib import Path

import httpx
import websockets
from pydantic import ValidationError

from bench.analysis import Arrival, Key, Report, analyze
from bench.sources import CustomSource, Source, ThingsBoardSource, TigSource, now_ms
from contracts import SentRecord, sent_log_path

PORTS = {"custom": 8000, "thingsboard": 8080, "tig": 8086}
PROFILES = ("ideal", "4g", "degraded")
VARIANT_PROTOCOL = {"qos1": "mqtt", "qos0": "mqtt", "keepalive": "http", "new_connection": "http"}
GRACE_S = 3.0  # after the command ends, for the last Telemetry Messages to come through


def _source(args: argparse.Namespace) -> Source:
    port = args.port or PORTS[args.backend]
    if args.backend == "custom":
        return CustomSource(args.host, port, args.stations)
    if args.backend == "thingsboard":
        return ThingsBoardSource(
            args.host,
            port,
            args.stations,
            os.environ.get("THINGSBOARD_TENANT_USER", "tenant@thingsboard.org"),
            os.environ.get("THINGSBOARD_TENANT_PASSWORD", "tenant"),
        )
    return TigSource(
        args.host,
        port,
        os.environ.get("INFLUXDB_ORG", "water-quality"),
        os.environ.get("INFLUXDB_BUCKET", "telemetry"),
        os.environ.get("INFLUXDB_TOKEN", "local-dev-token"),
    )


def read_sent(path: Path) -> list[SentRecord]:
    with path.open(encoding="utf-8") as file:
        return [SentRecord.model_validate_json(line) for line in file if line.strip()]


def _write_lines(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def _save(run_dir: Path, arrivals: list[Arrival], held: set[Key]) -> None:
    _write_lines(
        run_dir / "received.jsonl",
        [
            {"station_id": a.station_id, "seq": a.seq, "ts": a.ts, "received_ms": a.received_ms}
            for a in arrivals
        ],
    )
    _write_lines(
        run_dir / "held.jsonl",
        [{"station_id": s, "seq": q, "ts": t} for s, q, t in sorted(held)],
    )


def _load(run_dir: Path) -> tuple[list[Arrival], set[Key]]:
    def rows(name: str) -> list[dict]:
        text = (run_dir / name).read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    arrivals = [Arrival(**row) for row in rows("received.jsonl")]
    return arrivals, {(r["station_id"], r["seq"], r["ts"]) for r in rows("held.jsonl")}


def format_report(report: Report) -> str:
    latency = report.latency

    def ms(value: float | None) -> str:
        return "-" if value is None else f"{value:.1f}"

    return "\n".join(
        [
            f"{report.backend} {report.protocol}/{report.variant}, {report.network_profile}",
            f"  sent {report.sent}, held {report.held}, loss {report.loss} "
            f"({report.loss_percent:.2f} %), seen live {latency.count}, unseen {report.unseen}",
            f"  latency ms over {latency.count}: p50 {ms(latency.p50)}  p95 {ms(latency.p95)}  "
            f"p99 {ms(latency.p99)}  max {ms(latency.max)}  mean {ms(latency.mean)}",
            f"  {report.bytes_per_message:.1f} bytes per message",
        ]
    )


def _finish(run_dir: Path, report: Report) -> None:
    (run_dir / "latency.json").write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(format_report(report))


async def measure(args: argparse.Namespace, run_dir: Path) -> int:
    source = _source(args)
    arrivals: list[Arrival] = []
    ready = asyncio.Event()
    start_ms = int(now_ms())
    listener = asyncio.create_task(source.listen(arrivals, ready))
    ready_wait = asyncio.create_task(ready.wait())
    await asyncio.wait({listener, ready_wait}, return_when=asyncio.FIRST_COMPLETED)
    if listener.done():  # it stopped before it was ready
        listener.result()
        return 1
    process = await asyncio.create_subprocess_exec(*args.command)
    try:
        code = await process.wait()
    except asyncio.CancelledError:
        process.terminate()
        await process.wait()
        raise
    await asyncio.sleep(args.grace)
    if listener.done():
        listener.result()  # the subscription broke during the run: its figures cannot be trusted
        return 1
    listener.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await listener
    sent_path = sent_log_path(args.run_id, args.runs_dir)
    if code in (130, -2, -15) or not sent_path.exists():
        print(f"bench: the run did not complete (exit {code}); run it again", file=sys.stderr)
        return 1
    held = await source.held(start_ms)
    _save(run_dir, arrivals, held)
    _finish(run_dir, analyze(read_sent(sent_path), arrivals, held))
    if code:
        print(
            f"bench: the command exited with {code}; its failed sends count as loss only if "
            "the Backend does not hold them",
            file=sys.stderr,
        )
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bench", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="action", required=True)

    measure = sub.add_parser("measure", help="subscribe, run a command, and report")
    measure.add_argument("--backend", required=True, choices=PORTS)
    measure.add_argument("--run-id", required=True, help="the one the command gives the simulator")
    measure.add_argument("--stations", type=int, default=1, help="how many Stations the run has")
    measure.add_argument("--host", default="localhost")
    measure.add_argument("--port", type=int, help="of the WebSocket, ThingsBoard or InfluxDB")
    measure.add_argument("--grace", type=float, default=GRACE_S, help="seconds after the command")
    measure.add_argument("--runs-dir", type=Path, default=Path("runs"))
    measure.add_argument("command", nargs=argparse.REMAINDER, help="after `--`")

    def conditions(command: argparse.ArgumentParser) -> None:
        command.add_argument("--runs-dir", type=Path, default=Path("runs"))
        command.add_argument(
            "--keep-backend", action="store_true", help="use the Backend that is up; stop nothing"
        )

    run = sub.add_parser("run", help="one condition end to end: Latency, loss, bytes, CPU, RAM")
    run.add_argument("--backend", required=True, choices=PORTS)
    run.add_argument("--variant", required=True, choices=sorted(VARIANT_PROTOCOL))
    run.add_argument("--profile", default="ideal", choices=PROFILES)
    run.add_argument("--stations", type=int, default=1)
    run.add_argument("--rep", type=int, default=1)
    conditions(run)

    matrix = sub.add_parser("matrix", help="the experiment matrix; runs already done are skipped")
    matrix.add_argument("--backend", action="append", choices=PORTS, help="default: all")
    matrix.add_argument("--profile", action="append", choices=PROFILES, help="default: all")
    matrix.add_argument("--reps", type=int, default=3)
    matrix.add_argument("--load", action="store_true", help="the load test (1, 10, 50 Stations)")
    conditions(matrix)

    charts = sub.add_parser("charts", help="draw SVG charts from the runs' result.json")
    charts.add_argument("--runs-dir", type=Path, default=Path("runs"))
    charts.add_argument("--out", type=Path, default=Path("results/charts"))

    report = sub.add_parser("report", help="the figures of a measured run, again")
    report.add_argument("run_id")
    report.add_argument("--runs-dir", type=Path, default=Path("runs"))
    return parser


def _experiment(args: argparse.Namespace) -> int:
    from bench import experiment
    from bench.charts import write_charts
    from bench.matrix import Condition, conditions

    try:
        if args.action == "charts":
            for path in write_charts(args.runs_dir, args.out):
                print(path)
            return 0
        if args.action == "run":
            todo = [
                Condition(
                    args.backend,
                    VARIANT_PROTOCOL[args.variant],
                    args.variant,
                    args.profile,
                    args.stations,
                    args.rep,
                )
            ]
        else:
            todo = conditions(
                tuple(args.backend or PORTS), tuple(args.profile or PROFILES), args.reps, args.load
            )
        experiment.container_runs_dir(args.runs_dir)  # before any Backend is switched
        failures = asyncio.run(
            experiment.run_matrix(todo, args.runs_dir, switch=not args.keep_backend)
        )
    except KeyboardInterrupt:
        print("bench: interrupted; run the same command to go on", file=sys.stderr)
        return 130
    except (OSError, ValueError, ValidationError, experiment.RunFailed) as error:
        print(f"bench: {error}", file=sys.stderr)
        return 1
    for condition, reason in failures:
        print(f"failed: {condition.run_id}: {reason}", file=sys.stderr)
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.action in ("run", "matrix", "charts"):
        return _experiment(args)
    run_dir = sent_log_path(args.run_id, args.runs_dir).parent
    try:
        if args.action == "report":
            arrivals, held = _load(run_dir)
            _finish(run_dir, analyze(read_sent(run_dir / "sent.jsonl"), arrivals, held))
            return 0
        if args.command[:1] == ["--"]:
            args.command = args.command[1:]
        if not args.command:
            parser.error("give the simulator's command after `--`")
        if sent_log_path(args.run_id, args.runs_dir).exists():
            parser.error(f"run {args.run_id} already has a sent-log; use another --run-id")
        return asyncio.run(measure(args, run_dir))
    except KeyboardInterrupt:
        print("bench: interrupted", file=sys.stderr)
        return 130
    except (
        OSError,
        ValueError,
        ValidationError,
        RuntimeError,
        httpx.HTTPError,
        websockets.WebSocketException,
    ) as error:
        print(f"bench: {error}", file=sys.stderr)
        return 1
