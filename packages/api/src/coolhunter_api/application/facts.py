"""The Facts check: apply the Facts a message states, and say them back in one line.

A `profile` message goes through the Facts agent, and whatever it decides to set,
confirm or forget is saved. Facts stated in any other message (a search, say)
are only offered for saving with offer_line; nothing is saved without a yes.
"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict

from coolhunter_api.application.ports import (
    Clock,
    FactsAgent,
    Intent,
    ProfileStore,
    StatedFacts,
)
from coolhunter_api.domain.profile import Profile

_MODEL = ConfigDict(frozen=True, extra="forbid")

# Profile.summary needs a time for the Facts it words; any time will do
_OFFERED_AT = datetime(2000, 1, 1, tzinfo=UTC)


def apply_stated(profile: Profile, facts: StatedFacts, now: datetime) -> Profile:
    """Forget, then set, then confirm, all at `now`. Returns a new Profile."""
    for kind in facts.forget:
        profile = profile.forget(kind)
    for garment_class in facts.forget_sizes:
        profile = profile.forget_size(garment_class)
    for fact in facts.facts(now, known=profile):
        profile = profile.set(fact, now)
    for kind in facts.confirm:
        profile = profile.confirm(kind, now)
    return profile


def summary_line(profile: Profile) -> str:
    """The Facts in one line, ending with an offer to change them."""
    summary = profile.summary()
    if not summary:
        return "I don't have any of your details yet."
    return f"Your profile: {summary}. Change any of that?"


def offer_line(facts: StatedFacts) -> str | None:
    """Offer to save the Facts a message stated; None when it stated none to set."""
    if not facts.sets_anything:
        return None
    stated = apply_stated(Profile(), facts, _OFFERED_AT).summary()
    return f"Want me to save {stated} to your profile?"


def missing_line(profile: Profile, garment_class: str | None = None) -> str | None:
    """Ask in one line for the Facts a search can use and the Profile lacks.

    Size (for `garment_class` when given), budget and exact-or-style. A missing
    Palette never blocks, so it is never asked for here.
    """
    wanted: list[str] = []
    if garment_class is not None and profile.size_for(garment_class) is None:
        wanted.append(f"your {garment_class} size")
    elif garment_class is None and not profile.sizes:
        wanted.append("your size")
    if profile.budget is None:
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
    return f"One thing first: tell me {asked}."


class FactsResult(BaseModel):
    model_config = _MODEL

    text: str
    profile: Profile
    changed: bool


class FactsTurn:
    """One `profile` message: the Facts agent answers, its changes are saved."""

    def __init__(self, profiles: ProfileStore, agent: FactsAgent, clock: Clock) -> None:
        self._profiles = profiles
        self._agent = agent
        self._clock = clock

    async def __call__(self, user_key: str, text: str, intent: Intent) -> FactsResult:
        before = await self._profiles.load(user_key)
        reply = await self._agent.reply(profile=before, text=text, intent=intent)
        after = apply_stated(before, reply.facts, self._clock.now())
        changed = after != before
        if changed:
            await self._profiles.save(user_key, after)
        return FactsResult(
            text=f"{reply.text} {summary_line(after)}", profile=after, changed=changed
        )
