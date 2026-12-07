"""'Forget me': delete everything the shopper keeps about one user.

Every step runs even when an earlier one fails, and each is idempotent, so a
retry after a failure finishes the job. The first failure is raised at the end.
"""

from __future__ import annotations

from coolhunter_api.application.ports import (
    ColourStudyStore,
    ConversationBlobs,
    ProfileStore,
    ThreadStore,
)

FORGOTTEN = (
    "Done: I've deleted your profile, your colour study, our conversations and "
    "every photo you sent. We start fresh."
)


class ForgetMe:
    def __init__(
        self,
        profiles: ProfileStore,
        threads: ThreadStore,
        studies: ColourStudyStore,
        blobs: ConversationBlobs,
    ) -> None:
        self._profiles = profiles
        self._threads = threads
        self._studies = studies
        self._blobs = blobs

    async def __call__(self, user_key: str) -> str:
        steps = (
            self._blobs.delete_user,
            self._threads.forget,
            self._studies.clear,
            self._profiles.forget,
        )
        failures: list[Exception] = []
        for step in steps:
            try:
                await step(user_key)
            except Exception as error:  # noqa: BLE001 - re-raised below
                failures.append(error)
        if failures:
            raise failures[0]
        return FORGOTTEN
