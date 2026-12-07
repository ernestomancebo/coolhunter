"""ASGI entry point: `uvicorn coolhunter_api.entrypoints.main:app --host 127.0.0.1`.

Importing this module only builds the FastAPI object: the container, the adapters and
every model are created in the lifespan, so there is no model load, network or Redis
access at import time. The module binds nothing itself; the service listens where the
server command says (settings.host defaults to 127.0.0.1, keep it there).
"""

from coolhunter_api.entrypoints.api import create_app

app = create_app()
