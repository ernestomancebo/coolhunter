"""The slim shopper app: the chat, its conversations, the purge and a health check.

    GET    /healthz                          no sign-in, no database
    POST   /v1/chat                          one turn, streamed as the AI SDK UI message stream
    GET    /v1/conversations                 the user's conversations, latest activity first
    POST   /v1/conversations                 open a conversation ({id?, title?})
    PATCH  /v1/conversations/{id}            {title?, archived?}
    DELETE /v1/conversations/{id}            the conversation, its messages and Blob files
    GET    /v1/conversations/{id}/messages   the history as AI SDK UIMessages
    POST   /v1/conversations/{id}/searches/{search_id}/pages
                                             {cursor}: a recorded search's next
                                             catalog batch (catalog_enabled only)
    GET    /v1/profile                       the profile, joined and onboarded records
    PATCH  /v1/profile                       change facts or record onboarding
    DELETE /v1/profile                       forget everything about the user (204)
    GET    /v1/profile/colour-study          where the colour study stands
    POST   /v1/profile/colour-study          start (or restart) the study
    POST   /v1/profile/colour-study/selfie   {pathname}: measure the selfie
    POST   /v1/profile/colour-study/answers  {jewellery, tan}: the season to confirm
    POST   /v1/profile/colour-study/confirm  save the season to the profile
    DELETE /v1/profile/colour-study          drop the study, keep the saved season (204)
    GET    /v1/profile/style-quiz            the style quiz: questions and options
    POST   /v1/profile/style-quiz/preview    {answers}: the style result, nothing saved
    PUT    /v1/profile/style-quiz            {answers}: save the personal style
    DELETE /v1/profile/style-quiz            forget the personal style (204)
    GET    /v1/profile/fragrance-quiz         the fragrance quiz definition
    GET    /v1/profile/fragrance-quiz/favorites search the fragrance catalog by name
    POST   /v1/profile/fragrance-quiz/preview preview preferences and suggestions
    PUT    /v1/profile/fragrance-quiz         confirm fragrance preferences
    DELETE /v1/profile/fragrance-quiz         forget fragrance preferences (204)
    GET    /v1/products                      card details for catalog ids (catalog_enabled only)
    /v1/closet/...                           the closet (closet_api)
    POST   /internal/closet/read             {garment_id}; needs CLOSET_READ_SECRET
    POST   /internal/purge                   the daily sweep; needs CRON_SECRET

The /v1 routes live on one APIRouter (`v1_router`). Every /v1 call carries `Authorization: Bearer <Clerk session token>`. The token's
`sub` (the Clerk user id) is the selfie owner, and its HMAC the key every row is
stored under. A conversation of another user reads as unknown (404). Errors leave as
problem+json; once a chat stream has begun, a failure is an `error` part instead.

Each request runs with its Vercel OIDC token current (x-vercel-oidc-token), so AI
Gateway and Blob authenticate as this deployment. Startup makes no network call:
the database, Clerk's JWKS and the MediaPipe models are reached on first use.
"""

import hmac
import re
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, FastAPI, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

from coolhunter_api.application.closet import Closet
from coolhunter_api.application.closet_intake import ClosetIntake
from coolhunter_api.application.closet_reading import ReadGarment
from coolhunter_api.application.colour_study_actions import ColourStudyActions
from coolhunter_api.application.conversation_key import user_key
from coolhunter_api.application.forget_me import ForgetMe
from coolhunter_api.application.fragrance_details import (
    MOST_IDS as MOST_FRAGRANCE_IDS,
)
from coolhunter_api.application.fragrance_details import FragranceDetailService
from coolhunter_api.application.fragrance_quiz import FragranceQuiz
from coolhunter_api.application.phrasebook import Phrase
from coolhunter_api.application.ports import (
    CatalogSearch,
    Clock,
    Conversation,
    ConversationTitle,
)
from coolhunter_api.application.product_search_pages import (
    MAX_CURSOR,
    ProductSearchPage,
    ProductSearchPages,
    StaleSearchPage,
    is_cursor,
    is_search_id,
)
from coolhunter_api.application.profile_settings import ProfileSettings
from coolhunter_api.application.purge import DeleteConversation, PurgeExpired
from coolhunter_api.application.style_quiz import StyleQuiz
from coolhunter_api.container import ShopperContainer
from coolhunter_api.domain.catalog import (
    PRODUCT_ID,
    CatalogProduct,
    CatalogVariant,
    Gone,
    ProductRef,
)
from coolhunter_api.domain.fragrance import is_provider_id
from coolhunter_api.entrypoints.closet_api import (
    closet_internal_router,
    closet_router,
)
from coolhunter_api.entrypoints.correlation import CorrelationScope
from coolhunter_api.entrypoints.guard import (
    BodyGuard,
    problem,
    register_problem_handlers,
)
from coolhunter_api.entrypoints.lifespan import close_all
from coolhunter_api.entrypoints.profile_api import profile_router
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
from coolhunter_api.platform.errors import (
    AppError,
    ConversationNotFound,
    SearchNotFound,
    Unauthorized,
)
from coolhunter_api.platform.logging import configure_logging, should_export_logs
from coolhunter_api.platform.settings import Settings

