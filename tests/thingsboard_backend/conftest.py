"""An in-memory ThingsBoard that answers the REST calls provisioning makes, as 4.3.1.9 does.

Each shape and error here was checked against a live tb-node 4.3.1.9 logged in as the tenant
administrator, including the refusal to write the tenant's own attributes.
"""

import json
import os
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest

from thingsboard_backend import provision as provisioning

ROOT = Path(__file__).resolve().parents[2]

TENANT_ID = str(uuid.uuid4())
# What ThingsBoard puts in `customerId` for a device that no Customer holds.
NO_CUSTOMER = "13814000-1dd2-11b2-8080-808080808080"


@dataclass
class Device:
    id: str
    name: str
    profile_id: str
    token: str
    customer_id: str = NO_CUSTOMER


@dataclass
class FakeThingsBoard:
    username = "tenant@thingsboard.org"
    password = "tenant"

    profiles: dict[str, str] = field(default_factory=lambda: {"default": str(uuid.uuid4())})
    customers: dict[str, str] = field(default_factory=lambda: {"Customer A": str(uuid.uuid4())})
    devices: dict[str, Device] = field(default_factory=dict)
    # Server attributes by Customer title.
    customer_attributes: dict[str, dict[str, float]] = field(default_factory=dict)
    # Rule chains by name: their id and their nodes.
    rule_chains: dict[str, dict] = field(
        default_factory=lambda: {"Root Rule Chain": {"id": str(uuid.uuid4()), "nodes": []}}
    )
    # The default rule chain's id by profile name; a profile not listed uses the root chain.
    profile_rule_chains: dict[str, str] = field(default_factory=dict)
    # Calculated fields by id, as they were posted.
    calculated_fields: dict[str, dict] = field(default_factory=dict)
    # Dashboards by title, as stored, with their id and version.
    dashboards: dict[str, dict] = field(default_factory=dict)
    writes: int = 0

    def add_device(
        self, name: str, *, token: str, profile: str = "default", customer: str | None = None
    ) -> None:
        device = Device(str(uuid.uuid4()), name, self.profiles[profile], token)
        if customer is not None:
            device.customer_id = self.customers[customer]
        self.devices[device.id] = device

    def tokens(self) -> dict[str, str]:
        return {d.name: d.token for d in self.devices.values()}

    def profile_of(self, name: str) -> str:
        device = self._named(name)
        return next(p for p, i in self.profiles.items() if i == device.profile_id)

    def customer_of(self, name: str) -> str | None:
        device = self._named(name)
        return next((t for t, i in self.customers.items() if i == device.customer_id), None)

    def rule_chain_names(self) -> set[str]:
        return set(self.rule_chains)

    def rule_chain_nodes(self, name: str) -> list[dict]:
        return self.rule_chains[name]["nodes"]

    def default_rule_chain_of(self, profile: str) -> str:
        chain_id = self.profile_rule_chains.get(profile)
        if chain_id is None:
            return "Root Rule Chain"
        return next(n for n, c in self.rule_chains.items() if c["id"] == chain_id)

    def calculated_field_names(self, profile: str) -> list[str]:
        profile_id = self.profiles[profile]
        return sorted(
            f["name"] for f in self.calculated_fields.values() if f["entityId"]["id"] == profile_id
        )

    def _named(self, name: str) -> Device:
        return next(d for d in self.devices.values() if d.name == name)

    def client(self) -> httpx.Client:
        return httpx.Client(base_url="http://thingsboard", transport=httpx.MockTransport(self))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        body = json.loads(request.content) if request.content else None
        if method != "GET":
            self.writes += 1
        if path == "/api/auth/login":
            if body != {"username": self.username, "password": self.password}:
                return httpx.Response(401, json={"message": "Invalid username or password"})
            return httpx.Response(200, json={"token": "jwt", "refreshToken": "r"})
        if request.headers.get("X-Authorization") != "Bearer jwt":
            return httpx.Response(401, json={"message": "Authentication failed"})
        return self._authenticated(method, path, request.url.params, body)

    def _authenticated(self, method, path, params, body) -> httpx.Response:
        if (method, path) == ("GET", "/api/auth/user"):
            return httpx.Response(200, json={"tenantId": {"entityType": "TENANT", "id": TENANT_ID}})
        if (method, path) == ("GET", "/api/deviceProfiles"):
            search = params.get("textSearch", "").lower()
            data = [self._profile_json(n) for n in self.profiles if search in n.lower()]
            return httpx.Response(200, json={"data": data, "hasNext": False})
        if (method, path) == ("POST", "/api/deviceProfile"):
            name = body["name"]
            if "id" not in body:
                if name in self.profiles:
                    return httpx.Response(400, json={"message": "Device profile already exists"})
                self.profiles[name] = str(uuid.uuid4())
            if body.get("defaultRuleChainId"):
                self.profile_rule_chains[name] = body["defaultRuleChainId"]["id"]
            return httpx.Response(200, json=self._profile_json(name))
        if (method, path) == ("GET", "/api/ruleChains"):
            search = params.get("textSearch", "").lower()
            data = [
                {"id": {"entityType": "RULE_CHAIN", "id": c["id"]}, "name": n}
                for n, c in self.rule_chains.items()
                if search in n.lower()
            ]
            return httpx.Response(200, json={"data": data, "hasNext": False})
        if (method, path) == ("POST", "/api/ruleChain"):
            self.rule_chains[body["name"]] = {"id": str(uuid.uuid4()), "nodes": []}
            chain_id = {"entityType": "RULE_CHAIN", "id": self.rule_chains[body["name"]]["id"]}
            return httpx.Response(200, json={**body, "id": chain_id})
        if (method, path) == ("POST", "/api/ruleChain/metadata"):
            chain_id = body["ruleChainId"]["id"]
            chain = next(c for c in self.rule_chains.values() if c["id"] == chain_id)
            chain["nodes"] = body["nodes"]
            return httpx.Response(200, json=body)
        if method == "GET" and (
            match := re.fullmatch(r"/api/calculatedField/DEVICE_PROFILE/(.+)", path)
        ):
            # Without a type, 4.3.1.9 lists every type but ALARM, whatever its docs say.
            wanted = params.get("type")
            data = [
                f
                for f in self.calculated_fields.values()
                if f["entityId"]["id"] == match[1]
                and (f["type"] == wanted if wanted else f["type"] != "ALARM")
            ]
            return httpx.Response(200, json={"data": data, "hasNext": False})
        if (method, path) == ("POST", "/api/calculatedField"):
            field_id = body["id"]["id"] if "id" in body else str(uuid.uuid4())
            stored = {**body, "id": {"entityType": "CALCULATED_FIELD", "id": field_id}}
            # 4.3.1.9 stores the defaults of what it was not sent.
            configuration = stored["configuration"] = json.loads(json.dumps(body["configuration"]))
            if body["type"] == "ALARM":
                for flag in ("propagate", "propagateToOwner", "propagateToTenant"):
                    configuration.setdefault(flag, False)
            if "output" in configuration:
                configuration["output"]["strategy"].setdefault("ttl", 0)
            self.calculated_fields[field_id] = stored
            return httpx.Response(200, json=stored)
        if (method, path) == ("GET", "/api/tenant/dashboards"):
            search = params.get("textSearch", "").lower()
            data = [
                {"id": d["id"], "title": t, "name": t}
                for t, d in self.dashboards.items()
                if search in t.lower()
            ]
            return httpx.Response(200, json={"data": data, "hasNext": False})
        if method == "GET" and (match := re.fullmatch(r"/api/dashboard/(.+)", path)):
            return httpx.Response(
                200, json=next(d for d in self.dashboards.values() if d["id"]["id"] == match[1])
            )
        if (method, path) == ("POST", "/api/dashboard"):
            current = self.dashboards.get(body["title"])
            if current is not None and body.get("id") != current["id"]:
                return httpx.Response(400, json={"message": "fake: a duplicate dashboard"})
            if current is not None and body.get("version") != current["version"]:
                return httpx.Response(409, json={"message": "Version conflict"})
            stored = {
                **body,
                "id": body.get("id") or {"entityType": "DASHBOARD", "id": str(uuid.uuid4())},
                "version": (current["version"] + 1) if current else 1,
            }
            self.dashboards[body["title"]] = stored
            return httpx.Response(200, json=stored)
        if method == "DELETE" and (match := re.fullmatch(r"/api/calculatedField/(.+)", path)):
            del self.calculated_fields[match[1]]
            return httpx.Response(200)
        if (method, path) == ("GET", "/api/tenant/customers"):
            title = params["customerTitle"]
            if title not in self.customers:
                return httpx.Response(
                    404, json={"message": f"Customer with title [{title}] is not found"}
                )
            return httpx.Response(200, json=self._customer_json(title))
        if (method, path) == ("POST", "/api/customer"):
            self.customers[body["title"]] = str(uuid.uuid4())
            return httpx.Response(200, json=self._customer_json(body["title"]))
        if (method, path) == ("GET", "/api/tenant/devices"):
            for device in self.devices.values():
                if device.name == params["deviceName"]:
                    return httpx.Response(200, json=self._device_json(device))
            return httpx.Response(404, json={"message": "Requested item wasn't found!"})
        if (method, path) == ("POST", "/api/device-with-credentials"):
            token = body["credentials"]["credentialsId"]
            if token in self.tokens().values():
                return httpx.Response(
                    400, json={"message": "Device credentials are already assigned"}
                )
            name = body["device"]["name"]
            device = Device(str(uuid.uuid4()), name, body["device"]["deviceProfileId"]["id"], token)
            self.devices[device.id] = device
            return httpx.Response(200, json=self._device_json(device))
        if method == "POST" and path == "/api/device":
            device = self.devices[body["id"]["id"]]
            device.profile_id = body["deviceProfileId"]["id"]
            return httpx.Response(200, json=self._device_json(device))
        if method == "POST" and (match := re.fullmatch(r"/api/customer/(.+)/device/(.+)", path)):
            customer_id, device_id = match.groups()
            self.devices[device_id].customer_id = customer_id
            return httpx.Response(200, json=self._device_json(self.devices[device_id]))
        if method == "GET" and (match := re.fullmatch(r"/api/device/(.+)/credentials", path)):
            return httpx.Response(200, json=self._credentials_json(self.devices[match[1]]))
        if (method, path) == ("POST", "/api/device/credentials"):
            device = self.devices[body["deviceId"]["id"]]
            device.token = body["credentialsId"]
            return httpx.Response(200, json=self._credentials_json(device))
        if method == "POST" and path.startswith(f"/api/plugins/telemetry/TENANT/{TENANT_ID}/"):
            return httpx.Response(
                403, json={"message": "You don't have permission to perform this operation!"}
            )
        if method == "POST" and (
            match := re.fullmatch(
                r"/api/plugins/telemetry/CUSTOMER/(.+)/attributes/SERVER_SCOPE", path
            )
        ):
            title = next(t for t, i in self.customers.items() if i == match[1])
            self.customer_attributes.setdefault(title, {}).update(body)
            return httpx.Response(200)
        return httpx.Response(404, json={"message": f"no such call: {method} {path}"})

    def _profile_json(self, name: str) -> dict:
        chain_id = self.profile_rule_chains.get(name)
        return {
            "id": {"entityType": "DEVICE_PROFILE", "id": self.profiles[name]},
            "name": name,
            "defaultRuleChainId": chain_id and {"entityType": "RULE_CHAIN", "id": chain_id},
        }

    def _customer_json(self, title: str) -> dict:
        return {"id": {"entityType": "CUSTOMER", "id": self.customers[title]}, "title": title}

    @staticmethod
    def _device_json(device: Device) -> dict:
        return {
            "id": {"entityType": "DEVICE", "id": device.id},
            "name": device.name,
            "deviceProfileId": {"entityType": "DEVICE_PROFILE", "id": device.profile_id},
            "customerId": {"entityType": "CUSTOMER", "id": device.customer_id},
        }

    @staticmethod
    def _credentials_json(device: Device) -> dict:
        return {
            "id": {"id": "c-" + device.id},
            "deviceId": {"entityType": "DEVICE", "id": device.id},
            "credentialsType": "ACCESS_TOKEN",
            "credentialsId": device.token,
            "credentialsValue": None,
        }


