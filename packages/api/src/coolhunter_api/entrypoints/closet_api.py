"""The closet's routes: /v1/closet for the signed-in person, and the internal read.

The owner comes from the session token alone. While the closet is off for a person,
every route but the status answers 404. Garment ids are lower-case UUIDs: anything
else is a garment that does not exist, and no query is made for it. The internal
read is called by the web app's queue consumer with the read secret.
"""

import hmac
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
)
from starlette.exceptions import HTTPException

from coolhunter_api.application.closet import (
    Answers,
    ClosetStatus,
    ClosetView,
    GarmentChange,
)
from coolhunter_api.application.closet_intake import AT_A_TIME, Reservation
from coolhunter_api.application.closet_reading import Outcome
from coolhunter_api.application.ports import is_garment_id
from coolhunter_api.platform.errors import GarmentNotFound, Unauthorized
from coolhunter_api.platform.settings import Settings


class _Body(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ReserveBody(_Body):
    count: StrictInt


class UploadCheckBody(_Body):
    pathname: str = Field(max_length=300)


class QueueBody(_Body):
    ids: tuple[str, ...] = Field(min_length=1, max_length=AT_A_TIME)


class RetakeBody(_Body):
    is_print: StrictBool


class PicturesBody(_Body):
    keep: StrictBool
    # the versions of the pictures question that have been shown
    wording: Literal[1]

    @field_validator("wording", mode="before")
    @classmethod
    def _an_integer(cls, value: object) -> object:
        # Literal alone lets true and 1.0 pass for 1
        if type(value) is not int:
            raise ValueError("wording must be an integer")
        return value


class RoleBody(_Body):
    shown: StrictBool


class ReadBody(_Body):
    garment_id: str


class Reserved(BaseModel):
    garments: tuple[Reservation, ...]


class Queued(BaseModel):
    queued: tuple[str, ...]


class ReadResult(BaseModel):
    outcome: Outcome


def _known(*ids: str) -> None:
    """Raises GarmentNotFound, before anything is looked up."""
    if not all(map(is_garment_id, ids)):
        raise GarmentNotFound("no such garment")


def _enabled(settings: Settings, account_id: str) -> bool:
    return settings.closet_enabled or account_id in settings.closet_account_ids


def closet_router(
    current_user: Callable[..., Awaitable[Any]],
    wiring_of: Callable[[Request], Any],
) -> APIRouter:
    """`current_user` is the sign-in dependency (a SignedIn), `wiring_of` the app's Wiring."""
    router = APIRouter(prefix="/closet")
    User = Annotated[Any, Depends(current_user)]

    async def with_closet(request: Request, user: User) -> Any:
        # a dependency, so it answers before the body is judged
        if not _enabled(wiring_of(request).settings, user.owner):
            raise HTTPException(404)
        return user

    Owner = Annotated[Any, Depends(with_closet)]

    @router.get("/status")
    async def status(request: Request, user: User) -> ClosetStatus:
        wiring = wiring_of(request)
        if not _enabled(wiring.settings, user.owner):
            return ClosetStatus(enabled=False)
        to_check = await wiring.closet.to_check(user.key)
        return ClosetStatus(enabled=True, to_check=to_check)

    @router.get("")
    async def view(request: Request, user: Owner) -> ClosetView:
        return await wiring_of(request).closet.view(user.key)

    @router.post("/garments", status_code=201)
    async def reserve(request: Request, body: ReserveBody, user: Owner) -> Reserved:
        intake = wiring_of(request).closet_intake
        return Reserved(garments=await intake.reserve(user.key, body.count))

    @router.post("/uploads/check", status_code=204)
    async def upload_check(
        request: Request, body: UploadCheckBody, user: Owner
    ) -> Response:
        await wiring_of(request).closet_intake.may_upload(user.key, body.pathname)
        return Response(status_code=204)

    @router.post("/garments/queue")
    async def queue(request: Request, body: QueueBody, user: Owner) -> Queued:
        _known(*body.ids)
        intake = wiring_of(request).closet_intake
        return Queued(queued=await intake.queue(user.key, body.ids))

    @router.post("/garments/{garment_id}/retake", status_code=201)
    async def retake(
        request: Request, garment_id: str, body: RetakeBody, user: Owner
    ) -> Reservation:
        _known(garment_id)
        intake = wiring_of(request).closet_intake
        return await intake.retake(user.key, garment_id, is_print=body.is_print)

    @router.post("/answers")
    async def answers(request: Request, body: Answers, user: Owner) -> ClosetView:
        _known(*body.still_wears, *body.fit, *body.checked)
        return await wiring_of(request).closet.answer(user.key, body)

    @router.patch("/garments/{garment_id}")
    async def change(
        request: Request, garment_id: str, body: GarmentChange, user: Owner
    ) -> ClosetView:
        _known(garment_id)
        return await wiring_of(request).closet.change(user.key, garment_id, body)

    @router.delete("/garments/{garment_id}", status_code=204)
    async def remove(request: Request, garment_id: str, user: Owner) -> Response:
        _known(garment_id)
        await wiring_of(request).closet.remove(user.key, garment_id)
        return Response(status_code=204)

    @router.get("/garments/{garment_id}/picture", response_class=Response)
    async def picture(request: Request, garment_id: str, user: Owner) -> Response:
        _known(garment_id)
        content = await wiring_of(request).closet.picture(user.key, garment_id)
        return Response(
            content,
            media_type="image/webp",
            headers={
                "cache-control": "private, no-store",
                "x-content-type-options": "nosniff",
            },
        )

    @router.put("/pictures")
    async def pictures(request: Request, body: PicturesBody, user: Owner) -> ClosetView:
        closet = wiring_of(request).closet
        return await closet.keep_pictures(user.key, body.keep, body.wording)

    @router.put("/roles/{role}")
    async def roles(
        request: Request, role: str, body: RoleBody, user: Owner
    ) -> ClosetView:
        return await wiring_of(request).closet.show_role(user.key, role, body.shown)

    return router


def closet_internal_router(wiring_of: Callable[[Request], Any]) -> APIRouter:
    """The route behind the queue. The flag does not apply: a message names a
    garment, and only someone who had the closet could have made one."""
    router = APIRouter(prefix="/internal/closet")

    async def read_secret(request: Request) -> None:
        secret = wiring_of(request).settings.closet_read_secret
        if secret is None or not secret.get_secret_value():
            raise HTTPException(404)
        given = request.headers.get("authorization", "").encode()
        expected = f"Bearer {secret.get_secret_value()}".encode()
        if not hmac.compare_digest(given, expected):
            raise Unauthorized("not the read secret")

    @router.post("/read", dependencies=[Depends(read_secret)])
    async def read(request: Request, body: ReadBody) -> ReadResult:
        _known(body.garment_id)
        return ReadResult(
            outcome=await wiring_of(request).read_garment(body.garment_id)
        )

    return router
