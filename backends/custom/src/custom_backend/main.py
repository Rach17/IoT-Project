"""`custom-backend`: runs the Custom Backend's web service with its MQTT subscription.

Configured from the environment: on the host run it with `uv run --env-file .env custom-backend`.
The starting thresholds are read from `config/thresholds.yaml` (or `--thresholds`) only the first
time it starts on an empty database; after that the database holds the current ones.
"""

import argparse
import logging
import os
from pathlib import Path

import uvicorn

from contracts import load_thresholds
from custom_backend.app import create_app
from custom_backend.mqtt import mqtt_source
from custom_backend.store import PostgresStore

HTTP_PORT = 8000


def database_url() -> str:
    host = os.environ.get("CUSTOM_DB_HOST", "localhost")
    port = os.environ.get("CUSTOM_DB_PORT", "5432")
    name = os.environ["CUSTOM_DB_NAME"]
    user = os.environ["CUSTOM_DB_USER"]
    password = os.environ["CUSTOM_DB_PASSWORD"]
    return f"postgresql://{user}:{password}@{host}:{port}/{name}"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="custom-backend", description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on")
    parser.add_argument("--port", type=int, default=HTTP_PORT)
    parser.add_argument("--thresholds", type=Path, default=Path("config/thresholds.yaml"))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    app = create_app(
        PostgresStore(database_url()),
        thresholds=load_thresholds(args.thresholds),
        acceleration_factor=float(os.environ.get("ACCELERATION_FACTOR", "1")),
        mqtt=mqtt_source(
            os.environ.get("MQTT_HOST", "localhost"), int(os.environ.get("MQTT_PORT", "1883"))
        ),
    )
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        # One process: the broadcast reaches the subscribers of the process that stored a message.
        workers=1,
        # A line per request would cost CPU, which is measured.
        access_log=False,
        # Above uvicorn's 5 s, so a slow Station's keep-alive connection is not closed between
        # two Telemetry Messages.
        timeout_keep_alive=75,
    )


if __name__ == "__main__":
    main()
