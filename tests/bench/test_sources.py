from datetime import UTC, datetime

from bench.sources import parse_flux_points, thingsboard_updates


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
