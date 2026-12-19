"""The /v1/profile routes: read, change and forget the signed-in user's profile."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response

from coolhunter_api.application.profile_settings import ProfileChange, ProfileView


def profile_router(
    current_user: Callable[..., Awaitable[Any]],
    wiring_of: Callable[[Request], Any],
) -> APIRouter:
    """`current_user` is the sign-in dependency (a SignedIn), `wiring_of` the app's Wiring."""
    router = APIRouter(prefix="/profile")
    User = Annotated[Any, Depends(current_user)]

    @router.get("")
    async def read(request: Request, user: User) -> ProfileView:
        return await wiring_of(request).profile_settings.view(user.key)

    @router.patch("")
    async def change(request: Request, body: ProfileChange, user: User) -> ProfileView:
        return await wiring_of(request).profile_settings.change(user.key, body)

    @router.delete("", status_code=204)
    async def forget(request: Request, user: User) -> Response:
        await wiring_of(request).forget_me(user.key, user.owner)
        return Response(status_code=204)

    return router
