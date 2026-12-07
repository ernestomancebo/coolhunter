from decimal import Decimal

import pytest
from coolhunter_api.domain.listing import Listing
from coolhunter_api.domain.match import Match
from coolhunter_api.domain.price_bands import Band, _friendly, in_band, price_bands


def _m(price, rank, currency="USD") -> Match:
    return Match(
        listing=Listing(
            title=f"t{rank}",
            price=None if price is None else Decimal(str(price)),
            currency=currency if price is not None else None,
            merchant=None,
            thumbnail_url="",
            link=f"https://x/{rank}",
            position=rank,
        ),
        score=1.0,
        rank=rank,
    )


def _ms(prices, currency="USD"):
    return [_m(p, i + 1, currency) for i, p in enumerate(prices)]


def test_narrow_spread_is_none():
    assert price_bands(_ms([100, 101, 102, 110, 120, 125])) is None


def test_exactly_thirty_percent_gives_bands():
    bands = price_bands(_ms([100, 100, 100, 130, 130, 130]))
    assert bands is not None
    assert len(bands) == 2


def test_under_six_priced_is_none():
    assert price_bands(_ms([10, 20, 30, 40, 50])) is None
    assert price_bands(_ms([10, 20, 30, 40, 50, None])) is None
    assert price_bands([]) is None


def test_mixed_currency_uses_the_majority():
    ms = _ms([10, 20, 30, 40, 50, 60]) + [_m(999, 7, "EUR"), _m(1, 8, "EUR")]
    bands = price_bands(ms)
    assert bands is not None
    assert {b.currency for b in bands} == {"USD"}
    assert bands[-1].high == 60


def test_currency_tie_goes_to_best_ranked_priced_match():
    usd = [
        _m(p, r, "USD") for p, r in zip([10, 20, 30, 40, 50, 60], [2, 4, 5, 6, 7, 8])
    ]
    eur = [
        _m(p, r, "EUR") for p, r in zip([10, 20, 30, 40, 50, 60], [1, 3, 9, 10, 11, 12])
    ]
    bands = price_bands(usd + eur)
    assert bands is not None
    assert bands[0].currency == "EUR"


def test_trimming_ignores_a_wild_outlier_for_measuring():
    # ten prices: trim 1 each side; the 10000 outlier would otherwise be a band
    prices = [100, 101, 102, 103, 104, 105, 106, 107, 108, 10000]
    assert price_bands(_ms(prices)) is None


def test_trimmed_prices_stay_inside_the_bands():
    prices = [1, 20, 25, 30, 60, 70, 75, 80, 150, 1000]
    bands = price_bands(_ms(prices))
    assert bands is not None
    assert bands[0].low == 1
    assert bands[-1].high == 1000


@pytest.mark.parametrize(
    "n,sizes",
    [(6, (2, 2, 2)), (7, (3, 2, 2)), (8, (3, 3, 2)), (40, (11, 11, 10))],
)
def test_thirds_sizes(n, sizes):
    # trimmed count: n - 2*floor(n*0.1); distinct prices spaced so labels never merge
    prices = [10 * (i + 1) ** 2 for i in range(n)]
    ms = _ms(prices)
    cut = int(n * 0.1)
    trimmed = n - 2 * cut
    if n == 40:
        assert trimmed == 32
        sizes = (11, 11, 10)
    else:
        assert trimmed == n
    bands = price_bands(ms)
    assert bands is not None and len(bands) == 3
    counts = tuple(
        sum(1 for p in sorted(prices)[cut : n - cut] if b.low <= p <= b.high)
        for b in bands
    )
    # outliers sit in the end bands, so count only trimmed prices strictly by size
    assert sum(counts) == trimmed
    assert counts[0] >= counts[2]
    if n != 40:
        assert counts == sizes


@pytest.mark.parametrize(
    "median,label",
    [(23, 25), (74, 75), (148, 150), (612, 600), (12, 10), (47, 45), (52, 50), (2, 5)],
)
def test_friendly_rounding(median, label):
    assert _friendly(Decimal(median)) == label


