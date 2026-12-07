"""Run a condition end to end, or the whole matrix, with its cost measured (ADR 0002, 0005).

One condition is: the Backend up, the containerised simulator under the Network Profile, a
tcpdump sidecar in the simulator's network namespace (bytes on the wire), `docker stats` on the
Backend's containers (CPU and RAM), and `bench measure` around it all (Latency and loss). The
outcome is `runs/<run id>/result.json`; `bench charts` draws from those files.

Everything runs from the repository root, where `docker-compose.yml` is.
"""

import asyncio
import contextlib
import sys
from pathlib import Path

from pydantic import BaseModel

from bench import cli
from bench.analysis import Report
from bench.matrix import Condition
from bench.pcap import Wire, read_wire
from bench.resources import Resources, Sample, sample_stats, summarize
from contracts import sent_log_path

SNIFFER_IMAGE = "nicolaka/netshoot:v0.17"  # pinned, like every image (docker-compose.yml)
COUNT = 300
RATE = 5.0
RESULT = "result.json"


class Result(BaseModel):
    """Everything one run produced; `bench charts` reads only these."""

    backend: str
    protocol: str
    variant: str
    network_profile: str
    stations: int
    rep: int
    rate: float
    report: Report
    wire: Wire
    bytes_on_wire_per_message: float
    resources: Resources


class RunFailed(RuntimeError):
    pass


async def docker(*args: str, check: bool = True) -> str:
    process = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    out, err = await process.communicate()
    if check and process.returncode:
        raise RunFailed(f"{' '.join(args)}: {err.decode().strip() or out.decode().strip()}")
    return out.decode()


async def switch_backend(backend: str, stations: int) -> None:
    """Only this Backend up, healthy, and for ThingsBoard provisioned for `stations`."""
    await docker("docker", "compose", "--profile", "*", "down")
    await docker("docker", "compose", "--profile", backend, "up", "-d", "--wait", "--build")
    if backend == "thingsboard":
        await docker(
            "uv", "run", "--env-file", ".env", "thingsboard-provision", "--stations", str(stations)
        )


async def backend_containers(backend: str) -> list[str]:
    out = await docker("docker", "compose", "--profile", backend, "ps", "-q")
    ids = out.split()
    if not ids:
        raise RunFailed(f"the {backend} Backend is not up")
    return ids


# docker-compose.yml mounts ./runs on /app/runs, and /app is the simulator container's working
# directory: the container can write only under ./runs.
RUNS_MOUNT = Path("runs")


def container_runs_dir(runs_dir: Path) -> str:
    """`runs_dir` as the simulator's container sees it; ValueError if the container cannot reach
    it. Like the rest of the bench, this expects to run from the repository root."""
    try:
        inside = runs_dir.resolve().relative_to(RUNS_MOUNT.resolve())
    except ValueError:
        raise ValueError(
            f"--runs-dir {runs_dir}: the simulator's container writes only under ./{RUNS_MOUNT}"
        ) from None
    return (RUNS_MOUNT / inside).as_posix()


def simulator_command(condition: Condition, name: str, runs_dir: Path = RUNS_MOUNT) -> list[str]:
    return [
        *("docker", "compose", "run", "--rm", "--name", name),
        *("-e", f"NETWORK_PROFILE={condition.profile}"),
        "simulator",
        *("--backend", condition.backend),
        *("--protocol", condition.protocol),
        *("--variant", condition.variant),
        *("--host", condition.service),
        *("--stations", str(condition.stations)),
        *("--count", str(COUNT)),
        *("--rate", str(RATE)),
        *("--run-id", condition.run_id),
        *("--runs-dir", container_runs_dir(runs_dir)),
    ]


async def _capture(condition: Condition, simulator: str, sniffer: str) -> None:
    """Start the sniffer the moment the simulator's container exists, inside its namespace."""
    while (
        await docker("docker", "inspect", "-f", "{{.State.Running}}", simulator, check=False)
    ).strip() != "true":
        await asyncio.sleep(0.05)
    await docker(
        *("docker", "run", "-d", "--name", sniffer),
        *("--network", f"container:{simulator}"),
        *("--cap-add", "NET_RAW", "--cap-add", "NET_ADMIN"),
        SNIFFER_IMAGE,
        *("tcpdump", "-i", "eth0", "-U", "-Z", "root", "-w", "/wire.pcap"),
        f"tcp port {condition.server_port}",
    )


async def _collect_pcap(sniffer: str, destination: Path) -> None:
    await docker("docker", "stop", "-t", "10", sniffer, check=False)
    try:
        await docker("docker", "cp", f"{sniffer}:/wire.pcap", str(destination))
    finally:
        await docker("docker", "rm", "-f", sniffer, check=False)