# A chat body is JSON text: the whole conversation's messages, never image bytes.
MAX_BODY_BYTES = 1024 * 1024
TURN_FAILED = "Sorry, something went wrong on my side. Please try again."
# the fixed lines, and the words every wording of each must keep
PHRASES: tuple[Phrase, ...] = (Phrase(TURN_FAILED, ("try again",)),)
_log = structlog.get_logger()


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
    delete_conversation: DeleteConversation
    purge: PurgeExpired
    clock: Clock
    user_key_secret: str
    profile_settings: ProfileSettings
    study_actions: ColourStudyActions
    style_quiz: StyleQuiz
    fragrance_quiz: FragranceQuiz
    forget_me: ForgetMe
    closet: Closet
    closet_intake: ClosetIntake
    read_garment: ReadGarment
    # the finder's cache (in-process or Redis), shared so a search warms the cards;
    # None while the catalog is off
    catalog: CatalogSearch | None = None
    # a recorded search's further batches; None while the catalog is off
    search_pages: ProductSearchPages | None = None
    # the panel's fragrance notes and links; None while the fragrance tools are off
    fragrance_details: FragranceDetailService | None = None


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


class NewConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(None, pattern=r"^[A-Za-z0-9_-]{1,200}$")
    title: ConversationTitle | None = None


class PageRequest(BaseModel):
    """Only the cursor: the query and filters are the recorded search's, never
    the caller's."""

    model_config = ConfigDict(extra="forbid")

    cursor: str = Field(min_length=1, max_length=MAX_CURSOR)


class ConversationChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: ConversationTitle | None = None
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


def _conversation_json(conversation: Conversation) -> dict[str, Any]:
    data = conversation.model_dump(mode="json")
    return {
        "id": data["id"],
        "title": data["title"],
        "status": "archived" if conversation.archived else "regular",
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
    }


def _conversation_id(conversation_id: str) -> str:
    if not is_chat_id(conversation_id):
        raise ConversationNotFound("no such conversation")
    return conversation_id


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
        conversations=adapters.conversations(),
        studies=adapters.studies(),
        profiles=adapters.profiles(),
        inbox=adapters.selfie_inbox(),
        classifier=adapters.intent_classifier(),
        phrases=container.phrases(),
        # off: the catalog is never built, and find and revise are coming soon
        find_products=container.find_products() if settings.catalog_enabled else None,
        catalog_enabled=settings.catalog_enabled,
        agent=container.shopper_agent(),
    )
    secret = settings.user_key_secret
    assert secret is not None
    return Wiring(
        settings=settings,
        verifier=adapters.clerk_verifier(),
        deps=deps,
        graph=build_shopper_graph(),
        delete_conversation=container.delete_conversation(),
        purge=container.purge(),
        clock=container.platform.clock(),
        user_key_secret=secret.get_secret_value(),
        profile_settings=container.profile_settings(),
        study_actions=container.study_actions(),
        style_quiz=container.style_quiz(),
        fragrance_quiz=container.fragrance_quiz(),
        forget_me=container.forget_me(),
        closet=container.closet(),
        closet_intake=container.closet_intake(),
        read_garment=container.read_garment(),
        catalog=container.cached_catalog() if settings.catalog_enabled else None,
        search_pages=(
            container.product_search_pages() if settings.catalog_enabled else None
        ),
        fragrance_details=(
            container.fragrance_details() if settings.fragrance_tools_enabled else None
        ),
    )


MAX_PRODUCT_IDS = 24
_COUNTRY = re.compile(r"^[A-Z]{2}$")
_VARIANT_ID = re.compile(r"^[A-Za-z0-9_:/.-]{1,200}$")


def _fragrance_ids(ids: str) -> list[str]:
    """`<provider_id>,...` as ids. Raises InvalidChatRequest."""
    parts = ids.split(",") if ids else []
    if not parts or len(parts) > MOST_FRAGRANCE_IDS:
        raise InvalidChatRequest("not 1 to 6 ids")
    if not all(is_provider_id(part) for part in parts):
        raise InvalidChatRequest("not a fragrance id")
    return parts


