"""Set up ThingsBoard for the Stations: one device each, and the starting thresholds.

Every Station device has the Station device profile and belongs to the Water quality Customer,
whose server attributes hold the thresholds, so that the Alarm rules read them as dynamic values
and a change at runtime is one edit. Not the tenant's attributes: ThingsBoard lets a tenant
administrator read those, but not write them.

Safe to run again: it creates what is missing, corrects what differs, and writes the starting
thresholds over any change made at runtime.
"""

import argparse
import os
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

import httpx

from contracts import Parameter, Thresholds, check_acceleration_factor, load_thresholds

PROFILE_NAME = "Station"
CUSTOMER_TITLE = "Water quality"


class ProvisioningError(Exception):
    """ThingsBoard refused a call; the message says which, and why."""


def station_ids(stations: int) -> list[str]:
    """The ids the simulator gives its Stations."""
    return [f"st-{number:02d}" for number in range(1, stations + 1)]


def threshold_attributes(thresholds: Thresholds, *, acceleration_factor: float) -> dict[str, float]:
    """The server attributes that the Alarm rules read, one number each.

    ThingsBoard's rules take each dynamic value from one attribute, so the bands are flattened:
    `ph_warning_below`, `ph_warning_above`, ... A threshold the file leaves out has no attribute.
    """
    attributes: dict[str, float] = {}
    for parameter in Parameter:
        of = thresholds.of(parameter)
        for severity, band in (("warning", of.warning), ("critical", of.critical)):
            for side in ("below", "above"):
                value = getattr(band, side)
                if value is not None:
                    attributes[f"{parameter}_{severity}_{side}"] = value
        attributes[f"{parameter}_trend_per_hour"] = of.trend_per_hour
    attributes["trend_window_minutes"] = thresholds.trend_window_minutes
    attributes["acceleration_factor"] = acceleration_factor
    return attributes


def _checked(response: httpx.Response) -> httpx.Response:
    if response.is_error:
        try:
            reason = response.json().get("message", response.text)
        except ValueError:
            reason = response.text
        request = response.request
        raise ProvisioningError(
            f"{request.method} {request.url.path}: HTTP {response.status_code}: {reason}"
        )
    return response


def _profile_id(client: httpx.Client) -> dict:
    """The Station device profile, created on the first run. The Alarm rules go on it (#10)."""
    found = _checked(
        client.get(
            "/api/deviceProfiles",
            params={"pageSize": 100, "page": 0, "textSearch": PROFILE_NAME},
        )
    ).json()["data"]
    for profile in found:
        if profile["name"] == PROFILE_NAME:
            return profile["id"]
    created = client.post(
        "/api/deviceProfile",
        json={
            "name": PROFILE_NAME,
            "description": "A water-quality Station; its access token is its station id.",
            "type": "DEFAULT",
            "transportType": "DEFAULT",
            "provisionType": "DISABLED",
            "profileData": {
                "configuration": {"type": "DEFAULT"},
                "transportConfiguration": {"type": "DEFAULT"},
                "provisionConfiguration": {"type": "DISABLED"},
            },
        },
    )
    return _checked(created).json()["id"]


def _customer_id(client: httpx.Client) -> dict:
    """The Customer that holds the Stations and the thresholds, created on the first run."""
    response = client.get("/api/tenant/customers", params={"customerTitle": CUSTOMER_TITLE})
    if response.status_code == 404:
        response = client.post("/api/customer", json={"title": CUSTOMER_TITLE})
    return _checked(response).json()["id"]


def _assign(client: httpx.Client, device: dict, customer_id: dict) -> None:
    _checked(client.post(f"/api/customer/{customer_id['id']}/device/{device['id']['id']}"))