async def run_condition(condition: Condition, runs_dir: Path = Path("runs")) -> Result:
    """Run one condition and write `result.json`. The Backend must be up."""
    run_dir = runs_dir / condition.run_id
    if (run_dir / RESULT).exists():
        raise RunFailed(f"{condition.run_id} is already done")
    if run_dir.exists():  # an earlier attempt that did not finish: keep it aside
        aside = 1
        while (runs_dir / f"{condition.run_id}.incomplete-{aside}").exists():
            aside += 1
        run_dir.rename(runs_dir / f"{condition.run_id}.incomplete-{aside}")

    simulator, sniffer = f"sim-{condition.run_id}", f"cap-{condition.run_id}"
    samples: list[Sample] = []
    first_sample = asyncio.Event()
    sampler = asyncio.create_task(
        sample_stats(await backend_containers(condition.backend), samples, first_sample)
    )
    await asyncio.wait_for(first_sample.wait(), 30)
    capture = asyncio.create_task(_capture(condition, simulator, sniffer))
    try:
        args = cli._parser().parse_args(
            [
                *("measure", "--backend", condition.backend, "--run-id", condition.run_id),
                *("--stations", str(condition.stations), "--runs-dir", str(runs_dir)),
                "--",
                *simulator_command(condition, simulator, runs_dir),
            ]
        )
        args.command = args.command[1:]
        code = await cli.measure(args, run_dir)
        if not capture.done():
            raise RunFailed("the simulator ended before the sniffer could start")
        capture.result()  # raises if the sniffer did not start
    finally:
        sampler_died = sampler.done() and not sampler.cancelled()
        sampler.cancel()
        with contextlib.suppress(asyncio.CancelledError, RuntimeError):
            await sampler
        await docker("docker", "rm", "-f", simulator, check=False)  # left by an interrupt
        with contextlib.suppress(asyncio.CancelledError):
            capture.cancel()
            await capture
        if run_dir.exists():
            await _collect_pcap(sniffer, run_dir / "wire.pcap")
        else:
            await docker("docker", "rm", "-f", sniffer, check=False)
    if sampler_died:
        raise RunFailed(f"{condition.run_id}: docker stats stopped during the run")
    if code:
        raise RunFailed(f"{condition.run_id}: bench measure failed (exit {code})")

    report = Report.model_validate_json((run_dir / "latency.json").read_text(encoding="utf-8"))
    stamps = [record.ts for record in cli.read_sent(sent_log_path(condition.run_id, runs_dir))]
    wire = read_wire(run_dir / "wire.pcap", condition.server_port)
    result = Result(
        backend=condition.backend,
        protocol=condition.protocol,
        variant=condition.variant,
        network_profile=condition.profile,
        stations=condition.stations,
        rep=condition.rep,
        rate=RATE,
        report=report,
        wire=wire,
        bytes_on_wire_per_message=wire.total_bytes / report.sent,
        # From the first send to the end of the grace period the measurement waits for.
        resources=summarize(samples, min(stamps), max(stamps) + 3000),
    )
    (run_dir / RESULT).write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return result


def format_result(result: Result) -> str:
    resources = result.resources
    wire = result.wire
    return (
        f"  wire {result.bytes_on_wire_per_message:.0f} bytes per message "
        f"({wire.uplink_bytes} up, {wire.downlink_bytes} down)\n"
        f"  backend CPU {resources.cpu_percent_mean:.1f} % of a core, "
        f"RAM {resources.memory_mib_mean:.0f} MiB (peak {resources.memory_mib_peak:.0f})"
    )


async def run_matrix(
    todo: list[Condition], runs_dir: Path, *, switch: bool = True
) -> list[tuple[Condition, str]]:
    """Run each condition not yet done; a failed one is reported at the end, not retried."""
    failures: list[tuple[Condition, str]] = []
    pending = [c for c in todo if not (runs_dir / c.run_id / RESULT).exists()]
    print(f"{len(pending)} of {len(todo)} runs to do", flush=True)
    if pending:
        await docker("docker", "compose", "build", "simulator")
    current: str | None = None
    for number, condition in enumerate(pending, 1):
        print(f"[{number}/{len(pending)}] {condition.run_id}", flush=True)
        try:
            if switch and condition.backend != current:
                await switch_backend(condition.backend, max(c.stations for c in pending))
            current = condition.backend
            result = await run_condition(condition, runs_dir)
            print(format_result(result), flush=True)
        except (RunFailed, ValueError, OSError, TimeoutError) as error:
            print(f"bench: {condition.run_id} failed: {error}", file=sys.stderr, flush=True)
            failures.append((condition, str(error)))
    return failures
