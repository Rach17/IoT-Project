"""The `simulator` command. Run it from the repository root, where `scenarios/` is."""

import argparse
import asyncio
import math
import os
import signal
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

from contracts import (
    VARIANTS,
    Backend,
    NetworkProfile,
    check_acceleration_factor,
    sent_log_path,
)
from simulator.encoders import ENCODERS
from simulator.netem import NETWORK_PROFILE_APPLIED
from simulator.run import RunConfig, Summary, run
from simulator.scenario import Scenario, load_scenario
from simulator.transports import SendError

MQTT_PORT = 1883
NETWORK_PROFILES = get_args(NetworkProfile)


@dataclass(frozen=True)
class Command:
    config: RunConfig
    scenario: Scenario
    log_path: Path


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def _number(accepts: Callable[[float], bool], complaint: str) -> Callable[[str], float]:
    def number(text: str) -> float:
        value = float(text)
        if not (math.isfinite(value) and accepts(value)):
            raise argparse.ArgumentTypeError(complaint)
        return value

    return number


_positive = _number(lambda value: value > 0, "must be a positive number")
_not_negative = _number(lambda value: value >= 0, "must be zero or more")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="simulator",
        description="Send simulated Telemetry Messages to a Backend.",
        epilog="ACCELERATION_FACTOR and NETWORK_PROFILE are read from the environment.",
    )
    parser.add_argument("--backend", required=True, choices=get_args(Backend))
    parser.add_argument("--protocol", required=True, choices=VARIANTS)
    parser.add_argument(
        "--variant",
        choices=[variant for variants in VARIANTS.values() for variant in variants],
        help="default: qos1 for MQTT, keepalive for HTTP",
    )
    parser.add_argument(
        "--rate",
        type=_positive,
        default=RunConfig.rate,
        help="Telemetry Messages per second and Station",
    )
    parser.add_argument("--stations", type=_positive_int, default=RunConfig.stations)
    parser.add_argument(
        "--first-station",
        type=_positive_int,
        default=RunConfig.first_station,
        help="number of the first Station: 3 gives st-03, st-04, ...",
    )
    parser.add_argument("--count", type=_positive_int, default=RunConfig.count, help="per Station")
    parser.add_argument("--scenario", default="nominal", help="name in scenarios/, or a file")
    parser.add_argument("--seed", type=int, default=RunConfig.seed)
    parser.add_argument(
        "--host",
        help="default: localhost; in the container, required: the Backend's service name",
    )
    parser.add_argument("--port", type=_positive_int, help="default: the Backend's usual port")
    parser.add_argument(
        "--linger",
        type=_not_negative,
        default=RunConfig.linger_s,
        help="seconds to wait before exiting",
    )
    parser.add_argument("--run-id", help="default: the start time and the Pipeline")
    parser.add_argument("--runs-dir", type=Path, default=Path("runs"))
    return parser


def parse_args(argv: list[str] | None = None) -> Command:
    parser = _parser()
    args = parser.parse_args(argv)

    variant = args.variant or VARIANTS[args.protocol][0]
    if variant not in VARIANTS[args.protocol]:
        parser.error(f"--variant {variant} does not belong to {args.protocol}")

    network_profile = os.environ.get("NETWORK_PROFILE", "ideal")
    if network_profile not in NETWORK_PROFILES:
        parser.error(f"NETWORK_PROFILE must be one of {', '.join(NETWORK_PROFILES)}")
    # The sent-log records the profile, so it must not name one that was never applied (ADR 0004).
    # Only the container's entrypoint applies it, and it says so in the environment.
    applied = os.environ.get(NETWORK_PROFILE_APPLIED)
    if applied is None and network_profile != "ideal":
        parser.error(
            f"NETWORK_PROFILE={network_profile} needs the containerised simulator: "
            "on the host nothing is emulated"
        )
    if applied is not None and applied != network_profile:
        parser.error(f"NETWORK_PROFILE={network_profile}, but the container applied {applied}")
    # In the container, localhost is the container itself.
    if applied is not None and args.host is None:
        parser.error("in the container, --host must name the Backend's service, e.g. mosquitto")
    try:
        acceleration_factor = float(os.environ.get("ACCELERATION_FACTOR", "1"))
        check_acceleration_factor(acceleration_factor)
    except ValueError as error:
        parser.error(f"ACCELERATION_FACTOR: {error}")

    path = Path(args.scenario)
    if path.suffix not in (".yaml", ".yml"):
        path = Path("scenarios") / f"{args.scenario}.yaml"
    try:
        scenario = load_scenario(path)
    except (OSError, ValueError) as error:
        parser.error(f"--scenario: {error}")

    port = args.port or (MQTT_PORT if args.protocol == "mqtt" else ENCODERS[args.backend].http_port)
    run_id = args.run_id or (
        f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{args.backend}-{args.protocol}-{variant}"
    )
    config = RunConfig(
        backend=args.backend,
        protocol=args.protocol,
        variant=variant,
        host=args.host or "localhost",
        port=port,
        rate=args.rate,
        stations=args.stations,
        first_station=args.first_station,
        count=args.count,
        seed=args.seed,
        acceleration_factor=acceleration_factor,
        network_profile=network_profile,
        linger_s=args.linger,
    )
    return Command(config, scenario, sent_log_path(run_id, args.runs_dir))


async def _run_until_stopped(command: Command) -> Summary:
    """SIGTERM (`docker stop`) and SIGHUP (a closed terminal) interrupt like Ctrl-C, so that
    sends under way are logged. Nothing can be done about SIGKILL.
    """
    task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    # Signal handlers can only be set from the main thread.
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGTERM, signal.SIGHUP):
            # `nohup` ignores SIGHUP to keep a run alive: leave it that way.
            if signal.getsignal(signum) != signal.SIG_IGN:
                loop.add_signal_handler(signum, task.cancel)
    return await run(command.config, command.scenario, command.log_path)


def main(argv: list[str] | None = None) -> int:
    """Exit code 0 only if every Telemetry Message was sent."""
    command = parse_args(argv)
    try:
        summary = asyncio.run(_run_until_stopped(command))
    except (SendError, FileExistsError) as error:
        print(f"simulator: {error}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, asyncio.CancelledError):
        print(f"simulator: interrupted; sent-log: {command.log_path}", file=sys.stderr)
        return 130
    rate = "" if summary.achieved_rate is None else f", {summary.achieved_rate:.2f}/s per Station"
    counts = f"{summary.attempted} attempted, {summary.failed} failed"
    print(f"{counts}{rate}; sent-log: {command.log_path}")
    return 1 if summary.failed else 0
