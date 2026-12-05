import pytest

from thingsboard_backend.provision import ProvisioningError, provision

ATTRIBUTES = {"ph_warning_below": 6.5, "trend_window_minutes": 15, "acceleration_factor": 1}


def provision_into(thingsboard, stations, *, password=None):
    with thingsboard.client() as client:
        return provision(
            client,
            username=thingsboard.username,
            password=password or thingsboard.password,
            stations=stations,
            attributes=ATTRIBUTES,
        )


def stations_are_set_up(thingsboard, *names):
    assert thingsboard.tokens() == {name: name for name in names}
    assert {thingsboard.profile_of(name) for name in names} == {"Station"}
    assert {thingsboard.customer_of(name) for name in names} == {"Water quality"}


def test_each_station_gets_a_device_whose_access_token_is_its_station_id(thingsboard):
    provision_into(thingsboard, stations=3)

    stations_are_set_up(thingsboard, "st-01", "st-02", "st-03")


def test_the_starting_thresholds_are_server_attributes_of_the_stations_customer(thingsboard):
    provision_into(thingsboard, stations=1)

    assert thingsboard.customer_attributes == {"Water quality": ATTRIBUTES}


def test_the_station_profile_sends_readings_to_the_station_rule_chain(thingsboard):
    provision_into(thingsboard, stations=1)

    assert thingsboard.rule_chain_names() == {"Root Rule Chain", "Station"}
    assert thingsboard.default_rule_chain_of("Station") == "Station"
    # The rule chain keeps the Threshold Alarms.
    node_types = {node["type"] for node in thingsboard.rule_chain_nodes("Station")}
    assert "org.thingsboard.rule.engine.action.TbCreateAlarmNode" in node_types


def test_the_station_profile_has_a_slope_and_a_trend_alarm_per_parameter(thingsboard):
    provision_into(thingsboard, stations=1)

    assert thingsboard.calculated_field_names("Station") == [
        "ph slope",
        "ph trend",
        "temperature slope",
        "temperature trend",
        "turbidity slope",
        "turbidity trend",
    ]


def test_the_water_quality_dashboard_is_imported_once(thingsboard):
    provision_into(thingsboard, stations=1)
    provision_into(thingsboard, stations=1)

    assert list(thingsboard.dashboards) == ["Water quality"]
    widgets = thingsboard.dashboards["Water quality"]["configuration"]["widgets"].values()
    assert "system.alarm_widgets.alarms_table" in {w["typeFullFqn"] for w in widgets}


def test_a_calculated_field_no_longer_wanted_is_removed(thingsboard):
    provision_into(thingsboard, stations=1)
    with thingsboard.client() as client:
        login = client.post(
            "/api/auth/login",
            json={"username": thingsboard.username, "password": thingsboard.password},
        )
        client.headers["X-Authorization"] = f"Bearer {login.json()['token']}"
        profile_id = {"entityType": "DEVICE_PROFILE", "id": thingsboard.profiles["Station"]}
        client.post(
            "/api/calculatedField",
            json={"entityId": profile_id, "type": "ALARM", "name": "old rule", "configuration": {}},
        )

    provision_into(thingsboard, stations=1)

    assert "old rule" not in thingsboard.calculated_field_names("Station")
    assert len(thingsboard.calculated_field_names("Station")) == 6


def test_a_second_run_changes_no_device(thingsboard):
    provision_into(thingsboard, stations=3)
    writes = thingsboard.writes

    outcomes = provision_into(thingsboard, stations=3)

    assert outcomes == {"unchanged": 3}
    # Only the login, the Station rule chain, the dashboard and the starting thresholds are
    # written again; the calculated fields are unchanged, so they keep their rolling windows.
    assert thingsboard.writes - writes == 4
    assert len(thingsboard.profiles) == 2  # "default" and "Station"
    assert len(thingsboard.customers) == 2  # "Customer A" and "Water quality"
    assert thingsboard.rule_chain_names() == {"Root Rule Chain", "Station"}


def test_a_device_with_another_token_profile_or_customer_is_corrected(thingsboard):
    thingsboard.add_device("st-01", token="random-token")
    thingsboard.add_device("st-02", token="st-02")
    thingsboard.add_device("st-03", token="st-03", customer="Customer A")

    outcomes = provision_into(thingsboard, stations=4)

    assert outcomes == {"corrected": 3, "created": 1}
    stations_are_set_up(thingsboard, "st-01", "st-02", "st-03", "st-04")


def test_a_token_held_by_another_device_stops_the_run_with_the_reason(thingsboard):
    thingsboard.add_device("pump", token="st-02")

    with pytest.raises(ProvisioningError, match="already assigned"):
        provision_into(thingsboard, stations=3)


def test_a_wrong_password_stops_the_run_before_any_change(thingsboard):
    with pytest.raises(ProvisioningError, match="HTTP 401"):
        provision_into(thingsboard, stations=3, password="wrong")

    assert thingsboard.devices == {}
