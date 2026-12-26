import asyncio
from datetime import UTC, timedelta

import pytest
import structlog
from coolhunter_api.application.closet import ClosetSweep
from coolhunter_api.application.ports import (
    ColourStudy,
    ConversationMessage,
    cutout_path,
    upload_path,
)
from coolhunter_api.application.purge import (
    SELFIE_MAX_AGE,
    DeleteConversation,
    Purged,
    PurgeExpired,
)
from coolhunter_api.domain.closet import Garment
from coolhunter_api.platform.errors import UpstreamError
from coolhunter_api.testing import (
    NOW,
    OTHER_USER,
    USER,
    FakeClock,
    FakeSelfieInbox,
    InMemoryClosetFiles,
    InMemoryClosetStore,
    InMemoryColourStudyStore,
    InMemoryConversationBlobs,
    InMemoryConversationHistory,
)

RETENTION = timedelta(days=30)
OLD = NOW - RETENTION - timedelta(days=1)


class OrderCheckingBlobs(InMemoryConversationBlobs):
    """Records whether the conversation's rows were still there when its files went."""

    def __init__(self, conversations, failing=()):
        super().__init__()
        self.conversations = conversations
        self.failing = set(failing)
        self.rows_present: dict[str, bool] = {}

    async def delete_conversation(self, user_key, conversation_id):
        found = await self.conversations.get_conversation(user_key, conversation_id)
        self.rows_present[conversation_id] = found is not None
        if conversation_id in self.failing:
            raise UpstreamError("blob down")
        await super().delete_conversation(user_key, conversation_id)


class Rig:
    def __init__(self, failing=()):
        self.conversations = InMemoryConversationHistory()
        self.blobs = OrderCheckingBlobs(self.conversations, failing)
        self.inbox = FakeSelfieInbox()
        self.studies = InMemoryColourStudyStore()
        self.purge = PurgeExpired(
            conversations=self.conversations,
            blobs=self.blobs,
            studies=self.studies,
            inbox=self.inbox,
            clock=FakeClock(NOW),
            retention=RETENTION,
        )

    def seed(self):
        async def go():
            await self.conversations.create_conversation(
                USER, OLD, conversation_id="old-a"
            )
            await self.conversations.create_conversation(
                OTHER_USER, OLD, conversation_id="old-b"
            )
            await self.conversations.create_conversation(
                USER, OLD, conversation_id="busy"
            )
            await self.conversations.append_message(
                USER,
                "busy",
                ConversationMessage(id="m", role="user", text="hi", created_at=NOW),
            )

        asyncio.run(go())

    def ids(self, user_key):
        return [
            t.id for t in asyncio.run(self.conversations.list_conversations(user_key))
        ]


def test_files_go_before_the_rows_of_each_expired_conversation():
    rig = Rig()
    rig.seed()

    purged = asyncio.run(rig.purge())

    assert purged == Purged(conversations=2, files_failed=0, studies=0, selfies=0)
    assert rig.blobs.rows_present == {"old-a": True, "old-b": True}
    assert rig.ids(USER) == ["busy"]
    assert rig.ids(OTHER_USER) == []


def test_a_conversation_whose_files_fail_keeps_its_rows_for_the_next_run():
    rig = Rig(failing={"old-a"})
    rig.seed()

    purged = asyncio.run(rig.purge())

    assert purged == Purged(conversations=1, files_failed=1, studies=0, selfies=0)
    assert sorted(rig.ids(USER)) == ["busy", "old-a"]
    assert rig.ids(OTHER_USER) == []

    rig.blobs.failing.clear()
    assert asyncio.run(rig.purge()).conversations == 1
    assert rig.ids(USER) == ["busy"]


def test_abandoned_colour_studies_go_with_the_old_conversations():
    rig = Rig()

    async def seed():
        await rig.studies.save(
            USER, ColourStudy(step="awaiting_selfie", updated_at=OLD)
        )
        await rig.studies.save(
            OTHER_USER, ColourStudy(step="awaiting_selfie", updated_at=NOW)
        )

    asyncio.run(seed())

    purged = asyncio.run(rig.purge())

    assert purged.studies == 1
    assert asyncio.run(rig.studies.load(USER)) is None
    assert asyncio.run(rig.studies.load(OTHER_USER)) is not None


