"""'Forget me': delete everything the shopper keeps about one user.

That is the Profile, the Colour study, the hunts, the conversations (and the model-led
shopper's working memory), the closet's garments and settings, and every file the
user has in Blob: the conversation files, closet photos and cutouts under the user's
key and the selfies under the owner (the Clerk user id the upload path carries).
The closet's rows go before its files: a reading or an upload under way then finds no
garment, and the daily sweep removes what it leaves behind.

Every step runs even when an earlier one fails, and each is idempotent, so a
retry after a failure finishes the job. The first failure is raised at the end.
"""

from __future__ import annotations

from coolhunter_api.application.phrasebook import Phrase
from coolhunter_api.application.ports import (
    ClosetFiles,
    ClosetStore,
    ColourStudyStore,
    ConversationBlobs,
    ConversationHistory,
    HuntStore,
    ProfileStore,
    SelfieInbox,
    WorkingMemory,
)

FORGOTTEN = (
    "Done: I've deleted your profile, your colour study, your closet, our "
    "conversations and every photo you sent. We start fresh."
)
CONFIRM_FORGET = (
    "Delete everything: your profile, colour study, closet, conversations and "
    "photos? Yes or no."
)
NOTHING_DELETED = "Nothing deleted. Tell me what to forget, if anything."
# the shopper graph asks CONFIRM_FORGET first, and says FORGOTTEN only after a
# clear yes; every wording must keep what is deleted
PHRASES: tuple[Phrase, ...] = (
    Phrase(
        FORGOTTEN,
        ("deleted", "profile", "colour study", "closet", "conversations", "photo"),
    ),
    Phrase(
        CONFIRM_FORGET,
        (
            "delete",
            "profile",
            "colour study",
            "closet",
            "conversations",
            "photo",
            "yes",
            "no",
        ),
    ),
    Phrase(NOTHING_DELETED, ("nothing deleted",)),
)


class ForgetMe:
    def __init__(
        self,
        profiles: ProfileStore,
        conversations: ConversationHistory,
        studies: ColourStudyStore,
        blobs: ConversationBlobs,
        inbox: SelfieInbox,
        hunts: HuntStore | None = None,
        working: WorkingMemory | None = None,
        closet: ClosetStore | None = None,
        closet_files: ClosetFiles | None = None,
    ) -> None:
        self._profiles = profiles
        self._conversations = conversations
        self._studies = studies
        self._blobs = blobs
        self._inbox = inbox
        self._hunts = hunts
        self._working = working
        self._closet = closet
        self._closet_files = closet_files

    async def __call__(self, user_key: str, owner: str) -> str:
        steps = (
            lambda: self._blobs.delete_user(user_key),
            lambda: self._inbox.delete_all(owner),
            lambda: self._conversations.forget(user_key),
            lambda: self._studies.clear(user_key),
            lambda: self._profiles.forget(user_key),
        )
        # only the model-led shopper has hunts and working memory
        if self._hunts is not None:
            steps += (lambda: self._hunts.forget(user_key),)
        if self._working is not None:
            steps += (lambda: self._working.forget(user_key),)
        # rows first, then files
        if self._closet is not None:
            steps += (lambda: self._closet.forget(user_key),)
        if self._closet_files is not None:
            steps += (lambda: self._closet_files.delete_all(user_key),)
        failures: list[Exception] = []
        for step in steps:
            try:
                await step()
            except Exception as error:  # noqa: BLE001 - re-raised below
                failures.append(error)
        if failures:
            raise failures[0]
        return FORGOTTEN