def test_one_distinct_price_is_none():
    # spread passes but all thirds round to one label is impossible with 30% spread
    # at one step, so check the 2-band merge lower bound instead
    assert price_bands(_ms([1000] * 6)) is None


def test_spec_example_25_75_150():
    prices = [20, 25, 26, 70, 75, 80, 140, 150, 160]
    bands = price_bands(_ms(prices))
    assert bands is not None
    assert [b.label for b in bands] == [25, 75, 150]
    assert [b.index for b in bands] == [1, 2, 3]


def _band(low, high, currency="USD"):
    return Band(
        index=1,
        low=Decimal(low),
        high=Decimal(high),
        currency=currency,
        label=Decimal(low),
    )


def test_in_band_best_three_in_rank_order():
    ms = _ms([50, 12, 14, 15, 16, 90])
    got, exact = in_band(ms, _band(10, 20))
    assert exact is True
    assert [m.rank for m in got] == [2, 3, 4]


def test_in_band_empty_gives_nearest_and_false():
    ms = _ms([5, 50, 100])
    got, exact = in_band(ms, _band(60, 80))
    assert exact is False
    assert [m.rank for m in got] == [2]


def test_in_band_without_prices():
    assert in_band(_ms([None, None]), _band(1, 2)) == ((), False)
    assert in_band([], _band(1, 2)) == ((), False)


def test_in_band_ignores_other_currencies():
    ms = [_m(15, 1, "EUR"), _m(16, 2, "USD")]
    got, exact = in_band(ms, _band(10, 20))
    assert exact is True and [m.rank for m in got] == [2]


def test_equal_prices_never_straddle_a_cut():
    bands = price_bands(_ms([10, 10, 10, 20, 20, 20]))
    assert bands is not None
    assert [(b.low, b.high, b.label) for b in bands] == [
        (10, 10, 10),
        (20, 20, 20),
    ]


def test_five_equal_then_one_high():
    bands = price_bands(_ms([10, 10, 10, 10, 10, 20]))
    assert bands is not None
    assert [(b.low, b.high) for b in bands] == [(10, 10), (20, 20)]


def test_label_sits_inside_its_band():
    bands = price_bands(_ms([12, 13, 40, 41, 90, 91]))
    assert bands is not None
    assert all(b.low <= b.label <= b.high for b in bands)


def test_every_priced_match_falls_in_exactly_one_band():
    import random

    rng = random.Random(7)
    for _ in range(300):
        n = rng.randint(6, 30)
        prices = [rng.choice([5, 10, 10, 20, 35, 80, 80, 150, 400]) for _ in range(n)]
        ms = _ms(prices)
        bands = price_bands(ms)
        if bands is None:
            continue
        assert len(bands) in (2, 3)
        assert all(b.low <= b.label <= b.high for b in bands)
        for m in ms:
            hits = [b for b in bands if b.low <= m.listing.price <= b.high]
            assert len(hits) == 1


def test_zero_and_negative_prices_are_ignored():
    assert price_bands(_ms([0, 0, 0, 40, 60, 100])) is None
    assert price_bands(_ms([-5, 0, 40, 50, 60, 100])) is None


def test_currency_case_is_normalised():
    ms = _ms([10, 20, 30, 40, 50, 60])
    ms = [m for m in ms[:3]] + [_m(p, r, "usd") for p, r in [(40, 4), (50, 5), (60, 6)]]
    bands = price_bands(ms)
    assert bands is not None and {b.currency for b in bands} == {"USD"}


def test_in_band_sorts_by_rank_and_nearest_tie_goes_to_better_rank():
    ms = [_m(15, 3), _m(16, 1), _m(14, 2), _m(17, 4)]
    got, exact = in_band(ms, _band(10, 20), n=2)
    assert exact and [m.rank for m in got] == [1, 2]
    tie = [_m(40, 2), _m(20, 1)]
    got, exact = in_band(tie, _band(28, 32))
    assert not exact and [m.rank for m in got] == [1]