def test_stale_selfies_are_swept_with_the_selfie_max_age():
    rig = Rig()
    rig.inbox.stale = 3

    purged = asyncio.run(rig.purge())

    assert purged.selfies == 3
    assert rig.inbox.sweeps == [(NOW, SELFIE_MAX_AGE)]
    assert SELFIE_MAX_AGE == timedelta(days=1)


def test_a_conversation_is_deleted_with_its_files_first():
    conversations = InMemoryConversationHistory()
    blobs = OrderCheckingBlobs(conversations)
    asyncio.run(conversations.create_conversation(USER, NOW, conversation_id="t-1"))

    asyncio.run(DeleteConversation(conversations, blobs)(USER, "t-1"))

    assert blobs.rows_present == {"t-1": True}
    assert blobs.deleted_conversations == [(USER, "t-1")]
    assert asyncio.run(conversations.get_conversation(USER, "t-1")) is None


def test_a_conversation_whose_files_fail_is_kept_and_the_error_surfaces():
    conversations = InMemoryConversationHistory()
    blobs = OrderCheckingBlobs(conversations, failing={"t-1"})
    asyncio.run(conversations.create_conversation(USER, NOW, conversation_id="t-1"))

    with pytest.raises(UpstreamError):
        asyncio.run(DeleteConversation(conversations, blobs)(USER, "t-1"))

    assert asyncio.run(conversations.get_conversation(USER, "t-1")) is not None


PRODUCTS_PART = {
    "type": "data-products",
    "data": {
        "query": "linen shirt",
        "filters": {"country": "US"},
        "cursor": None,
        "items": [
            {"product_id": "gid://shopify/p/test-1", "variant_id": "gid://x/v/1"}
        ],
    },
}


def test_purge_removes_conversation_with_products_part():
    rig = Rig()

    async def go():
        await rig.conversations.create_conversation(USER, OLD, conversation_id="old")
        await rig.conversations.append_message(
            USER,
            "old",
            ConversationMessage(
                id="m",
                role="assistant",
                text="Found 3.",
                parts=(PRODUCTS_PART,),
                created_at=OLD,
            ),
        )
        return await rig.purge()

    purged = asyncio.run(go())

    assert purged.conversations == 1
    assert rig.ids(USER) == []
    assert asyncio.run(rig.conversations.get_conversation(USER, "old")) is None
    assert "old" not in rig.conversations._messages


def test_purge_removes_conversation_with_fragrances_part():
    rig = Rig()
    part = {
        "type": "data-fragrances",
        "data": {
            "v": 1,
            "kind": "results",
            "search_id": "a" * 32,
            "title": "Fragrance picks",
            "items": [{"id": "p1", "house": "Maison", "name": "Name"}],
        },
    }

    async def go():
        await rig.conversations.create_conversation(USER, OLD, conversation_id="old")
        await rig.conversations.append_message(
            USER,
            "old",
            ConversationMessage(
                id="m", role="assistant", text="", parts=(part,), created_at=OLD
            ),
        )
        return await rig.purge()

    purged = asyncio.run(go())

    assert purged.conversations == 1
    assert asyncio.run(rig.conversations.get_conversation(USER, "old")) is None
    assert "old" not in rig.conversations._messages


class PendingSearches:
    """The agent's pending garment searches: drops those older than asked."""

    def __init__(self, dropped=3, error=None):
        self.asked, self.dropped, self.error = [], dropped, error

    async def expire_pending(self, older_than):
        self.asked.append(older_than)
        if self.error is not None:
            raise self.error
        return self.dropped


def test_the_sweep_drops_pending_searches_past_the_retention():
    rig = Rig()
    pending = PendingSearches()
    rig.purge = PurgeExpired(
        conversations=rig.conversations,
        blobs=rig.blobs,
        studies=rig.studies,
        inbox=rig.inbox,
        clock=FakeClock(NOW),
        retention=RETENTION,
        pending=pending,
    )
    purged = asyncio.run(rig.purge())
    assert pending.asked == [NOW - RETENTION]
    assert purged.pending_searches == 3


def test_without_the_agent_no_pending_search_is_counted():
    assert asyncio.run(Rig().purge()).pending_searches == 0


# --- the closet

SWEEP_AT = NOW + timedelta(days=2)
# uploaded or made this shortly before the sweep, so too young for the day's rule
FRESH = SWEEP_AT - timedelta(hours=1)
ONE, TWO, THREE, FOUR = (f"{n}b6f7c1e-3a8e-4bb5-9a43-4f0cbb7d1f52" for n in range(1, 5))


