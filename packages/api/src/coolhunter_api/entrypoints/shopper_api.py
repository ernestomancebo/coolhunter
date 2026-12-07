"""The slim shopper app: the chat, its thread history, the purge and a health check.

    GET    /healthz                    no sign-in, no database
    POST   /v1/chat                    one turn, streamed as the AI SDK UI message stream
    GET    /v1/threads                 the user's threads, latest activity first
    POST   /v1/threads                 open a thread ({id?, title?})
    PATCH  /v1/threads/{id}            {title?, archived?}
    DELETE /v1/threads/{id}            the thread, its messages and its files in Blob
    GET    /v1/threads/{id}/messages   the history as AI SDK UIMessages
    POST   /internal/purge             the daily sweep; needs CRON_SECRET

Every /v1 call carries `Authorization: Bearer <Clerk session token>`. The token's
`sub` (the Clerk user id) is the selfie owner, and its HMAC the key every row is
stored under. A thread of another user reads as unknown (404). Errors leave as
problem+json; once a chat stream has begun, a failure is an `error` part instead.

Each request runs with its Vercel OIDC token current (x-vercel-oidc-token), so AI
Gateway and Blob authenticate as this deployment. Startup makes no network call:
the database, Clerk's JWKS and the MediaPipe models are reached on first use.
"""

import hmac
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any, Protocol

import structlog
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

from coolhunter_api.application.conversation_key import user_key
from coolhunter_api.application.ports import (
    Clock,
    ConversationBlobs,
    Thread,
    ThreadTitle,
)
from coolhunter_api.container import ShopperContainer
from coolhunter_api.entrypoints.guard import (
    BodyGuard,
    problem,
    register_problem_handlers,
)
from coolhunter_api.entrypoints.lifespan import close_all
from coolhunter_api.entrypoints.shopper_graph import (
    ShopperDeps,
    build_shopper_graph,
    run_turn,
)
from coolhunter_api.entrypoints.ui_stream import (
    MEDIA_TYPE,
    STREAM_HEADERS,
    InvalidChatRequest,
    error_chunks,
    is_chat_id,
    parse_chat_request,
    start_chunk,
    turn_chunks,
    ui_message,
)
from coolhunter_api.infrastructure.clerk_auth import ClerkVerifier
from coolhunter_api.infrastructure.vercel_oidc import (
    request_oidc_token,
    token_from_headers,
)
from coolhunter_api.platform.errors import ThreadNotFound, Unauthorized
from coolhunter_api.platform.logging import configure_logging
from coolhunter_api.platform.settings import Settings

# A chat body is JSON text: the whole thread's messages, never image bytes.
MAX_BODY_BYTES = 1024 * 1024
TURN_FAILED = "Sorry, something went wrong on my side. Please try again."
_log = structlog.get_logger()


class SweepingInbox(Protocol):
    async def sweep(self, now: datetime) -> int: ...


def check_shopper_settings(settings: Settings) -> None:
    """Refuse to start without what every request needs, naming the variables."""
    missing = []
    if settings.database_url is None:
        missing.append(
            "COOLHUNTER_DATABASE_URL (or DATABASE_URL, COOLHUNTER_STORAGE_DATABASE_URL)"
        )
    secret = settings.user_key_secret
    if secret is None or not secret.get_secret_value():
        missing.append("COOLHUNTER_USER_KEY_SECRET")
    if settings.clerk_issuer is None or settings.clerk_jwks_url is None:
        missing.append("COOLHUNTER_CLERK_PUBLISHABLE_KEY or COOLHUNTER_CLERK_ISSUER")
    if not settings.clerk_authorized_parties:
        missing.append("COOLHUNTER_CLERK_AUTHORIZED_PARTIES")
    if missing:
        raise RuntimeError("the shopper needs " + "; ".join(missing))


@dataclass(frozen=True, slots=True)
class Wiring:
    """What the routes use, built once per app lifespan."""

    settings: Settings
    verifier: ClerkVerifier
    deps: ShopperDeps
    graph: Any
    blobs: ConversationBlobs
    inbox: SweepingInbox
    clock: Clock
    user_key_secret: str


