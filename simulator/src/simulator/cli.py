"""The `simulator` command. Run it from the repository root, where `scenarios/` is."""

import argparse
import asyncio
import math
import os
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

from contracts import SentRecord, check_acceleration_factor, sent_log_path
from simulator.encoders import Backend
from simulator.run import RunConfig, run
from simulator.scenario import Scenario, load_scenario
from simulator.transports import SendError

# The first of each protocol is its default.
VARIANTS = {"mqtt": ("qos1", "qos0"), "http": ("keepalive", "new_connection")}
MQTT_PORT = 1883
HTTP_PORTS = {"thingsboard": 8080, "custom": 8000, "tig": 8080}
NETWORK_PROFILES = get_args(SentRecord.model_fields["network_profile"].annotation)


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


def _positive(text: str) -> float:
    value = float(text)
    if not (value > 0 and math.isfinite(value)):
        raise argparse.ArgumentTypeError("must be a positive number")
    return value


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
    parser.add_argument("--rate", type=_positive, default=RunConfig.rate, help="per Station, in/s")
    parser.add_argument("--stations", type=_positive_int, default=RunConfig.stations)
    parser.add_argument("--count", type=_positive_int, default=RunConfig.count, help="per Station")
    parser.add_argument("--scenario", default="nominal", help="name in scenarios/, or a file")
    parser.add_argument("--seed", type=int, default=RunConfig.seed)
    parser.add_argument("--host", default="localhost")
    parser.add_argument("--port", type=_positive_int, help="default: the Backend's usual port")
    parser.add_argument(
        "--linger", type=float, default=RunConfig.linger_s, help="seconds to wait before exiting"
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

    port = args.port or (MQTT_PORT if args.protocol == "mqtt" else HTTP_PORTS[args.backend])
    run_id = args.run_id or (
        f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{args.backend}-{args.protocol}-{variant}"
    )
    config = RunConfig(
        backend=args.backend,
        protocol=args.protocol,
        variant=variant,
        host=args.host,
        port=port,
        rate=args.rate,
        stations=args.stations,
        count=args.count,
        seed=args.seed,
        acceleration_factor=acceleration_factor,
        network_profile=network_profile,
        linger_s=args.linger,
    )
    return Command(config, scenario, sent_log_path(run_id, args.runs_dir))


def main(argv: list[str] | None = None) -> int:
    """Exit code 0 only if every Telemetry Message was sent."""
    command = parse_args(argv)
    try:
        summary = asyncio.run(run(command.config, command.scenario, command.log_path))
    except (SendError, FileExistsError) as error:
        print(f"simulator: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(f"simulator: interrupted; sent-log: {command.log_path}", file=sys.stderr)
        return 130
    rate = "" if summary.achieved_rate is None else f", {summary.achieved_rate:.2f}/s per Station"
    print(f"{summary.sent} sent, {summary.failed} failed{rate}; sent-log: {command.log_path}")
    return 1 if summary.failed else 0
