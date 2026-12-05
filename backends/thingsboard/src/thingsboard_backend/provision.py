"""Set up ThingsBoard for the Stations: one device each, and the starting thresholds.

Every Station device has the Station device profile and belongs to the Water quality Customer,
whose server attributes hold the thresholds, so that the Alarm rules read them as dynamic values
and a change at runtime is one edit. Not the tenant's attributes: ThingsBoard lets a tenant
administrator read those, but not write them.

Safe to run again: it creates what is missing, corrects what differs, and writes the starting
thresholds over any change made at runtime.
"""

import argparse
import json
import os
import sys
from collections import Counter
from collections.abc import Mapping
from pathlib import Path

import httpx

from contracts import (
    Parameter,
    Thresholds,
    check_acceleration_factor,
    load_thresholds,
    station_ids,
)
from thingsboard_backend.trend import trend_fields

PROFILE_NAME = "Station"
CUSTOMER_TITLE = "Water quality"
# What the team exported from ThingsBoard, next to this package's sources.
EXPORTS = Path(__file__).resolve().parents[2]
RULE_CHAIN = EXPORTS / "rule-chains" / "station.json"
DASHBOARD = EXPORTS / "dashboards" / "water-quality.json"


class ProvisioningError(Exception):
    """ThingsBoard refused a call; the message says which, and why."""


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


def _named(client: httpx.Client, path: str, name: str) -> dict | None:
    """The entity listed at `path` whose name is exactly `name`, if there is one."""
    found = _checked(
        client.get(path, params={"pageSize": 100, "page": 0, "textSearch": name})
    ).json()["data"]
    return next((entity for entity in found if entity["name"] == name), None)


def _rule_chain_id(client: httpx.Client, export: Mapping) -> dict:
    """Import a rule chain exported from ThingsBoard, over the one of the same name if any."""
    chain = _named(client, "/api/ruleChains", export["ruleChain"]["name"])
    if chain is None:
        chain = _checked(client.post("/api/ruleChain", json=export["ruleChain"])).json()
    metadata = {**export["metadata"], "ruleChainId": chain["id"]}
    _checked(client.post("/api/ruleChain/metadata", json=metadata))
    return chain["id"]


def _profile_id(client: httpx.Client, rule_chain_id: dict) -> dict:
    """The Station device profile, created on the first run, whose Readings go to the Station
    rule chain."""
    profile = _named(client, "/api/deviceProfiles", PROFILE_NAME)
    if profile is None:
        profile = {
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
        }
    elif (profile.get("defaultRuleChainId") or {}).get("id") == rule_chain_id["id"]:
        return profile["id"]
    profile = {**profile, "defaultRuleChainId": rule_chain_id}
    return _checked(client.post("/api/deviceProfile", json=profile)).json()["id"]


def _without_nulls(value):
    """`value` without the null members ThingsBoard adds to what it stores."""
    if isinstance(value, dict):
        return {k: _without_nulls(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_without_nulls(v) for v in value]
    return value


def _set_calculated_fields(client: httpx.Client, profile_id: dict, fields: list[dict]) -> None:
    """Make `fields` the Station profile's calculated fields, matched by name.

    An unchanged field is left alone, so its rolling window keeps the Readings it holds.
    """
    path = f"/api/calculatedField/DEVICE_PROFILE/{profile_id['id']}"
    existing = {}
    # Listed type by type: without one, ThingsBoard 4.3.1.9 leaves out the ALARM fields.
    for kind in sorted({f["type"] for f in fields} | {"ALARM", "SCRIPT"}):
        params = {"pageSize": 100, "page": 0, "type": kind}
        for current in _checked(client.get(path, params=params)).json()["data"]:
            existing[current["name"]] = current
    for wanted in fields:
        current = existing.pop(wanted["name"], None)
        body = {**wanted, "entityId": profile_id}
        if current is not None:
            if _without_nulls(current["configuration"]) == _without_nulls(wanted["configuration"]):
                continue
            body |= {"id": current["id"], "version": current.get("version")}
        _checked(client.post("/api/calculatedField", json=body))
    for unwanted in existing.values():
        _checked(client.delete(f"/api/calculatedField/{unwanted['id']['id']}"))


def _import_dashboard(client: httpx.Client, export: Mapping) -> None:
    """Import a dashboard exported from ThingsBoard, over the one of the same title if any."""
    found = _checked(
        client.get(
            "/api/tenant/dashboards",
            params={"pageSize": 100, "page": 0, "textSearch": export["title"]},
        )
    ).json()["data"]
    body = dict(export)
    for info in found:
        if info["title"] == export["title"]:
            current = _checked(client.get(f"/api/dashboard/{info['id']['id']}")).json()
            body |= {"id": current["id"], "version": current["version"]}
            break
    _checked(client.post("/api/dashboard", json=body))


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

    rule_chain = json.loads(RULE_CHAIN.read_text(encoding="utf-8"))
    profile_id = _profile_id(client, _rule_chain_id(client, rule_chain))
    _set_calculated_fields(
        client, profile_id, trend_fields(window_minutes=attributes["trend_window_minutes"])
    )
    _import_dashboard(client, json.loads(DASHBOARD.read_text(encoding="utf-8")))
    customer_id = _customer_id(client)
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