class Closet:
    def __init__(self, store=None, files=None):
        self.store = store or InMemoryClosetStore()
        self.files = files or InMemoryClosetFiles()
        self.sweep = ClosetSweep(self.store, self.files)

    async def add(self, user_key, garment_id, reading="reserved", *, at=NOW, **more):
        """A garment made at `at`, with its photo still there."""
        garment = Garment(id=garment_id, created_at=at)
        await self.store.reserve(user_key, [garment], at.date(), daily=100, closet=200)
        if reading != "reserved":
            await self.store.mark_queued(user_key, [garment_id], at, timedelta())
        if reading not in ("reserved", "queued"):
            await self.store.mutate(
                user_key,
                {garment_id: lambda g: g.model_copy(update={"reading": reading})},
            )
        self.files.put_photo(user_key, garment_id, b"jpeg", uploaded_at=at)

    async def add_with_cutout(self, user_key, garment_id, *, at=NOW):
        await self.add(user_key, garment_id, "ready", at=at)
        await self.files.delete_photo(user_key, garment_id)
        path = self.files.put_cutout(user_key, garment_id, b"webp", uploaded_at=at)
        await self.store.mutate(
            user_key, {garment_id: lambda g: g.model_copy(update={"cutout": path})}
        )

    async def consent(self, user_key, keep):
        await self.store.change_settings(
            user_key, lambda s: s.model_copy(update={"keep_pictures": keep})
        )

    async def readings(self, user_key):
        return {g.id: g.reading for g in await self.store.garments(user_key)}

    async def cutouts(self, user_key):
        return {g.id: g.cutout for g in await self.store.garments(user_key)}


def test_sweep_removes_day_old_reservations():
    closet = Closet()

    async def go():
        await closet.add(USER, ONE)
        await closet.add(OTHER_USER, TWO, at=FRESH)
        deleted = await closet.sweep(SWEEP_AT)
        return deleted, await closet.readings(USER), await closet.readings(OTHER_USER)

    assert asyncio.run(go()) == (1, {}, {TWO: "reserved"})
    assert set(closet.files.photos) == {upload_path(OTHER_USER, TWO)}


def test_sweep_fails_day_old_queued_garments_and_deletes_their_photos():
    closet = Closet()

    async def go():
        await closet.add(USER, ONE, "queued")
        await closet.add(USER, TWO, "queued", at=FRESH)
        deleted = await closet.sweep(SWEEP_AT)
        return deleted, await closet.readings(USER)

    assert asyncio.run(go()) == (1, {ONE: "failed", TWO: "queued"})
    assert set(closet.files.photos) == {upload_path(USER, TWO)}


def test_sweep_deletes_a_day_old_upload_however_lately_it_was_queued():
    """Trying again restarts the wait, and must not keep the photo any longer."""
    closet = Closet()

    async def go():
        await closet.add(USER, ONE, "queued", at=FRESH)
        closet.files.put_photo(USER, ONE, b"jpeg")
        await closet.sweep(SWEEP_AT)
        return await closet.readings(USER)

    assert asyncio.run(go()) == {ONE: "failed"}
    assert closet.files.photos == {}


def test_sweep_keeps_a_young_upload_of_a_day_old_garment():
    """Reserved long ago, uploaded and queued just now: it is still to be read."""
    closet = Closet()

    async def go():
        await closet.add(USER, ONE)
        closet.files.put_photo(USER, ONE, b"jpeg", uploaded_at=FRESH)
        await closet.store.mark_queued(USER, [ONE], FRESH, timedelta())
        deleted = await closet.sweep(SWEEP_AT)
        return deleted, await closet.readings(USER)

    assert asyncio.run(go()) == (0, {ONE: "queued"})
    assert set(closet.files.photos) == {upload_path(USER, ONE)}


@pytest.mark.parametrize("reading", ["ready", "needs_retake", "failed"])
def test_sweep_deletes_the_photo_of_a_settled_garment_at_once(reading):
    closet = Closet()

    async def go():
        await closet.add(USER, ONE, reading, at=FRESH)
        await closet.sweep(SWEEP_AT)
        return await closet.readings(USER)

    assert asyncio.run(go()) == {ONE: reading}
    assert closet.files.photos == {}


