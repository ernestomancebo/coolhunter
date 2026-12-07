"""The FastAPI app: POST /v1/match and GET /healthz.

Errors leave as `application/problem+json` with an empty `detail`: details may carry
descriptions or URLs. The graph is built once at startup from the container's use cases.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.types import Scope

from coolhunter_api.application.chat_tools import ChatTools
from coolhunter_api.container import ApplicationContainer
from coolhunter_api.entrypoints.graph import build_graph
from coolhunter_api.entrypoints.guard import BodyGuard, TunnelGuard, problem
from coolhunter_api.entrypoints.keiki_route import register_keiki_route
from coolhunter_api.entrypoints.keiki_turn import ChatWiring, TurnProcessor
from coolhunter_api.entrypoints.lifespan import shutdown, startup
from coolhunter_api.entrypoints.page import page_response
from coolhunter_api.entrypoints.pipeline import analyse_photo, match_photo
from coolhunter_api.entrypoints.schemas import MatchResponse
from coolhunter_api.entrypoints.uploads import read_photo
from coolhunter_api.platform.errors import AppError
from coolhunter_api.platform.logging import configure_logging
from coolhunter_api.platform.settings import Settings, is_loopback_url

_HTTP_SLUGS = {
    400: ("invalid-request", "Invalid request"),
    404: ("not-found", "Not found"),
    405: ("method-not-allowed", "Method not allowed"),
}


async def _app_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, AppError)
    return problem(error.slug, error.title, error.status)


async def _invalid_request(request: Request, error: Exception) -> JSONResponse:
    return problem("invalid-request", "Invalid request", 422)


async def _http_error(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, HTTPException)
    slug, title = _HTTP_SLUGS.get(error.status_code, ("http-error", "HTTP error"))
    return problem(slug, title, error.status_code, error.headers)


def _max_body(scope: Scope) -> int:
    settings = getattr(scope["app"].state, "settings", None)
    return settings.upload_max_bytes if settings else Settings().upload_max_bytes


async def _check_boot_dependencies(container: ApplicationContainer) -> None:
    """Fail at boot, not on the first photo, when a real dependency is missing.

    A check runs only against the real adapter: when a test (or a caller) overrides the
    finder or the Redis client provider, that stand-in is not ours to verify, so its
    check is skipped. Production never overrides them, so nothing is weakened there.
    """
    settings = container.platform.settings()
    adapters = container.adapters
    if not adapters.finder.overridden:
        # ultralytics downloads a missing known weight (the person default) silently.
        for label, path in (
            ("segmenter", settings.segmenter_weights),
            ("person", settings.person_weights),
        ):
            if not path.is_file():
                raise RuntimeError(f"{label} weights not found: {path}")
    if not adapters.redis_client.overridden:
        try:
            await adapters.redis_client().ping()
        except Exception:  # noqa: BLE001 - the URL may carry a password: say nothing of the cause
            raise RuntimeError("cannot reach Redis") from None


def _check_person_crops_stay_local(settings: Settings) -> None:
    """A person crop shows a face and the street: only a describer on this machine gets one (ADR 0006)."""
    if settings.person_describer_enabled and not is_loopback_url(settings.vlm_base_url):
        # the URL may carry a key or a private host: it is not repeated
        raise RuntimeError(
            "person describer enabled but the VLM base URL is not loopback "
            "(127.0.0.1, localhost or ::1): person crops must stay on this machine"
        )


def _check_chat_key(settings: Settings) -> None:
    """A chat model off this machine needs a key; a loopback one (Ollama) may go without."""
    if not settings.chat_enabled or is_loopback_url(settings.chat_base_url):
        return
    key = settings.chat_api_key
    if key is None or not key.get_secret_value():
        raise RuntimeError("chat api key missing")


def _chat_wiring(container: ApplicationContainer, graph: object) -> ChatWiring:
    """The conversation store, the agent and a fresh ChatTools per turn.

    ChatTools keeps its default of 2 correction searches per turn.
    The tools search with the container's SearchListings, built with the quota store,
    clock and monthly cap, so a correction's shorter-query retry is counted too.
    """
    settings = container.platform.settings()
    store = container.adapters.conversation_store()
    quota = container.adapters.quota_store()
    clock = container.platform.clock()

    def tools(conversation_key: str) -> ChatTools:
        return ChatTools(
            store,
            conversation_key,
            container.search_listings(),
            quota,
            clock,
            settings.monthly_search_cap,
        )

    return ChatWiring(
        store=store,
        agent=container.adapters.chat_agent(),
        tools=tools,
        analyse=lambda photo: analyse_photo(graph, photo),
        clock=clock,
    )


async def _stop_tasks(app: FastAPI) -> None:
    tasks = list(getattr(app.state, "keiki_tasks", ()))
    for task in tasks:
        task.cancel()
    if tasks:
        with suppress(Exception):
            async with asyncio.timeout(1):
                await asyncio.gather(*tasks, return_exceptions=True)


def create_app(container: ApplicationContainer | None = None) -> FastAPI:
    """Build the app. Without a container each lifespan builds a fresh one."""

    keiki_enabled = (
        container.platform.settings() if container else Settings()
    ).keiki_enabled

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        own = container if container is not None else ApplicationContainer()
        configure_logging(own.platform.settings().log_level)
        app.state.keiki_tasks = set()
        await startup(own)
        try:
            _check_person_crops_stay_local(own.platform.settings())
            _check_chat_key(own.platform.settings())
            # Fail at boot, not on the first request, when the SerpAPI key is missing.
            own.adapters.shopping_search()
            await _check_boot_dependencies(own)
            settings = own.platform.settings()
            app.state.container = own
            app.state.settings = settings
            app.state.graph = build_graph(
                own.find_garments(),
                own.describe_garment(),
                own.search_listings(),
                own.refine_listings(),
                own.search_budget(),
                own.versions(),
                settings.max_concurrency,
                max_garments=settings.max_garments_per_photo,
                describe_people=(
                    own.describe_people() if settings.person_describer_enabled else None
                ),
            )
            if settings.keiki_enabled or keiki_enabled:
                secret = settings.keiki_signing_secret
                if secret is None or not secret.get_secret_value():
                    raise RuntimeError("keiki signing secret missing")
                app.state.keiki_secret = secret.get_secret_value()
                graph = app.state.graph
                app.state.keiki_processor = TurnProcessor(
                    own.adapters.keiki_client(),
                    lambda photo: match_photo(graph, photo),
                    own.adapters.redis_client(),
                    settings,
                    chat=_chat_wiring(own, graph) if settings.chat_enabled else None,
                )
        except BaseException:
            with suppress(Exception):
                await shutdown(own)
            raise
        try:
            yield
        finally:
            await _stop_tasks(app)
            await shutdown(own)

    app = FastAPI(
        title="coolhunter-vision",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_middleware(BodyGuard, max_body=_max_body)
    app.add_middleware(TunnelGuard)
    if keiki_enabled:
        register_keiki_route(app)

    @app.get("/", include_in_schema=False)
    async def page():
        return page_response()

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/v1/match", response_model=MatchResponse, response_model_by_alias=True)
    async def match(request: Request):
        settings = request.app.state.settings
        form = await request.form(max_files=1, max_fields=4)
        photo = form.get("photo")
        if not isinstance(photo, UploadFile):
            return problem("invalid-request", "Invalid request", 422)
        upload = await read_photo(
            photo, settings.upload_max_bytes, settings.upload_max_pixels
        )
        return await match_photo(request.app.state.graph, upload)

    return app