def _provision_station(
    client: httpx.Client, station_id: str, profile_id: dict, customer_id: dict
) -> str:
    """Make `station_id` a Station device whose access token is `station_id`; say what changed."""
    response = client.get("/api/tenant/devices", params={"deviceName": station_id})
    if response.status_code == 404:
        created = client.post(
            "/api/device-with-credentials",
            json={
                "device": {"name": station_id, "deviceProfileId": profile_id},
                "credentials": {"credentialsType": "ACCESS_TOKEN", "credentialsId": station_id},
            },
        )
        _assign(client, _checked(created).json(), customer_id)
        return "created"
    device = _checked(response).json()
    outcome = "unchanged"
    if device["deviceProfileId"]["id"] != profile_id["id"]:
        _checked(client.post("/api/device", json={**device, "deviceProfileId": profile_id}))
        outcome = "corrected"
    if device["customerId"]["id"] != customer_id["id"]:
        _assign(client, device, customer_id)
        outcome = "corrected"
    credentials = _checked(client.get(f"/api/device/{device['id']['id']}/credentials")).json()
    if (credentials["credentialsType"], credentials["credentialsId"]) != (
        "ACCESS_TOKEN",
        station_id,
    ):
        corrected = {
            **credentials,
            "credentialsType": "ACCESS_TOKEN",
            "credentialsId": station_id,
            "credentialsValue": None,
        }
        _checked(client.post("/api/device/credentials", json=corrected))
        outcome = "corrected"
    return outcome


def provision(
    client: httpx.Client,
    *,
    username: str,
    password: str,
    stations: int,
    attributes: Mapping[str, float],
) -> Counter[str]:
    """Log in as the tenant administrator and set ThingsBoard up; count the devices by outcome.

    `client` points at ThingsBoard's REST API.
    """
    login = client.post("/api/auth/login", json={"username": username, "password": password})
    client.headers["X-Authorization"] = f"Bearer {_checked(login).json()['token']}"

    profile_id, customer_id = _profile_id(client), _customer_id(client)
    outcomes = Counter(
        _provision_station(client, station_id, profile_id, customer_id)
        for station_id in station_ids(stations)
    )
    _checked(
        client.post(
            f"/api/plugins/telemetry/CUSTOMER/{customer_id['id']}/attributes/SERVER_SCOPE",
            json=dict(attributes),
        )
    )
    return outcomes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="thingsboard-provision",
        description=__doc__.splitlines()[0],
        epilog="THINGSBOARD_TENANT_USER, THINGSBOARD_TENANT_PASSWORD and ACCELERATION_FACTOR are "
        "read from the environment (uv run --env-file .env).",
    )
    parser.add_argument("--url", default="http://localhost:8080", help="ThingsBoard's REST API")
    parser.add_argument(
        "--stations",
        type=int,
        default=50,
        help="devices st-01 to st-NN (default: 50, enough for the load test)",
    )
    parser.add_argument("--thresholds", type=Path, default=Path("config/thresholds.yaml"))
    args = parser.parse_args(argv)
    if args.stations < 1:
        parser.error("--stations must be at least 1")
    try:
        acceleration_factor = float(os.environ.get("ACCELERATION_FACTOR", "1"))
        check_acceleration_factor(acceleration_factor)
    except ValueError as error:
        parser.error(f"ACCELERATION_FACTOR: {error}")
    try:
        username = os.environ["THINGSBOARD_TENANT_USER"]
        password = os.environ["THINGSBOARD_TENANT_PASSWORD"]
    except KeyError as missing:
        parser.error(f"{missing.args[0]} is not set; run with `uv run --env-file .env`")
    attributes = threshold_attributes(
        load_thresholds(args.thresholds), acceleration_factor=acceleration_factor
    )

    try:
        with httpx.Client(base_url=args.url, timeout=30) as client:
            outcomes = provision(
                client,
                username=username,
                password=password,
                stations=args.stations,
                attributes=attributes,
            )
    except (ProvisioningError, httpx.TransportError) as error:
        print(f"thingsboard-provision: {error}", file=sys.stderr)
        return 1
    devices = ", ".join(f"{count} {outcome}" for outcome, count in sorted(outcomes.items()))
    print(
        f"Station devices: {devices}; starting thresholds written to the {CUSTOMER_TITLE} "
        f"Customer (acceleration factor {acceleration_factor:g})"
    )
    return 0
