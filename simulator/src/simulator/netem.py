"""Network Profiles, applied with `tc netem` to what leaves the simulator's container (ADR 0004).

`main` is the container's entrypoint: it applies `NETWORK_PROFILE`, gives up root, then starts
the simulator, or the command it is given (`ping`, for a check).
"""

import os
import subprocess
import sys
from pathlib import Path
from typing import get_args

from contracts import NetworkProfile

# netem's arguments for each Network Profile. Jitter is uniform within ± the second delay. Alone
# it would reorder packets sent close together, such as a TCP handshake's last ACK and the request
# behind it; a rate makes netem keep their order, and 1 Gbit/s is far above what a run sends.
NETEM: dict[NetworkProfile, list[str]] = {
    "ideal": [],
    "4g": ["delay", "50ms", "10ms", "loss", "random", "0.5%", "rate", "1gbit"],
    "degraded": ["delay", "200ms", "loss", "random", "5%"],
}

# Set by the entrypoint for the simulator, which refuses to log a profile that was not applied.
NETWORK_PROFILE_APPLIED = "NETWORK_PROFILE_APPLIED"


def tc_commands(profile: NetworkProfile, interface: str) -> list[list[str]]:
    """The commands that apply `profile` to the egress of `interface`."""
    if not NETEM[profile]:
        return []
    return [["tc", "qdisc", "replace", "dev", interface, "root", "netem", *NETEM[profile]]]


def default_interface() -> str:
    """The interface towards the Backend: the one the default route leaves by.

    The service is on one Compose network; on a second one, traffic there would not be emulated.
    """
    routes = subprocess.run(
        ["ip", "-o", "route", "show", "default"], capture_output=True, text=True, check=True
    ).stdout.split()
    if "dev" not in routes:
        raise RuntimeError("no default route")
    return routes[routes.index("dev") + 1]


def _drop_root() -> None:
    """Become the owner of `runs/`, so the sent-logs written to the mounted folder are the user's.

    It also drops NET_ADMIN, so nothing started afterwards can change the emulation.
    """
    runs = Path("runs")
    if os.getuid() != 0 or not runs.is_dir():
        return
    owner = runs.stat()
    if owner.st_uid == 0:
        return
    os.setgroups([])
    os.setgid(owner.st_gid)
    os.setuid(owner.st_uid)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    profile = os.environ.get("NETWORK_PROFILE", "ideal")
    if profile not in get_args(NetworkProfile):
        print(
            f"entrypoint: NETWORK_PROFILE must be one of {', '.join(get_args(NetworkProfile))}",
            file=sys.stderr,
        )
        return 2
    try:
        commands = tc_commands(profile, default_interface()) if NETEM[profile] else []
        for command in commands:
            subprocess.run(command, capture_output=True, text=True, check=True)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        detail = (getattr(error, "stderr", None) or str(error)).strip()
        print(f"entrypoint: cannot apply NETWORK_PROFILE={profile}: {detail}", file=sys.stderr)
        return 1
    emulation = " ".join(NETEM[profile]) or "nothing emulated"
    print(f"entrypoint: NETWORK_PROFILE={profile}: {emulation}", file=sys.stderr)

    _drop_root()
    # Options alone, or nothing, mean the simulator.
    if not argv or argv[0].startswith("-"):
        argv = ["simulator", *argv]
    os.execvpe(argv[0], argv, {**os.environ, NETWORK_PROFILE_APPLIED: profile})
    return 0  # Not reached.


if __name__ == "__main__":
    sys.exit(main())
