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
from coolhunter_api.platform.settings import Settings

app = create_shopper_app()
instrument(app, Settings())
instrument_cold_start(app, os.environ)
first_use.enable()
