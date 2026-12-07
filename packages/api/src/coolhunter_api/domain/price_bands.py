from collections import Counter
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict, Field

from coolhunter_api.domain.match import Match

_MODEL = ConfigDict(frozen=True, extra="forbid")

_MIN_PRICED = 6
_TRIM = Decimal("0.1")
_MIN_SPREAD = Decimal("1.3")


class Band(BaseModel):
    model_config = _MODEL

    index: int = Field(ge=1, le=3)
    low: Decimal
    high: Decimal
    currency: str
    label: Decimal


def _step(price: Decimal) -> Decimal:
    if price < 100:
        return Decimal(5)
    if price < 200:
        return Decimal(10)
    if price < 500:
        return Decimal(25)
    return Decimal(50)


def _friendly(price: Decimal) -> Decimal:
    step = _step(price)
    rounded = (price / step).quantize(Decimal(1), rounding=ROUND_HALF_UP) * step
    return max(rounded, step)


def _median(prices: Sequence[Decimal]) -> Decimal:
    n = len(prices)
    mid = n // 2
    return prices[mid] if n % 2 else (prices[mid - 1] + prices[mid]) / 2


def _currency(match: Match) -> str:
    return str(match.listing.currency).upper()


def _usable(match: Match) -> bool:
    price = match.listing.price
    return price is not None and price > 0 and match.listing.currency is not None


def _price(match: Match) -> Decimal:
    return match.listing.price  # type: ignore[return-value]


def _main_currency(priced: Sequence[Match]) -> str:
    counts = Counter(_currency(m) for m in priced)
    top = max(counts.values())
    # ties go to the currency of the best-ranked priced Match
    best = sorted(priced, key=lambda m: m.rank)
    return next(_currency(m) for m in best if counts[_currency(m)] == top)


class _Group(NamedTuple):
    label: Decimal
    prices: tuple[Decimal, ...]


def _cuts(prices: Sequence[Decimal]) -> tuple[int, int]:
    """Cut positions near the thirds that never split equal prices."""
    n = len(prices)
    base, extra = divmod(n, 3)
    first = base + (1 if extra > 0 else 0)
    second = first + base + (1 if extra > 1 else 0)
    edges = [0] + [i for i in range(1, n) if prices[i] != prices[i - 1]] + [n]

    def snap(cut: int) -> int:
        return min(edges, key=lambda e: (abs(e - cut), e))

    return snap(first), snap(second)


def _label(prices: Sequence[Decimal]) -> Decimal:
    median = _median(prices)
    label = _friendly(median)
    # the label must sit inside its own band
    return label if prices[0] <= label <= prices[-1] else median


def price_bands(matches: Sequence[Match]) -> tuple[Band, ...] | None:
    """Offer up to three Price bands, or None when the prices do not spread.

    Equal prices never straddle a cut, so each price belongs to exactly one band;
    with only a few distinct prices this yields two bands (or None). A label is
    kept inside its own band, so bands never share a label and none need merging.
    """
    priced = [m for m in matches if _usable(m)]
    if not priced:
        return None
    currency = _main_currency(priced)
    prices = sorted(_price(m) for m in priced if _currency(m) == currency)
    n = len(prices)
    if n < _MIN_PRICED:
        return None
    cut = int(n * _TRIM)
    trimmed = prices[cut : n - cut]
    if trimmed[-1] < _MIN_SPREAD * trimmed[0]:
        return None

    c1, c2 = _cuts(trimmed)
    parts = [trimmed[:c1], trimmed[c1:c2], trimmed[c2:]]
    groups = [_Group(_label(part), tuple(part)) for part in parts if part]
    if len(groups) < 2:
        return None

    bands: list[Band] = []
    last = len(groups)
    for i, group in enumerate(groups, start=1):
        low = prices[0] if i == 1 else group.prices[0]
        high = prices[-1] if i == last else group.prices[-1]
        bands.append(
            Band(index=i, low=low, high=high, currency=currency, label=group.label)
        )
    return tuple(bands)


def in_band(
    matches: Sequence[Match], band: Band, n: int = 3
) -> tuple[tuple[Match, ...], bool]:
    ranked = sorted(matches, key=lambda m: m.rank)
    same = [m for m in ranked if _usable(m) and _currency(m) == band.currency.upper()]
    inside = [m for m in same if band.low <= _price(m) <= band.high]
    if inside:
        return tuple(inside[:n]), True
    if not same:
        return (), False

    def distance(m: Match) -> Decimal:
        price = _price(m)
        return band.low - price if price < band.low else price - band.high

    return (min(same, key=distance),), False
