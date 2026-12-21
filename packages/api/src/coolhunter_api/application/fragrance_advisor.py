"""The shopper's fragrance discovery: one request, at most three provider calls.

Privacy: nothing here logs or traces, and no error raised here carries a note,
a name or an id. Only notes, enums and provider ids reach the provider, never
a user key or a profile.
"""

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.ports import Clock
from coolhunter_api.application.ports import (
    FragranceDiscovery as FragranceDiscoveryPort,
)
from coolhunter_api.domain.fragrance import (
    FragranceComparison,
    FragranceGender,
    FragranceLookup,
    FragranceOccasion,
    FragranceProfile,
    FragranceRef,
    FragranceSeason,
    FragranceSteer,
    matches_fragrance,
)
from coolhunter_api.domain.fragrance_quiz import Favorite, normalize
from coolhunter_api.domain.fragrance_ranking import FragranceMatch
from coolhunter_api.domain.fragrance_taste import (
    FragranceTaste,
    avoided_in,
    follow_provider,
    projection_label,
    rank_discovery,
)
from coolhunter_api.domain.profile import Profile
from coolhunter_api.platform.errors import (
    FragranceCatalogUnavailable,
    FragranceNotInIndex,
    FragranceQueryRejected,
)

_MODEL = ConfigDict(frozen=True, extra="forbid")

# provider calls one advise or inspect may make, favourite lookups included
CALL_BUDGET = 3
# what the provider takes per call
_MOST_NOTES = 8
_MOST_LIKES = 6
# candidates asked for, so that local drops still leave enough to show
_CANDIDATES = 15
_SHOWN = 6
_ALTERNATIVES = 5
# compare takes 2 to 4: the seed and three alternatives
_COMPARED_ALTERNATIVES = 3

Question = Literal["scents", "occasion"]


class FragranceRequest(BaseModel):
    """One discovery request, as the tool layer understood it.

    `asked` lists the cold-start questions already put to the person for this
    request (answered or declined), so none is asked twice.
    """

    model_config = _MODEL

    mode: Literal["recommend", "search", "similar", "alternatives"]
    description: str | None = None
    liked_notes: tuple[str, ...] = ()
    avoided_notes: tuple[str, ...] = ()
    occasion: FragranceOccasion | None = None
    season: FragranceSeason | None = None
    audience: FragranceGender | None = None
    like: FragranceRef | None = None
    steer: FragranceSteer | None = None
    scope: Literal["self", "other"] = "self"
    asked: tuple[Question, ...] = ()


class RankedFragrance(BaseModel):
    model_config = _MODEL
    profile: FragranceProfile
    reasons: tuple[str, ...]
    projection_label: str | None


class FragranceAnswer(BaseModel):
    model_config = _MODEL
    status: Literal[
        "results",
        "fragrance_free",
        "not_in_index",
        "other_version",
        "unavailable",
        "needs_question",
    ]
    items: tuple[RankedFragrance, ...] = ()
    taste_used: tuple[str, ...] = ()
    generic: bool = False
    relaxed: bool = False
    question: Question | None = None
    # the taste had notes, occasions or favourites and no pick shows any of them
    nothing_matched: bool = False


class InspectedFragrance(BaseModel):
    """One named fragrance, looked up.

    "assumed_concentration": a bare name the provider resolved to one
    concentration, not the person's choice. "other_version": the provider lacks
    the concentration asked for, and this is another one to offer.
    "not_looked_up": the call budget ran out before it.
    """

    model_config = _MODEL
    status: Literal[
        "found",
        "assumed_concentration",
        "other_version",
        "not_in_index",
        "not_looked_up",
    ]
    profile: FragranceProfile | None = None
    projection_label: str | None = None
    # where it clashes with the saved taste, in words
    conflicts: tuple[str, ...] = ()
    # part of the comparison (an assumed concentration is compared, and flagged)
    in_comparison: bool = False


class FragranceInspection(BaseModel):
    model_config = _MODEL
    status: Literal["results", "unavailable"]
    items: tuple[InspectedFragrance, ...] = ()
    comparison: FragranceComparison | None = None


class CallBudgetSpent(Exception):
    """The provider calls left are too few for this request; none was made for it."""


class NeedsAFragrance(ValueError):
    """Similar and alternatives were asked for without a fragrance."""


