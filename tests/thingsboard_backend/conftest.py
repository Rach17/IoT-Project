"""An in-memory ThingsBoard that answers the REST calls provisioning makes, as 4.3.1.9 does.

Each shape and error here was checked against a live tb-node 4.3.1.9 logged in as the tenant
administrator, including the refusal to write the tenant's own attributes.
"""

import json
import re
import uuid
from dataclasses import dataclass, field

import httpx
import pytest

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
            data = [
                {"id": {"entityType": "DEVICE_PROFILE", "id": i}, "name": n}
                for n, i in self.profiles.items()
                if search in n.lower()
            ]
            return httpx.Response(200, json={"data": data, "hasNext": False})
        if (method, path) == ("POST", "/api/deviceProfile"):
            if body["name"] in self.profiles:
                return httpx.Response(400, json={"message": "Device profile already exists"})
            self.profiles[body["name"]] = str(uuid.uuid4())
            profile_id = {"entityType": "DEVICE_PROFILE", "id": self.profiles[body["name"]]}
            return httpx.Response(200, json={**body, "id": profile_id})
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
