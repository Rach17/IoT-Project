from contracts import routes


def test_telemetry_topic_names_the_station():
    assert routes.telemetry_topic("st-07") == "stations/st-07/telemetry"


def test_backends_subscribe_to_every_station():
    assert routes.TELEMETRY_TOPIC_FILTER == "stations/+/telemetry"


def test_http_paths():
    assert routes.CUSTOM_HTTP_PATH == "/api/telemetry"
    assert routes.TIG_HTTP_PATH == "/telemetry"