def _product_refs(ids: str) -> list[ProductRef]:
    """`<product_id>[:<variant_id>],...` as refs. Raises InvalidChatRequest."""
    parts = ids.split(",") if ids else []
    if len(parts) > MAX_PRODUCT_IDS:
        raise InvalidChatRequest("too many ids")
    refs = []
    for part in parts:
        # a product id holds colons itself, so match it first, then its variant
        head = re.match(r"gid://shopify/p/[A-Za-z0-9_-]{1,64}", part)
        if head is None or PRODUCT_ID.match(head.group()) is None:
            raise InvalidChatRequest("not a product id")
        rest = part[head.end() :]
        if not rest:
            refs.append(ProductRef(product_id=head.group(), variant_id=None))
        elif rest.startswith(":") and _VARIANT_ID.match(rest[1:]):
            refs.append(ProductRef(product_id=head.group(), variant_id=rest[1:]))
        else:
            raise InvalidChatRequest("not a product id")
    return refs


def _card(ref: ProductRef, found: CatalogProduct | Gone) -> dict[str, Any]:
    """One card: the variant the ref names, or the first. Prices leave as strings."""
    variant: CatalogVariant | None = None
    if isinstance(found, CatalogProduct):
        variant = next(
            (v for v in found.variants if v.id == ref.variant_id),
            found.variants[0] if ref.variant_id is None and found.variants else None,
        )
    if (
        not isinstance(found, CatalogProduct)
        or found.id != ref.product_id
        or variant is None
    ):
        return {
            "product_id": ref.product_id,
            "variant_id": ref.variant_id,
            "gone": True,
        }
    return {
        "product_id": found.id,
        "variant_id": variant.id,
        "gone": False,
        "title": found.title,
        "image_url": found.image_url,
        "price": str(variant.price),
        "currency": variant.currency,
        "seller": variant.seller,
        "url": variant.url,
        "available": variant.available,
        "size": variant.options.get("Size"),
    }


def _page_json(page: ProductSearchPage) -> dict[str, Any]:
    return {
        "items": [
            {"product_id": ref.product_id, "variant_id": ref.variant_id}
            for ref in page.items
        ],
        "matches": [{"reasons": list(m.reasons)} for m in page.matches],
        "next_cursor": page.next_cursor,
    }