@dataclass(frozen=True, slots=True)
class SignedIn:
    owner: str  # the Clerk user id: the selfie upload prefix
    key: str  # its HMAC: what rows and files are stored under


class OidcTokenScope:
    """Makes each request's Vercel OIDC token current while the request runs."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        headers = {
            name.decode("latin-1"): value.decode("latin-1")
            for name, value in scope["headers"]
        }
        with request_oidc_token(token_from_headers(headers)):
            await self._app(scope, receive, send)


class NewThread(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(None, pattern=r"^[A-Za-z0-9_-]{1,200}$")
    title: ThreadTitle | None = None


class ThreadChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: ThreadTitle | None = None
    archived: StrictBool | None = None


def _wiring(request: Request) -> Wiring:
    return request.app.state.wiring  # type: ignore[no-any-return]


async def signed_in(request: Request) -> SignedIn:
    """The Clerk user behind `Authorization: Bearer <token>`. Raises Unauthorized."""
    scheme, _, credentials = request.headers.get("authorization", "").partition(" ")
    credentials = credentials.strip()
    if scheme.lower() != "bearer" or not credentials:
        raise Unauthorized("no session token")
    wiring = _wiring(request)
    user = await wiring.verifier.verify(credentials)
    return SignedIn(owner=user.sub, key=user_key(user.sub, wiring.user_key_secret))


CurrentUser = Annotated[SignedIn, Depends(signed_in)]


async def _json(request: Request) -> Any:
    raw = await request.body()
    if not raw.strip():
        return {}
    try:
        return await request.json()
    except ValueError:
        raise InvalidChatRequest("the body is not JSON") from None


def _parse[M: BaseModel](model: type[M], body: Any) -> M:
    try:
        return model.model_validate(body)
    except ValidationError:
        raise InvalidChatRequest("not a valid change") from None


def _thread_json(thread: Thread) -> dict[str, Any]:
    data = thread.model_dump(mode="json")
    return {
        "id": data["id"],
        "title": data["title"],
        "status": "archived" if thread.archived else "regular",
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
    }


def _thread_id(thread_id: str) -> str:
    if not is_chat_id(thread_id):
        raise ThreadNotFound("no such thread")
    return thread_id


async def _unauthorized(request: Request, error: Exception) -> JSONResponse:
    return problem(
        "unauthorized", "Unauthorized", 401, headers={"www-authenticate": "Bearer"}
    )


def _build(container: ShopperContainer) -> Wiring:
    settings = container.platform.settings()
    adapters = container.adapters
    deps = ShopperDeps(
        intents=adapters.intent_reader(),
        facts=container.facts(),
        study=container.study(),
        forget_me=container.forget_me(),
        threads=adapters.threads(),
        studies=adapters.studies(),
        profiles=adapters.profiles(),
        inbox=adapters.selfie_inbox(),
    )
    secret = settings.user_key_secret
    assert secret is not None
    return Wiring(
        settings=settings,
        verifier=adapters.clerk_verifier(),
        deps=deps,
        graph=build_shopper_graph(),
        blobs=adapters.conversation_blobs(),
        inbox=adapters.selfie_inbox(),
        clock=container.platform.clock(),
        user_key_secret=secret.get_secret_value(),
    )


def create_shopper_app(container: ShopperContainer | None = None) -> FastAPI:
    """Build the app. Without a container each lifespan builds a fresh one."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        own = container if container is not None else ShopperContainer()
        settings = own.platform.settings()
        configure_logging(settings.log_level)
        check_shopper_settings(settings)
        closers = own.adapters.closers()
        try:
            app.state.wiring = _build(own)
        except BaseException:
            with suppress(Exception):
                await close_all(closers)
            raise
        try:
            yield
        finally:
            await close_all(closers)

    app = FastAPI(
        title="coolhunter-shopper",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    register_problem_handlers(app)
    app.add_exception_handler(Unauthorized, _unauthorized)
    app.add_middleware(OidcTokenScope)
    app.add_middleware(BodyGuard, max_body=lambda scope: MAX_BODY_BYTES)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/v1/chat")
    async def chat(request: Request, user: CurrentUser):
        wiring = _wiring(request)
        turn = parse_chat_request(await _json(request), user.owner)
        deps = wiring.deps
        # the chat's id is the thread's: the first message opens it
        await deps.threads.create_thread(
            user.key, wiring.clock.now(), thread_id=turn.thread_id
        )
        reply_id = uuid.uuid4().hex

        async def stream() -> AsyncIterator[bytes]:
            yield start_chunk(reply_id)
            try:
                result = await run_turn(
                    wiring.graph,
                    deps,
                    user_key=user.key,
                    owner=user.owner,
                    thread_id=turn.thread_id,
                    text=turn.text,
                    selfie=turn.selfie,
                    now=wiring.clock.now(),
                    user_message_id=turn.message_id,
                    reply_message_id=reply_id,
                )
            except Exception as error:  # noqa: BLE001 - the stream has begun: say so in it
                _log.warning("shopper_turn_failed", error_type=type(error).__name__)
                for chunk in error_chunks(TURN_FAILED):
                    yield chunk
                return
            for chunk in turn_chunks(result):
                yield chunk

        return StreamingResponse(
            stream(), media_type=MEDIA_TYPE, headers=dict(STREAM_HEADERS)
        )

    @app.get("/v1/threads")
    async def list_threads(request: Request, user: CurrentUser):
        threads = await _wiring(request).deps.threads.list_threads(user.key)
        return {"threads": [_thread_json(t) for t in threads]}

    @app.post("/v1/threads", status_code=201)
    async def create_thread(request: Request, user: CurrentUser):
        wiring = _wiring(request)
        new = _parse(NewThread, await _json(request))
        thread = await wiring.deps.threads.create_thread(
            user.key, wiring.clock.now(), title=new.title, thread_id=new.id
        )
        return _thread_json(thread)

    @app.patch("/v1/threads/{thread_id}")
    async def change_thread(thread_id: str, request: Request, user: CurrentUser):
        threads = _wiring(request).deps.threads
        thread_id = _thread_id(thread_id)
        change = _parse(ThreadChange, await _json(request))
        if change.title is not None:
            await threads.rename_thread(user.key, thread_id, change.title)
        if change.archived is not None:
            await threads.set_archived(user.key, thread_id, change.archived)
        thread = await threads.get_thread(user.key, thread_id)
        if thread is None:
            raise ThreadNotFound("no such thread")
        return _thread_json(thread)

    @app.delete("/v1/threads/{thread_id}", status_code=204)
    async def delete_thread(thread_id: str, request: Request, user: CurrentUser):
        wiring = _wiring(request)
        if is_chat_id(thread_id):
            # files first: if Blob fails, the thread stays and the delete can be retried
            await wiring.blobs.delete_conversation(user.key, thread_id)
            await wiring.deps.threads.delete_thread(user.key, thread_id)
        return Response(status_code=204)

    @app.get("/v1/threads/{thread_id}/messages")
    async def thread_messages(thread_id: str, request: Request, user: CurrentUser):
        threads = _wiring(request).deps.threads
        messages = await threads.load_messages(user.key, _thread_id(thread_id))
        return {"messages": [ui_message(m) for m in messages]}

    @app.post("/internal/purge")
    async def purge(request: Request):
        wiring = _wiring(request)
        secret = wiring.settings.cron_secret
        if secret is None or not secret.get_secret_value():
            raise HTTPException(404)
        given = request.headers.get("authorization", "").encode()
        expected = f"Bearer {secret.get_secret_value()}".encode()
        if not hmac.compare_digest(given, expected):
            raise Unauthorized("not the cron secret")
        now = wiring.clock.now()
        retention = timedelta(days=wiring.settings.conversation_retention_days)
        purged = await wiring.deps.threads.purge(now - retention)
        failed = 0
        for ref in purged:
            try:
                await wiring.blobs.delete_conversation(ref.user_key, ref.thread_id)
            except Exception as error:  # noqa: BLE001 - one thread's files never stop the sweep
                failed += 1
                _log.warning("purge_files_failed", error_type=type(error).__name__)
        selfies = await wiring.inbox.sweep(now)
        _log.info("purged", threads=len(purged), files_failed=failed, selfies=selfies)
        return {"threads": len(purged), "files_failed": failed, "selfies": selfies}

    return app