@pytest.fixture
def thingsboard() -> FakeThingsBoard:
    return FakeThingsBoard()


# For the integration tests, which need ThingsBoard up and the tenant login from .env.
LIVE_URL = "http://localhost:8080"


@pytest.fixture(scope="module")
def tenant() -> dict[str, str]:
    try:
        return {
            "username": os.environ["THINGSBOARD_TENANT_USER"],
            "password": os.environ["THINGSBOARD_TENANT_PASSWORD"],
        }
    except KeyError as missing:
        pytest.skip(f"{missing.args[0]} is not set: run pytest with `uv run --env-file .env`")


@pytest.fixture(scope="module")
def live_thingsboard(tenant):
    """The live ThingsBoard's REST API, logged in as the tenant administrator."""
    with httpx.Client(base_url=LIVE_URL, timeout=10) as client:
        try:
            login = client.post("/api/auth/login", json=tenant)
        except httpx.TransportError:
            pytest.skip(f"ThingsBoard is not up at {LIVE_URL}")
        assert login.is_success, f"ThingsBoard refused the tenant login: {login.text}"
        client.headers["X-Authorization"] = f"Bearer {login.json()['token']}"
        yield client


@pytest.fixture(scope="module")
def provision_live(tenant):
    """Run thingsboard-provision on the live ThingsBoard with the starting thresholds."""

    def provision_live(*, stations: int, acceleration_factor: float) -> None:
        with pytest.MonkeyPatch.context() as env:
            env.setenv("ACCELERATION_FACTOR", str(acceleration_factor))
            thresholds = str(ROOT / "config" / "thresholds.yaml")
            arguments = ["--url", LIVE_URL, "--stations", str(stations)]
            assert provisioning.main([*arguments, "--thresholds", thresholds]) == 0

    return provision_live