def test_sweep_deletes_uploads_without_a_row():
    closet = Closet()
    stray = "closet-uploads/stray"

    async def go():
        await closet.add(USER, ONE, "queued", at=FRESH)
        # one forgotten long ago, one whose link was used just after "forget me"
        closet.files.put_photo(USER, TWO, b"jpeg")
        closet.files.put_photo(USER, THREE, b"jpeg", uploaded_at=FRESH)
        # this person's id under another's folder is nobody's garment
        closet.files.put_photo(OTHER_USER, ONE, b"jpeg", uploaded_at=FRESH)
        closet.files.photos[stray] = (b"jpeg", NOW)
        return await closet.sweep(SWEEP_AT)

    assert asyncio.run(go()) == 4
    assert set(closet.files.photos) == {upload_path(USER, ONE)}


@pytest.mark.parametrize("keep", [None, False], ids=["unanswered", "refused"])
def test_sweep_deletes_day_old_cutouts_without_consent_and_keeps_consented_ones(keep):
    closet = Closet()

    async def go():
        await closet.add_with_cutout(USER, ONE)
        await closet.add_with_cutout(USER, TWO, at=FRESH)
        await closet.add_with_cutout(OTHER_USER, THREE)
        if keep is not None:
            await closet.consent(USER, keep)
        await closet.consent(OTHER_USER, True)
        deleted = await closet.sweep(SWEEP_AT)
        return deleted, await closet.cutouts(USER), await closet.cutouts(OTHER_USER)

    deleted, mine, theirs = asyncio.run(go())

    assert deleted == 1
    assert mine == {ONE: None, TWO: cutout_path(USER, TWO)}
    assert theirs == {THREE: cutout_path(OTHER_USER, THREE)}
    assert set(closet.files.cutouts) == {
        cutout_path(USER, TWO),
        cutout_path(OTHER_USER, THREE),
    }


def test_sweep_deletes_day_old_cutouts_without_a_row_even_with_consent():
    closet = Closet()

    async def go():
        await closet.add_with_cutout(USER, ONE)
        await closet.consent(USER, True)
        closet.files.put_cutout(USER, TWO, b"webp")
        # a reading may still be writing this one
        closet.files.put_cutout(USER, THREE, b"webp", uploaded_at=FRESH)
        closet.files.put_cutout(OTHER_USER, ONE, b"webp")
        return await closet.sweep(SWEEP_AT)

    assert asyncio.run(go()) == 2
    assert set(closet.files.cutouts) == {
        cutout_path(USER, ONE),
        cutout_path(USER, THREE),
    }


def test_sweep_deletes_a_consented_day_old_cutout_its_garment_does_not_name():
    closet = Closet()

    async def go():
        await closet.consent(USER, True)
        # a reading that died after saving, then gave up
        await closet.add(USER, ONE, "failed")
        closet.files.put_cutout(USER, ONE, b"webp")
        # one that may still be recorded
        await closet.add(USER, TWO, "queued", at=FRESH)
        closet.files.put_cutout(USER, TWO, b"webp", uploaded_at=FRESH)
        await closet.sweep(SWEEP_AT)

    asyncio.run(go())

    assert set(closet.files.cutouts) == {cutout_path(USER, TWO)}


def test_sweep_removes_emptied_settings_once_their_day_is_over():
    closet = Closet()

    async def go():
        await closet.add(USER, ONE)
        await closet.add(OTHER_USER, TWO, at=SWEEP_AT)
        await closet.store.forget(USER)
        await closet.store.forget(OTHER_USER)
        await closet.sweep(SWEEP_AT)
        return await closet.store.purge_settings(SWEEP_AT.astimezone(UTC).date())

    # the sweep took the old row already, and today's is not yet due
    assert asyncio.run(go()) == 0
    assert set(closet.store._reserved) == {OTHER_USER}


class OnePathFails(InMemoryClosetFiles):
    def __init__(self, failing):
        super().__init__()
        self.failing = failing

    async def delete_photo(self, user_key, garment_id):
        if upload_path(user_key, garment_id) == self.failing:
            raise UpstreamError("secret blob detail")
        await super().delete_photo(user_key, garment_id)

    async def delete_cutout(self, user_key, garment_id):
        if cutout_path(user_key, garment_id) == self.failing:
            raise UpstreamError("secret blob detail")
        await super().delete_cutout(user_key, garment_id)


