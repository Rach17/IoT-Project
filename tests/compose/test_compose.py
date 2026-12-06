"""The stack as Docker Compose resolves it. Needs the docker CLI, not running services.

Whether the containers come up healthy is checked by `docker compose up --wait`.
"""

import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def compose(*args: str) -> str:
    # What a fresh clone sees: the committed .env, without this shell's overrides.
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("COMPOSE_")
        and name not in ("ACCELERATION_FACTOR", "NETWORK_PROFILE")
    }
    result = subprocess.run(
        ["docker", "compose", *args], cwd=ROOT, env=env, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def selected_services(*profile_args: str) -> set[str]:
    return set(compose(*profile_args, "config", "--services").split())


def test_a_plain_up_starts_the_custom_backend_only():
    assert selected_services() == {"mosquitto", "custom-db", "custom"}


def test_choosing_the_tig_profile_replaces_the_default_one():
    assert selected_services("--profile", "tig") == {
        "mosquitto",
        "influxdb",
        "telegraf",
        "grafana",
    }


def test_the_thingsboard_profile_starts_thingsboard_only():
    assert selected_services("--profile", "thingsboard") == {
        "thingsboard-db",
        "thingsboard-install",
        "thingsboard",
    }


def all_services() -> dict[str, dict]:
    return json.loads(compose("--profile", "*", "config", "--format", "json"))["services"]


def test_every_image_is_pinned_to_an_exact_version():
    for name, service in all_services().items():
        if "build" in service:
            continue  # built from this repository; its Dockerfile pins its base images
        repository, _, tag = service["image"].partition(":")
        # PostgreSQL versions have two numbers; the other images have at least three.
        numbers = 2 if repository == "postgres" else 3
        pattern = rf"\d+(\.\d+){{{numbers - 1},}}(-alpine)?"
        assert re.fullmatch(pattern, tag), f"{name}: {service['image']}"


def test_every_service_but_the_one_shot_ones_has_a_healthcheck():
    unchecked = {name for name, service in all_services().items() if "healthcheck" not in service}
    assert unchecked == {"thingsboard-install", "simulator"}


def test_only_the_simulator_may_change_its_network():
    privileged = {name for name, service in all_services().items() if service.get("cap_add")}
    assert privileged == {"simulator"}
    assert all_services()["simulator"]["cap_add"] == ["NET_ADMIN"]


def test_the_simulator_gets_the_acceleration_factor_and_no_network_profile_by_default():
    environment = all_services()["simulator"]["environment"]
    assert (environment["NETWORK_PROFILE"], environment["ACCELERATION_FACTOR"]) == ("ideal", "1")


def test_ports_are_published_on_this_machine_only():
    for name, service in all_services().items():
        for port in service.get("ports", []):
            assert port.get("host_ip") == "127.0.0.1", f"{name}: {port}"


def test_the_backends_get_the_acceleration_factor():
    services = all_services()
    for name in ("thingsboard", "grafana", "custom"):
        assert services[name]["environment"]["ACCELERATION_FACTOR"] == "1", name
