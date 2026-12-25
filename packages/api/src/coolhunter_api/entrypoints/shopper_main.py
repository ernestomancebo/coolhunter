"""ASGI entry point of the shopper: `uvicorn coolhunter_api.entrypoints.shopper_main:app`.

Importing this module only builds the FastAPI object: the container and its adapters
are created in the lifespan, and nothing reaches the network before the first request.
Telemetry is set up here, not in create_shopper_app, so the tests never send any.
The cold-start event (cold_start.py) and the first-use timings (platform/first_use.py)
are wired here for the same reason.
"""

import os

from coolhunter_api.entrypoints.cold_start import instrument_cold_start
from coolhunter_api.entrypoints.shopper_api import create_shopper_app
from coolhunter_api.entrypoints.telemetry import instrument
from coolhunter_api.platform import first_use
from coolhunter_api.platform.flush import install_sigterm_flush
from coolhunter_api.platform.logging import should_export_logs
from coolhunter_api.platform.settings import Settings

settings = Settings()
# the export still needs the flag and a write credential (checked in the lifespan too)
app = create_shopper_app(export_logs=True)
instrument(app, settings)
instrument_cold_start(app, os.environ)
first_use.enable()
# installed before Uvicorn's own SIGTERM handler, which restores this one once its
# graceful shutdown is done and then re-raises the signal (see platform/flush.py)
install_sigterm_flush(
    settings.logfire_flush_timeout_seconds,
    enabled=should_export_logs(settings),
)