def v1_router() -> APIRouter:
    """The signed-in routes: the chat turn and the user's conversations."""
    router = APIRouter(prefix="/v1")
    router.include_router(profile_router(signed_in, _wiring))
    router.include_router(closet_router(signed_in, _wiring))

    @router.post("/chat")
    async def chat(request: Request, user: CurrentUser):
        wiring = _wiring(request)
        turn = parse_chat_request(await _json(request), user.owner)
        deps = wiring.deps
        # the chat's id is the conversation's: the first message opens it
        await deps.conversations.create_conversation(
            user.key, wiring.clock.now(), conversation_id=turn.conversation_id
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
                    conversation_id=turn.conversation_id,
                    text=turn.text,
                    selfie=turn.selfie,
                    now=wiring.clock.now(),
                    user_message_id=turn.message_id,
                    reply_message_id=reply_id,
                )
            except Exception as error:  # noqa: BLE001 - the stream has begun: say so in it
                _log.warning("shopper_turn_failed", error_type=type(error).__name__)
                for chunk in error_chunks(deps.phrases.say(TURN_FAILED)):
                    yield chunk
                return
            for chunk in turn_chunks(result):
                yield chunk

        return StreamingResponse(
            stream(), media_type=MEDIA_TYPE, headers=dict(STREAM_HEADERS)
        )

    @router.get("/conversations")
    async def list_conversations(request: Request, user: CurrentUser):
        conversations = await _wiring(request).deps.conversations.list_conversations(
            user.key
        )
        return {"conversations": [_conversation_json(c) for c in conversations]}

    @router.post("/conversations", status_code=201)
    async def create_conversation(request: Request, user: CurrentUser):
        wiring = _wiring(request)
        new = _parse(NewConversation, await _json(request))
        conversation = await wiring.deps.conversations.create_conversation(
            user.key, wiring.clock.now(), title=new.title, conversation_id=new.id
        )
        return _conversation_json(conversation)

    @router.patch("/conversations/{conversation_id}")
    async def change_conversation(
        conversation_id: str, request: Request, user: CurrentUser
    ):
        conversations = _wiring(request).deps.conversations
        conversation_id = _conversation_id(conversation_id)
        change = _parse(ConversationChange, await _json(request))
        if change.title is not None:
            await conversations.rename_conversation(
                user.key, conversation_id, change.title
            )
        if change.archived is not None:
            await conversations.set_archived(user.key, conversation_id, change.archived)
        conversation = await conversations.get_conversation(user.key, conversation_id)
        if conversation is None:
            raise ConversationNotFound("no such conversation")
        return _conversation_json(conversation)

    @router.delete("/conversations/{conversation_id}", status_code=204)
    async def delete_conversation(
        conversation_id: str, request: Request, user: CurrentUser
    ):
        wiring = _wiring(request)
        if is_chat_id(conversation_id):
            await wiring.delete_conversation(user.key, conversation_id)
        return Response(status_code=204)

    @router.get("/conversations/{conversation_id}/messages")
    async def conversation_messages(
        conversation_id: str, request: Request, user: CurrentUser
    ):
        conversations = _wiring(request).deps.conversations
        messages = await conversations.load_messages(
            user.key, _conversation_id(conversation_id)
        )
        return {"messages": [ui_message(m) for m in messages]}

    @router.post("/conversations/{conversation_id}/searches/{search_id}/pages")
    async def search_page(
        conversation_id: str, search_id: str, request: Request, user: CurrentUser
    ):
        pages = _wiring(request).search_pages
        if pages is None:
            raise HTTPException(404)
        conversation_id = _conversation_id(conversation_id)
        if not is_search_id(search_id):
            raise SearchNotFound("no such search")
        cursor = _parse(PageRequest, await _json(request)).cursor
        if not is_cursor(cursor):
            raise InvalidChatRequest("not a cursor")
        started, outcome, count = time.perf_counter(), "failed", 0
        try:
            page = await pages(user.key, conversation_id, search_id, cursor)
            outcome, count = ("page" if page.items else "end"), len(page.items)
        except StaleSearchPage as stale:
            outcome, count = "stale", len(stale.restart.items)
            # the client replaces its pages with this fresh first batch
            return problem(
                stale.slug,
                stale.title,
                stale.status,
                action="restart",
                restart=_page_json(stale.restart),
            )
        except AppError as error:
            outcome = error.slug
            raise
        finally:
            # ops telemetry: how many, how long, how it ended; never what
            _log.info(
                "search_page",
                outcome=outcome,
                count=count,
                latency_ms=round((time.perf_counter() - started) * 1000),
            )
        return _page_json(page)

    @router.get("/products")
    async def products(
        request: Request,
        user: CurrentUser,
        ids: Annotated[str, Query(max_length=8192)] = "",
        country: Annotated[str, Query(max_length=2)] = "",
    ):
        catalog = _wiring(request).catalog
        if catalog is None:
            raise HTTPException(404)
        if not _COUNTRY.match(country):
            raise InvalidChatRequest("not a country code")
        refs = _product_refs(ids)
        found = await catalog.lookup(refs, country) if refs else ()
        # a short answer leaves the missing refs gone, never a 500
        gone = [Gone(ref=r) for r in refs[len(found) :]]
        return {
            "products": [
                _card(r, f) for r, f in zip(refs, (*found, *gone), strict=True)
            ]
        }

    @router.get("/fragrances")
    async def fragrances(
        request: Request,
        user: CurrentUser,
        ids: Annotated[str, Query(max_length=726)] = "",
    ):
        details = _wiring(request).fragrance_details
        if details is None:
            raise HTTPException(404)
        found = await details.details(_fragrance_ids(ids))
        return {"fragrances": [d.model_dump(mode="json") for d in found]}

    return router


def create_shopper_app(
    container: ShopperContainer | None = None, *, export_logs: bool = False
) -> FastAPI:
    """Build the app. Without a container each lifespan builds a fresh one.

    `export_logs` is the real app's request to send structlog events to Logfire; the
    lifespan still needs the settings flag and a write credential. Off by default, so
    the tests' apps log locally only.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        own = container if container is not None else ShopperContainer()
        settings = own.platform.settings()
        configure_logging(
            settings.log_level,
            export=export_logs and should_export_logs(settings),
        )
        check_shopper_settings(settings)
        closers = own.adapters.closers()
        try:
            memory = own.adapters.agent_memory()
            if memory is not None:
                # the checkpointer and store pool, opened before the first request
                await memory.open()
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
    app.add_middleware(CorrelationScope)
    app.add_middleware(BodyGuard, max_body=lambda scope: MAX_BODY_BYTES)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(v1_router())
    app.include_router(closet_internal_router(_wiring))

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
        purged = await wiring.purge()
        _log.info("purged", removed=purged.conversations)
        return purged.model_dump(by_alias=True)

    return app
