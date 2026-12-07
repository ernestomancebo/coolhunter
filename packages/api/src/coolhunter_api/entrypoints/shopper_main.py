"""ASGI entry point of the shopper: `uvicorn coolhunter_api.entrypoints.shopper_main:app`.

Importing this module only builds the FastAPI object: the container and its adapters
are created in the lifespan, and nothing reaches the network before the first request.
"""

from coolhunter_api.entrypoints.shopper_api import create_shopper_app

app = create_shopper_app()