class CallBudget:
    """The provider calls left. One per request by default; a caller that makes
    several requests in one turn passes the same budget to each."""

    def __init__(self, left: int = CALL_BUDGET) -> None:
        self.left = left

    def need(self, calls: int) -> None:
        """Refuse, before any call, a request that needs more than is left."""
        if self.left < calls:
            raise CallBudgetSpent()

    def spend(self) -> None:
        self.need(1)
        self.left -= 1


class _Stop(Exception):
    """Ends a request early with an answer."""

    def __init__(self, answer: FragranceAnswer) -> None:
        super().__init__()
        self.answer = answer


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _ranked(matches: Sequence[FragranceMatch]) -> tuple[RankedFragrance, ...]:
    return tuple(
        RankedFragrance(
            profile=m.fragrance,
            reasons=m.reasons,
            projection_label=projection_label(m.fragrance.projection),
        )
        for m in matches
    )


def _nothing_matched(taste: FragranceTaste, matches: Sequence[FragranceMatch]) -> bool:
    wanted = taste.liked_notes or taste.occasions or taste.favourites
    return bool(matches) and bool(wanted) and all(m.score == 0 for m in matches)


def _notes(values: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(n for n in (normalize(v) for v in values) if n))


class FragranceAdvisor:
    def __init__(self, discovery: FragranceDiscoveryPort, clock: Clock) -> None:
        self._discovery = discovery
        self._clock = clock

    # --- discovery ------------------------------------------------------------

    async def advise(
        self,
        request: FragranceRequest,
        profile: Profile,
        budget: CallBudget | None = None,
    ) -> FragranceAnswer:
        """Discovery for a request.

        Raises FragranceQueryRejected, with nothing sent, when an input exceeds
        what the provider takes: checked first for the avoided notes that must
        all be sent (the request's and the stated scents'), which are never
        trimmed; the port checks the rest. The error carries no input.
        Raises NeedsAFragrance for similar or alternatives with none named, and
        CallBudgetSpent, with nothing sent, when `budget` (a fresh one by
        default) has too few calls left for the request.
        """
        try:
            return await self._advise(request, profile, budget or CallBudget())
        except _Stop as stop:
            return stop.answer
        except FragranceNotInIndex:
            return FragranceAnswer(status="not_in_index")
        except FragranceCatalogUnavailable:
            return FragranceAnswer(status="unavailable")

    async def _advise(
        self, request: FragranceRequest, profile: Profile, calls: CallBudget
    ) -> FragranceAnswer:
        own = request.scope == "self"
        saved = (
            FragranceTaste.from_profile(profile, ()) if own else FragranceTaste.empty()
        )
        if saved.fragrance_free:
            return FragranceAnswer(status="fragrance_free")
        if request.mode in ("similar", "alternatives") and request.like is None:
            raise NeedsAFragrance("similar and alternatives need a fragrance")

        question = self._question(request, saved)
        if question is not None:
            return FragranceAnswer(status="needs_question", question=question)

        avoided_sent = self._avoided_to_send(request, saved)
        # the named fragrance's lookup and the main call; compare is optional
        like = request.like
        looked_up = (
            like is not None and request.mode != "search" and like.provider_id is None
        )
        calls.need(2 if looked_up else 1)
        used: list[str] = []
        if not own:
            used.append("this request only (for someone else)")
        elif saved.source == "quiz":
            used.append("your fragrance quiz")
        elif saved.source == "scents":
            used.append("the scents you told us")
        if request.liked_notes or request.avoided_notes:
            used.append("this request's notes")
        if request.occasion is not None:
            used.append("this request's occasion")

        seed_id: str | None = None
        seed: FragranceProfile | None = None
        # a search filters by its own terms: a named fragrance has no part in it
        if request.like is not None and request.mode != "search":
            seed_id, seed = await self._seed(request.like, calls, used)

        main_calls = 2 if request.mode == "alternatives" else 1
        likes: list[str] = [seed_id] if seed_id and request.mode == "recommend" else []
        favourites: tuple[FragranceProfile, ...] = ()
        skip_ids: set[str] = set()
        skip_names: list[FragranceRef] = []
        if own and profile.fragrance is not None:
            answers = profile.fragrance.preferences.answers
            # favourites are never offered back, resolved or not
            skip_ids = {f.provider_id for f in answers.favourites if f.provider_id}
            skip_names = [
                FragranceRef(name=f.label)
                for f in answers.favourites
                if f.provider_id is None
            ]
            if request.mode in ("recommend", "search"):
                favourites, favourite_likes = await self._favourites(
                    answers.favourites,
                    calls,
                    main_calls,
                    request.mode == "recommend",
                    used,
                )
                likes.extend(favourite_likes)

        taste = (
            FragranceTaste.from_profile(profile, favourites)
            if own
            else FragranceTaste.empty()
        ).with_request(
            liked_notes=request.liked_notes,
            avoided_notes=request.avoided_notes,
            occasion=request.occasion,
        )

        def allowed(candidate: FragranceProfile) -> bool:
            if candidate.id in skip_ids or candidate.id == seed_id:
                return False
            if any(matches_fragrance(candidate, ref) for ref in skip_names):
                return False
            return seed is None or not matches_fragrance(
                candidate, FragranceRef(name=seed.name, house=seed.house)
            )

        if request.mode in ("recommend", "search"):
            if request.mode == "recommend":
                calls.spend()
                page = await self._discovery.recommend(
                    likes=list(dict.fromkeys(likes))[:_MOST_LIKES],
                    liked_notes=list(taste.liked_notes[:_MOST_NOTES]),
                    avoided_notes=avoided_sent,
                    gender=request.audience,
                    season=request.season,
                    occasion=request.occasion,
                    limit=_CANDIDATES,
                )
            else:
                calls.spend()
                page = await self._discovery.search(
                    query=request.description,
                    notes_include=_notes(request.liked_notes)[:_MOST_NOTES],
                    notes_exclude=avoided_sent,
                    gender=request.audience,
                    season=request.season,
                    occasion=request.occasion,
                    limit=_CANDIDATES,
                )
            candidates = tuple(p for p in page.items if allowed(p))
            matches = rank_discovery(taste, candidates, limit=_SHOWN)
            return FragranceAnswer(
                status="results",
                items=_ranked(matches),
                taste_used=tuple(used),
                generic=page.generic,
                relaxed=page.relaxed,
                nothing_matched=_nothing_matched(taste, matches),
            )

        if seed_id is None:
            raise NeedsAFragrance("similar and alternatives need a fragrance")
        if request.mode == "similar":
            calls.spend()
            page = await self._discovery.similar(
                seed_id,
                steer=request.steer,
                gender=request.audience,
                limit=_CANDIDATES,
            )
            candidates = tuple(p for p in page.items if allowed(p))
            matches = follow_provider(taste, candidates, seed=seed, limit=_SHOWN)
            return FragranceAnswer(
                status="results",
                items=_ranked(matches),
                taste_used=tuple(used),
                generic=page.generic,
                relaxed=page.relaxed,
                nothing_matched=_nothing_matched(taste, matches),
            )

        calls.spend()
        alternatives = await self._discovery.alternatives(seed_id, limit=_ALTERNATIVES)
        picked = [a for a in alternatives if a.profile_id != seed_id][
            :_COMPARED_ALTERNATIVES
        ]
        profiles: dict[str, FragranceProfile] = {}
        if picked and calls.left > 0:
            # the alternatives carry no notes: compare fetches what they verifiably hold
            # a failed compare leaves the bare alternatives, still filtered below
            calls.spend()
            try:
                comparison = await self._discovery.compare(
                    [seed_id, *(a.profile_id for a in picked)]
                )
            except FragranceNotInIndex, FragranceCatalogUnavailable:
                comparison = None
            if comparison is not None:
                profiles = {p.id: p for p in comparison.perfumes}
            if seed is None:
                seed = profiles.get(seed_id)
        candidates = tuple(
            p
            for p in (
                profiles.get(a.profile_id)
                or FragranceProfile(id=a.profile_id, house=a.house, name=a.name)
                for a in picked
            )
            if allowed(p)
        )
        matches = follow_provider(taste, candidates, seed=seed, limit=_SHOWN)
        return FragranceAnswer(
            status="results",
            items=_ranked(matches),
            taste_used=tuple(used),
            nothing_matched=_nothing_matched(taste, matches),
        )

    @staticmethod
    def _question(request: FragranceRequest, saved: FragranceTaste) -> Question | None:
        """The cold-start question to ask, if the request has nothing to go on."""
        if request.mode not in ("recommend", "search"):
            return None
        if not saved.is_empty or request.like is not None:
            return None
        if request.liked_notes or request.avoided_notes:
            return None
        if "scents" not in request.asked:
            return "scents"
        if request.occasion is None and "occasion" not in request.asked:
            return "occasion"
        return None

    @staticmethod
    def _avoided_to_send(request: FragranceRequest, saved: FragranceTaste) -> list[str]:
        """The avoided notes for the provider.

        The request's and the stated scents' notes are all sent, or the request
        is rejected: they are never trimmed. A quiz class is expanded to its
        terms, which fill the room left; every term is still enforced locally,
        so a candidate carrying one is dropped whether or not it was sent.
        """
        liked_now = set(_notes(request.liked_notes))
        explicit = _notes(request.avoided_notes)
        if saved.source == "scents":
            explicit += [n for n in saved.avoided_notes if n not in liked_now]
        explicit = list(dict.fromkeys(explicit))
        if len(explicit) > _MOST_NOTES:
            raise FragranceQueryRejected()
        if saved.source == "quiz":
            room = _MOST_NOTES - len(explicit)
            expansion = [
                n
                for n in saved.avoided_notes
                if n not in liked_now and n not in explicit
            ]
            explicit += expansion[:room]
        return explicit

    async def _seed(
        self, like: FragranceRef, calls: CallBudget, used: list[str]
    ) -> tuple[str, FragranceProfile | None]:
        """The provider id of the fragrance the request names, and its profile if fetched."""
        used.append("the fragrance you named")
        if like.provider_id is not None:
            return like.provider_id, None
        calls.spend()
        lookup = await self._discovery.get(like)
        if lookup.profile is None or lookup.status == "not_found":
            raise _Stop(FragranceAnswer(status="not_in_index"))
        if lookup.status == "other_version":
            raise _Stop(
                FragranceAnswer(
                    status="other_version",
                    items=_ranked(
                        (FragranceMatch(fragrance=lookup.profile, score=0, reasons=()),)
                    ),
                )
            )
        if lookup.status == "assumed_concentration":
            used.append("the named fragrance in a concentration the index chose")
        return lookup.profile.id, lookup.profile

    async def _favourites(
        self,
        favourites: Sequence[Favorite],
        calls: CallBudget,
        main_calls: int,
        as_likes: bool,
        used: list[str],
    ) -> tuple[tuple[FragranceProfile, ...], list[str]]:
        """The quiz favourites that fit the call budget: profiles to rank with, ids as likes.

        A favourite with a provider id is looked up when the budget allows (its
        profile ranks), and dropped from the likes when the index does not have
        it; past the budget it is a like without a call. A favourite saved by
        name only is used only when the index has exactly that fragrance: never
        guessed.
        Lookups come in quiz order, those saved by name first when they are
        needed as likes.
        """
        saved = list(favourites)
        if as_likes:
            saved.sort(key=lambda f: f.provider_id is not None)
        likes: list[str] = []
        resolved: list[FragranceProfile] = []
        used_count = left_out = unmatched = 0
        for favourite in saved:
            free = as_likes and favourite.provider_id is not None
            if calls.left <= main_calls:
                # an id saved by the quiz is a like without a call; a name is not
                if free and favourite.provider_id:
                    likes.append(favourite.provider_id)
                    used_count += 1
                else:
                    left_out += 1
                continue
            calls.spend()
            ref = (
                FragranceRef(provider_id=favourite.provider_id)
                if favourite.provider_id
                else FragranceRef(name=favourite.label)
            )
            try:
                lookup: FragranceLookup | None = await self._discovery.get(ref)
            except FragranceNotInIndex, FragranceQueryRejected:
                lookup = None
            except FragranceCatalogUnavailable:
                # unverified, not refuted: a saved id still goes as a like
                if free and favourite.provider_id:
                    likes.append(favourite.provider_id)
                    used_count += 1
                else:
                    unmatched += 1
                continue
            if lookup is not None and lookup.status == "found" and lookup.profile:
                resolved.append(lookup.profile)
                used_count += 1
                if as_likes:
                    likes.append(lookup.profile.id)
            else:
                # not found, or not exactly this fragrance: never a like
                unmatched += 1
        if used_count:
            used.append(f"{used_count} of your favourites")
        if left_out:
            used.append(f"{_plural(left_out, 'favourite')} left out: call limit")
        if unmatched:
            used.append(f"{_plural(unmatched, 'favourite')} not matched")
        return tuple(resolved), likes

    # --- lookup and compare ---------------------------------------------------

    async def inspect(
        self,
        refs: Sequence[FragranceRef],
        compare: bool,
        profile: Profile,
        budget: CallBudget | None = None,
    ) -> FragranceInspection:
        """Look named fragrances up, and compare them when asked.

        Always allowed, fragrance-free or not. A name is resolved to a provider
        id first. Compared: exact matches, refs given by id, and a bare name's
        concentration as the provider assumed it (flagged as such); never
        another version than the one asked for. Each compared item says so.
        Raises CallBudgetSpent, with nothing sent, when `budget` (a fresh one
        by default) has no call left.
        """
        calls = budget or CallBudget()
        calls.need(1)
        try:
            return await self._inspect(refs, compare, profile, calls)
        except FragranceCatalogUnavailable:
            return FragranceInspection(status="unavailable")

    async def _inspect(
        self,
        refs: Sequence[FragranceRef],
        compare: bool,
        profile: Profile,
        calls: CallBudget,
    ) -> FragranceInspection:
        taste = FragranceTaste.from_profile(profile, ())
        reserve = 1 if compare and len(refs) >= 2 else 0
        items: list[InspectedFragrance] = [
            InspectedFragrance(status="not_looked_up") for _ in refs
        ]

        async def look_up(index: int) -> None:
            calls.spend()
            try:
                lookup = await self._discovery.get(refs[index])
            except FragranceNotInIndex:
                items[index] = InspectedFragrance(status="not_in_index")
                return
            if lookup.profile is None or lookup.status == "not_found":
                items[index] = InspectedFragrance(status="not_in_index")
                return
            items[index] = self._inspected(lookup.status, lookup.profile, taste)

        for index, ref in enumerate(refs):
            # with compare, a ref by id is filled from the comparison when it runs
            if compare and ref.provider_id is not None:
                continue
            if calls.left > reserve:
                await look_up(index)

        comparison = None
        ids: list[str] = []
        if compare:
            for ref, item in zip(refs, items, strict=True):
                if ref.provider_id is not None:
                    ids.append(ref.provider_id)
                elif (
                    item.status in ("found", "assumed_concentration")
                    and item.profile is not None
                ):
                    # the provider's own concentration is compared, and flagged
                    ids.append(item.profile.id)
            ids = list(dict.fromkeys(ids))[:4]
            if len(ids) >= 2 and calls.left > 0:
                calls.spend()
                try:
                    comparison = await self._discovery.compare(ids)
                except FragranceNotInIndex:
                    comparison = None
        compared = {p.id: p for p in comparison.perfumes} if comparison else {}
        for index, ref in enumerate(refs):
            item = items[index]
            if ref.provider_id is not None and compare:
                found_profile = compared.get(ref.provider_id)
                if found_profile is not None:
                    item = self._inspected("found", found_profile, taste)
                elif comparison is not None and ref.provider_id in ids:
                    item = InspectedFragrance(status="not_in_index")
                elif calls.left > 0:
                    # no comparison covered it: look it up instead
                    await look_up(index)
                    continue
            if item.profile is not None and item.profile.id in compared:
                item = item.model_copy(update={"in_comparison": True})
            items[index] = item
        return FragranceInspection(
            status="results", items=tuple(items), comparison=comparison
        )

    @staticmethod
    def _inspected(
        status: Literal["found", "assumed_concentration", "other_version"],
        found_profile: FragranceProfile,
        taste: FragranceTaste,
    ) -> InspectedFragrance:
        conflicts: list[str] = []
        if taste.fragrance_free:
            conflicts.append("You said you prefer fragrance-free.")
        avoided = avoided_in(found_profile, taste)[:3]
        if avoided:
            listed = (
                avoided[0]
                if len(avoided) == 1
                else f"{', '.join(avoided[:-1])} and {avoided[-1]}"
            )
            conflicts.append(f"Has {listed}, which you avoid.")
        return InspectedFragrance(
            status=status,
            profile=found_profile,
            projection_label=projection_label(found_profile.projection),
            conflicts=tuple(conflicts),
        )
