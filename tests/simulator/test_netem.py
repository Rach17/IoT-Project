import subprocess

import pytest

from simulator import netem
from simulator.netem import NETWORK_PROFILE_APPLIED, tc_commands


class Exec(Exception):
    """Stands for the process image being replaced."""

    def __init__(self, argv, env):
        self.argv, self.env = argv, env


@pytest.fixture
def ran(monkeypatch, tmp_path):
    """Records the commands run; `ip route` names eth1 as the interface towards the Backend."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NETWORK_PROFILE", raising=False)
    monkeypatch.delenv(NETWORK_PROFILE_APPLIED, raising=False)
    ran = []

    def run(argv, **kwargs):
        ran.append(argv)
        stdout = "default via 172.18.0.1 dev eth1 \n" if argv[0] == "ip" else ""
        return subprocess.CompletedProcess(argv, 0, stdout, "")

    def execvpe(file, argv, env):
        raise Exec(argv, env)

    monkeypatch.setattr(netem.subprocess, "run", run)
    monkeypatch.setattr(netem.os, "execvpe", execvpe)
    return ran


def started(argv):
    with pytest.raises(Exec) as process:
        netem.main(argv)
    return process.value


@pytest.mark.parametrize(
    ("profile", "arguments"),
    [
        # The rate, far above what a run needs, keeps the jitter from reordering packets.
        ("4g", ["delay", "50ms", "10ms", "loss", "random", "0.5%", "rate", "1gbit"]),
        ("degraded", ["delay", "200ms", "loss", "random", "5%"]),
    ],
)
def test_each_network_profile_delays_and_drops_what_leaves_the_interface(profile, arguments):
    assert tc_commands(profile, "eth0") == [
        ["tc", "qdisc", "replace", "dev", "eth0", "root", "netem", *arguments]
    ]


def test_the_ideal_profile_leaves_the_interface_alone():
    assert tc_commands("ideal", "eth0") == []


def test_the_entrypoint_applies_the_profile_to_the_default_route_then_starts_the_simulator(
    ran, monkeypatch
):
    monkeypatch.setenv("NETWORK_PROFILE", "4g")

    process = started(["--backend", "custom", "--protocol", "mqtt"])

    assert tc_commands("4g", "eth1") == [argv for argv in ran if argv[0] == "tc"]
    assert process.argv == ["simulator", "--backend", "custom", "--protocol", "mqtt"]
    assert process.env[NETWORK_PROFILE_APPLIED] == "4g"


def test_another_command_is_started_as_given_for_checking_the_emulation(ran):
    process = started(["ping", "-c", "3", "mosquitto"])

    assert process.argv == ["ping", "-c", "3", "mosquitto"]


def test_by_default_nothing_is_emulated(ran):
    process = started([])

    assert [argv for argv in ran if argv[0] == "tc"] == []
    assert process.argv == ["simulator"]
    assert process.env[NETWORK_PROFILE_APPLIED] == "ideal"


def test_an_unknown_profile_starts_nothing(ran, monkeypatch):
    monkeypatch.setenv("NETWORK_PROFILE", "5g")

    assert netem.main(["--help"]) == 2
    assert ran == []


def test_if_tc_fails_the_simulator_does_not_start_under_the_wrong_conditions(
    ran, monkeypatch, capsys
):
    monkeypatch.setenv("NETWORK_PROFILE", "degraded")

    def run(argv, **kwargs):
        if argv[0] == "tc":
            raise subprocess.CalledProcessError(2, argv, "", "Operation not permitted")
        return subprocess.CompletedProcess(argv, 0, "default via 10.0.0.1 dev eth0", "")

    monkeypatch.setattr(netem.subprocess, "run", run)

    assert netem.main([]) == 1
    assert "Operation not permitted" in capsys.readouterr().err


def test_root_hands_over_to_the_owner_of_the_runs_folder(ran, monkeypatch, tmp_path):
    (tmp_path / "runs").mkdir()
    owner = (tmp_path / "runs").stat()
    if owner.st_uid == 0:
        pytest.skip("the test folder belongs to root")
    became = []
    monkeypatch.setattr(netem.os, "getuid", lambda: 0)
    monkeypatch.setattr(netem.os, "setgroups", lambda groups: became.append(("groups", groups)))
    monkeypatch.setattr(netem.os, "setgid", lambda gid: became.append(("gid", gid)))
    monkeypatch.setattr(netem.os, "setuid", lambda uid: became.append(("uid", uid)))

    started([])

    assert became == [("groups", []), ("gid", owner.st_gid), ("uid", owner.st_uid)]
