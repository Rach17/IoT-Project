import pytest

from thingsboard_backend.provision import ProvisioningError, provision

ATTRIBUTES = {"ph_warning_below": 6.5, "acceleration_factor": 1}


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


def test_a_second_run_changes_no_device(thingsboard):
    provision_into(thingsboard, stations=3)
    writes = thingsboard.writes

    outcomes = provision_into(thingsboard, stations=3)

    assert outcomes == {"unchanged": 3}
    # Only the login and the starting thresholds are written again.
    assert thingsboard.writes - writes == 2
    assert len(thingsboard.profiles) == 2  # "default" and "Station"
    assert len(thingsboard.customers) == 2  # "Customer A" and "Water quality"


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