@pytest.mark.parametrize("path", [upload_path, cutout_path])
def test_a_file_that_fails_does_not_stop_the_others(path):
    closet = Closet(files=OnePathFails(path(USER, ONE)))

    async def go():
        for user_key, garment_id in ((USER, ONE), (OTHER_USER, TWO)):
            closet.files.put_photo(user_key, garment_id, b"jpeg")
            closet.files.put_cutout(user_key, garment_id, b"webp")
        return await closet.sweep(SWEEP_AT)

    with structlog.testing.capture_logs() as logs:
        assert asyncio.run(go()) == 3

    assert [*closet.files.photos, *closet.files.cutouts] == [path(USER, ONE)]
    assert [set(entry) for entry in logs] == [{"event", "error", "log_level"}]
    assert logs[0]["error"] == "UpstreamError"
    assert USER not in str(logs) and "secret" not in str(logs)


def _broken(*_args, **_kwargs):
    raise UpstreamError("secret detail")


async def _fails(*_args, **_kwargs):
    _broken()


@pytest.mark.parametrize(
    ("owner", "method", "left"),
    [
        # what each broken step leaves for the next run
        ("store", "stale", []),
        ("files", "uploads_before", ["photo"]),
        ("files", "delete_stray_uploads", ["stray"]),
        ("files", "cutouts_before", ["cutout"]),
        ("store", "purge_settings", []),
    ],
)
def test_a_step_that_fails_does_not_stop_the_others(owner, method, left):
    closet = Closet()

    async def go():
        closet.files.put_photo(USER, ONE, b"jpeg")
        closet.files.put_cutout(USER, TWO, b"webp")
        closet.files.photos["closet-uploads/stray"] = (b"jpeg", NOW)
        setattr(getattr(closet, owner), method, _fails)
        await closet.sweep(SWEEP_AT)

    asyncio.run(go())

    names = {
        "photo": upload_path(USER, ONE),
        "stray": "closet-uploads/stray",
        "cutout": cutout_path(USER, TWO),
    }
    assert [*closet.files.photos, *closet.files.cutouts] == [names[n] for n in left]


@pytest.mark.parametrize("method", ["garments", "settings", "mutate"])
def test_day_old_photos_go_even_when_the_rows_cannot_be_read(method):
    closet = Closet()

    async def go():
        await closet.add(USER, ONE, "queued")
        await closet.add_with_cutout(USER, TWO)
        setattr(closet.store, method, _fails)
        await closet.sweep(SWEEP_AT)

    asyncio.run(go())

    assert closet.files.photos == {}
    # without the settings nobody knows whether this picture may be deleted
    assert bool(closet.files.cutouts) == (method == "settings")


def test_a_closet_failure_does_not_stop_the_other_sweeps():
    rig = Rig()
    rig.seed()
    rig.inbox.stale = 3
    rig.purge = PurgeExpired(
        conversations=rig.conversations,
        blobs=rig.blobs,
        studies=rig.studies,
        inbox=rig.inbox,
        clock=FakeClock(NOW),
        retention=RETENTION,
        closet=_fails,
    )

    purged = asyncio.run(rig.purge())

    assert purged == Purged(conversations=2, files_failed=0, studies=0, selfies=3)


def test_the_closet_is_swept_even_when_another_sweep_fails():
    rig, closet = Rig(), Closet()
    rig.conversations.expired = _fails
    purge = PurgeExpired(
        conversations=rig.conversations,
        blobs=rig.blobs,
        studies=rig.studies,
        inbox=rig.inbox,
        clock=FakeClock(SWEEP_AT),
        retention=RETENTION,
        closet=closet.sweep,
    )
    closet.files.put_photo(USER, ONE, b"jpeg")

    with pytest.raises(UpstreamError):
        asyncio.run(purge())

    assert closet.files.photos == {}


def test_the_purge_counts_the_closet_files_it_deleted():
    rig, closet = Rig(), Closet()
    closet.files.put_photo(USER, ONE, b"jpeg")
    purge = PurgeExpired(
        conversations=rig.conversations,
        blobs=rig.blobs,
        studies=rig.studies,
        inbox=rig.inbox,
        clock=FakeClock(SWEEP_AT),
        retention=RETENTION,
        closet=closet.sweep,
    )

    assert asyncio.run(purge()).closet_files == 1
