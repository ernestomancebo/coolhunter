"""The Facts check: apply the Facts a message states, and say them back in one line.

A `profile` message goes through the Stylist, and whatever it decides to set,
confirm or forget is saved. Facts stated in any other message (a search, say)
are only offered for saving with offer_line; nothing is saved without a yes.

A budget stated without a currency ("under 80") takes the currency of the budget
already in the Profile, and the summary line says so. With no budget to take it
from, nothing is guessed: the budget waits in the Profile as a PendingBudget and
the reply asks ASK_CURRENCY. The next message that names a currency ("CAD",
"euros", "€") saves it; one that only says "$" or "dollars" is asked again.
Whether a message answers that question is decided by the caller (`currency_answer`).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.currency import named_currency
from coolhunter_api.application.phrasebook import AS_WRITTEN, Phrase, Phrasebook
from coolhunter_api.application.ports import (
    Clock,
    Intent,
    ProfileStore,
    StatedFacts,
    Stylist,
)
from coolhunter_api.domain.profile import PendingBudget, Profile

_MODEL = ConfigDict(frozen=True, extra="forbid")

# Profile.summary needs a time for the Facts it words; any time will do
_OFFERED_AT = datetime(2000, 1, 1, tzinfo=UTC)

ASK_CURRENCY = "Which currency is that in — USD, CAD, EUR or another?"
# what the IntentClassifier asks of a reply to ASK_CURRENCY: not a yes/no question
CURRENCY_ANSWER = "Does the user's reply name or point to a currency for the budget?"
NOT_A_CURRENCY = "That could be more than one currency."
# the fixed lines, and the words every wording of each must keep
PHRASES: tuple[Phrase, ...] = (
    Phrase(ASK_CURRENCY, ("currency", "USD", "CAD", "EUR")),
    Phrase(NOT_A_CURRENCY, ("more than one currency",)),
)


def apply_stated(profile: Profile, facts: StatedFacts, now: datetime) -> Profile:
    """Forget, then set, then confirm, all at `now`. Returns a new Profile.

    A budget without a currency takes the known budget's; with none known it
    waits for one as the Profile's pending_budget.
    """
    for kind in facts.forget:
        profile = profile.forget(kind)
        if kind == "fragrance":
            # "forget my fragrance" clears the stated scents with the quiz
            profile = profile.forget("scents")
    for garment_class in facts.forget_sizes:
        profile = profile.forget_size(garment_class)
    known = profile
    for fact in facts.facts(now, known=known):
        profile = profile.set(fact, now)
    budget = facts.budget
    if budget is not None and budget.currency is None and known.budget is None:
        profile = profile.await_currency(budget.pending(now))
    for kind in facts.confirm:
        profile = profile.confirm(kind, now)
    return profile


def summary_line(profile: Profile, reused_currency: str | None = None) -> str:
    """The Facts in one line, ending with an offer to change them.

    `reused_currency` says the budget took its currency from the earlier one.
    """
    summary = profile.summary()
    if not summary:
        return "I don't have any of your details yet."
    reused = (
        ""
        if reused_currency is None
        else f" I kept {reused_currency} from your earlier budget."
    )
    return f"Your profile: {summary}.{reused} Change any of that?"


def _pending_words(pending: PendingBudget) -> str:
    if pending.max_price is None:
        return "the middle price band"
    return f"under {format(pending.max_price, 'f')}"


def offer_line(facts: StatedFacts) -> str | None:
    """Offer to save the Facts a message stated; None when it stated none to set."""
    if not facts.sets_anything:
        return None
    profile = apply_stated(Profile(), facts, _OFFERED_AT)
    stated = [profile.summary()] if profile.summary() else []
    pending = profile.live_pending_budget(_OFFERED_AT)
    if pending is not None:
        stated.append(_pending_words(pending))
    return f"Want me to save {', '.join(stated)} to your profile?"


def settled_line(profile: Profile, now: datetime) -> str:
    """The Facts in one line after a reply that changed none, asking for what is missing.

    It never asks "Change any of that?": a "no, all good" would get the same
    question back, turn after turn.
    """
    summary = profile.summary()
    known = (
        f"Your profile: {summary}."
        if summary
        else "I don't have any of your details yet."
    )
    ask = missing_line(profile, lead="Next,", now=now)
    return known if ask is None else f"{known} {ask}"


def missing_line(
    profile: Profile,
    garment_class: str | None = None,
    lead: str = "One thing first:",
    *,
    now: datetime,
) -> str | None:
    """Ask in one line for the Facts a search can use and the Profile lacks, at
    `now` (a budget that waited too long for its currency is asked for again).

    Size (for `garment_class` when given), budget and exact-or-style. A missing
    Palette never blocks, so it is never asked for here.
    """
    wanted: list[str] = []
    if garment_class is not None and profile.size_for(garment_class) is None:
        wanted.append(f"your {garment_class} size")
    elif garment_class is None and not profile.sizes:
        wanted.append("your size")
    if profile.budget is None and profile.live_pending_budget(now) is not None:
        wanted.append("which currency your budget is in")
    elif profile.budget is None:
        wanted.append("your budget")
    if profile.match is None:
        wanted.append("whether you want the exact item or the same style")
    if not wanted:
        return None
    if len(wanted) == 1:
        asked = wanted[0]
    elif len(wanted) == 2:
        asked = " and ".join(wanted)
    else:
        asked = ", ".join(wanted[:-1]) + ", and " + wanted[-1]
    return f"{lead} tell me {asked}."


class FactsResult(BaseModel):
    model_config = _MODEL

    text: str
    profile: Profile
    changed: bool


def _facts_of(profile: Profile) -> Profile:
    return profile.model_copy(update={"pending_budget": None})


class FactsTurn:
    """One `profile` message: the Stylist answers, its changes are saved.

    While a budget waits for its currency, a message that only answers with a
    currency (the Router read no Facts in it) is handled here without the agent.
    `changed` is about the Facts: a budget put on hold is not shown as a change.
    """

    def __init__(
        self,
        profiles: ProfileStore,
        agent: Stylist,
        clock: Clock,
        phrases: Phrasebook = AS_WRITTEN,
    ) -> None:
        self._profiles = profiles
        self._agent = agent
        self._clock = clock
        self._say = phrases.say

    async def __call__(
        self,
        user_key: str,
        text: str,
        intent: Intent,
        currency_answer: bool = False,
    ) -> FactsResult:
        now = self._clock.now()
        before = await self._profiles.load(user_key)
        pending = before.live_pending_budget(now)
        if pending is not None and intent.facts.is_empty and currency_answer:
            return await self._currency_answer(user_key, before, pending, text, now)
        reply = await self._agent.reply(profile=before, text=text, intent=intent)
        code = named_currency(text)

        def apply(latest: Profile) -> Profile:
            # the model call is done: only the typed edit meets the latest profile
            result = apply_stated(latest.without_expired_pending(now), reply.facts, now)
            if (
                pending is not None
                and result.pending_budget == pending
                and code is not None
            ):
                result = result.set(pending.with_currency(code, now), now)
            return result

        after = await self._save(user_key, before, apply)
        changed = _facts_of(after) != _facts_of(before)
        waiting = after.live_pending_budget(now)
        if waiting is not None and waiting != pending:
            return FactsResult(
                text=f"{reply.text} {self._say(ASK_CURRENCY)}",
                profile=after,
                changed=changed,
            )
        stated = reply.facts.budget
        reused = (
            after.budget.currency
            if stated is not None
            and stated.currency is None
            and after.budget is not None
            else None
        )
        closing = summary_line(after, reused) if changed else settled_line(after, now)
        return FactsResult(
            text=f"{reply.text} {closing}",
            profile=after,
            changed=changed,
        )

    async def _currency_answer(
        self,
        user_key: str,
        before: Profile,
        pending: PendingBudget,
        text: str,
        now: datetime,
    ) -> FactsResult:
        code = named_currency(text)
        if code is None:
            return FactsResult(
                text=f"{self._say(NOT_A_CURRENCY)} {self._say(ASK_CURRENCY)}",
                profile=before,
                changed=False,
            )
        after = await self._save(
            user_key,
            before,
            lambda latest: latest.set(pending.with_currency(code, now), now),
        )
        return FactsResult(
            text=f"Got it, {code}. {summary_line(after)}", profile=after, changed=True
        )

    async def _save(
        self, user_key: str, before: Profile, edit: Callable[[Profile], Profile]
    ) -> Profile:
        """Apply `edit` to the latest profile; nothing is written when it changes
        nothing against what was read."""
        if edit(before) == before:
            return before
        return await self._profiles.mutate(user_key, edit)
