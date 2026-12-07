import asyncio
from datetime import UTC, datetime

import httpx

from bench.sources import (
    ThingsBoardSource,
    parse_flux_points,
    thingsboard_subscription,
    thingsboard_updates,
)


def epoch_ms(text: str) -> int:
    return round(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp() * 1000)


def test_flux_csv_with_several_series():
    header = ",result,table,_time,_value,station_id\r\n"
    one = (
        header
        + ",_result,0,2026-12-06T10:00:00.123Z,5,st-01\r\n"
        + ",_result,0,2026-12-06T10:00:00.323Z,6,st-01\r\n"
    )
    two = header + ",_result,1,2026-12-06T10:00:00.200Z,5,st-02\r\n"
    assert parse_flux_points(one + "\r\n" + two) == {
        ("st-01", 5, epoch_ms("2026-12-06T10:00:00.123")),
        ("st-01", 6, epoch_ms("2026-12-06T10:00:00.323")),
        ("st-02", 5, epoch_ms("2026-12-06T10:00:00.200")),
    }


def test_thingsboard_update_frame():
    frame = {
        "cmdId": 1,
        "update": [
            {
                "entityId": {"entityType": "DEVICE", "id": "d1"},
                "latest": {"TIME_SERIES": {"seq": {"ts": 1796551200123, "value": "5"}}},
            },
            {"entityId": {"entityType": "DEVICE", "id": "other"}, "latest": {}},
            {"entityId": {"entityType": "DEVICE", "id": "d1"}, "latest": {}},
        ],
    }
    assert thingsboard_updates(frame, {"d1": "st-01"}) == [("st-01", 5, 1796551200123)]
    assert thingsboard_updates({"cmdId": 1, "data": {}}, {"d1": "st-01"}) == []


def test_thingsboard_subscription_uses_the_typed_command_list_of_4_x():
    # 4.3.1.9 closes the socket (1007) on the older `entityDataCmds` field.
    subscription = thingsboard_subscription("jwt", ["d1", "d2"])

    assert subscription["authCmd"] == {"cmdId": 0, "token": "jwt"}
    (command,) = subscription["cmds"]
    assert (command["type"], command["cmdId"]) == ("ENTITY_DATA", 1)
    assert command["query"]["entityFilter"]["entityList"] == ["d1", "d2"]
    assert command["latestCmd"] == {"keys": [{"type": "TIME_SERIES", "key": "seq"}]}
    assert "entityDataCmds" not in subscription


def fake_thingsboard(request: httpx.Request) -> httpx.Response:
    """The three REST calls the source makes, answered as ThingsBoard 4.3 does."""
    if request.url.path == "/api/auth/login":
        return httpx.Response(200, json={"token": "jwt", "refreshToken": "r"})
    assert request.headers["X-Authorization"] == "Bearer jwt"
    if request.url.path == "/api/tenant/devices":
        devices = [{"id": {"id": "d1"}, "name": "st-01"}, {"id": {"id": "d9"}, "name": "st-09"}]
        return httpx.Response(200, json={"data": devices, "hasNext": False})
    assert request.url.path == "/api/plugins/telemetry/DEVICE/d1/values/timeseries"
    points = [{"ts": 1796551200123, "value": "5"}, {"ts": 1796551200323, "value": "6"}]
    return httpx.Response(200, json={"seq": points})


def test_thingsboard_held_reads_every_station_s_stored_seq_back():
    transport = httpx.MockTransport(fake_thingsboard)
    source = ThingsBoardSource("thingsboard", 8080, 1, "tenant", "secret", transport=transport)
    expected = {("st-01", 5, 1796551200123), ("st-01", 6, 1796551200323)}

    assert asyncio.run(source.held(0)) == expected
    assert asyncio.run(source.held(0)) == expected  # again, with the session already logged in
