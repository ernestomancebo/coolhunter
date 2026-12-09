"""'Forget me': delete everything the shopper keeps about one user.

That is the Profile, the Colour study, the conversations, and every file the user has
in Blob: the conversation files under the user's key and the selfies under the
owner (the Clerk user id the upload path carries).

Every step runs even when an earlier one fails, and each is idempotent, so a
retry after a failure finishes the job. The first failure is raised at the end.
"""

from __future__ import annotations

from coolhunter_api.application.phrasebook import Phrase
from coolhunter_api.application.ports import (
    ColourStudyStore,
    ConversationBlobs,
    ConversationHistory,
    ProfileStore,
    SelfieInbox,
)

FORGOTTEN = (
    "Done: I've deleted your profile, your colour study, our conversations and "
    "every photo you sent. We start fresh."
)
# the shopper graph says FORGOTTEN; every wording must keep what was deleted
PHRASES: tuple[Phrase, ...] = (
    Phrase(FORGOTTEN, ("deleted", "profile", "colour study", "conversations", "photo")),
)


class ForgetMe:
    def __init__(
        self,
        profiles: ProfileStore,
        conversations: ConversationHistory,
        studies: ColourStudyStore,
        blobs: ConversationBlobs,
        inbox: SelfieInbox,
    ) -> None:
        self._profiles = profiles
        self._conversations = conversations
        self._studies = studies
        self._blobs = blobs
        self._inbox = inbox

    async def __call__(self, user_key: str, owner: str) -> str:
        steps = (
            lambda: self._blobs.delete_user(user_key),
            lambda: self._inbox.delete_all(owner),
            lambda: self._conversations.forget(user_key),
            lambda: self._studies.clear(user_key),
            lambda: self._profiles.forget(user_key),
        )
        failures: list[Exception] = []
        for step in steps:
            try:
                await step()
            except Exception as error:  # noqa: BLE001 - re-raised below
                failures.append(error)
        if failures:
            raise failures[0]
        return FORGOTTEN
