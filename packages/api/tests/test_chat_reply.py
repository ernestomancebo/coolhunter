"""The chat renderer: agent text plus stored Listings and Price bands, one message."""

from datetime import UTC, datetime
from decimal import Decimal

from coolhunter_api.application.ports import AgentReply, ConversationState
from coolhunter_api.domain.conversation import StoredGarment, StoredListing
from coolhunter_api.entrypoints.chat_reply import render

T0 = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
WIDE = [20, 30, 45, 60, 80, 110, 150, 210]


def listing(garment_id, rank, price=40, link=None, title=None, currency="USD"):
    return StoredListing(
        id=f"{garment_id}-{rank}",
        title=title or f"Item {garment_id}-{rank}",
        price=Decimal(price) if price is not None else None,
        currency=currency if price is not None else None,
        merchant="Shop",
        link=link or f"https://shop.example/{garment_id}/{rank}",
        rank=rank,
        score=None,
    )


def state(rows_by_garment, class_name="top"):
    garments = tuple(
        StoredGarment(
            id=gid,
            person_label="Person 1",
            class_name=class_name,
            description="white shirt",
            status="found" if rows else "not_found",
            listing_ids=tuple(x.id for x in rows),
        )
        for gid, rows in rows_by_garment.items()
    )
    listings = {x.id: x for rows in rows_by_garment.values() for x in rows}
    return ConversationState(
        session=1,
        garments=garments,
        listings=listings,
        messages=(),
        corrections=(),
        budget=None,
        updated_at=T0,
    )


def wide(garment_id=1):
    return [listing(garment_id, r, p) for r, p in enumerate(WIDE, start=1)]


def test_text_then_listing_lines_with_safe_links():
    s = state({1: wide()})
    text = render(AgentReply(text="Here are the best.", listing_ids=("1-1", "1-2")), s)
    assert text == (
        "Here are the best.\n\n"
        "Item 1-1, 20 USD, Shop\nhttps://shop.example/1/1\n\n"
        "Item 1-2, 30 USD, Shop\nhttps://shop.example/1/2"
    )


def test_unknown_and_repeated_ids_are_ignored():
    s = state({1: wide()})
    text = render(AgentReply(text="Look.", listing_ids=("9-9", "1-1", "1-1")), s)
    assert text.count("https://") == 1 and "9-9" not in text


def test_unsafe_link_drops_the_entry():
    rows = [
        listing(1, 1, link="http://plain.example/x"),
        listing(1, 2, link="javascript:alert(1)"),
        listing(1, 3),
    ]
    text = render(
        AgentReply(text="Look.", listing_ids=("1-1", "1-2", "1-3")), state({1: rows})
    )
    assert "Item 1-1" not in text and "Item 1-2" not in text
    assert "https://shop.example/1/3" in text


def test_agent_text_is_plain_one_line_without_urls():
    s = state({1: wide()})
    text = render(AgentReply(text="See\nhttps://evil.example/x  now"), s)
    assert text == "See now"


def test_note_comes_first():
    s = state({1: wide()})
    text = render(AgentReply(text="Found it."), s, note="I used the first photo.")
    assert text == "I used the first photo. Found it."


def test_whole_message_is_capped_dropping_whole_entries():
    long_title = "T" * 100
    rows = [
        listing(1, r, link=f"https://shop.example/{'p' * 150}/{r}", title=long_title)
        for r in range(1, 10)
    ]
    reply = AgentReply(text="x" * 700, listing_ids=tuple(x.id for x in rows))
    text = render(reply, state({1: rows}))
    assert len(text) <= 1500
    links = [line for line in text.split("\n") if line.startswith("https://")]
    assert links and all(
        line.endswith(tuple(f"/{r}" for r in range(1, 10))) for line in links
    )
    assert len(links) < 9


def test_band_line_comes_from_the_store_not_the_agent_text():
    s = state({1: wide()})
    reply = AgentReply(text="Pick a budget: around $999 or 5 USD, or 1, 2 or 3.")
    text = render(reply, s, banded=(1,))
    assert "$999" not in text and "5 USD" not in text
    assert "1, 2 or 3" in text
    assert text.endswith(
        "Budget for top (Person 1): 1) around $30  2) around $80  3) around $180"
        " — reply with 1, 2 or 3 or a max price"
    )


def test_band_lines_skip_narrow_and_unknown_garments_and_stop_at_two():
    narrow = [listing(2, r, p) for r, p in enumerate([20, 21, 22, 23, 24, 25], 1)]
    s = state({1: wide(1), 2: narrow, 3: wide(3), 4: wide(4)})
    text = render(AgentReply(text="Budget?"), s, banded=(9, 2, 1, 3, 4))
    assert text.count("Budget for") == 2


def test_band_line_in_another_currency_names_the_code():
    rows = [listing(1, r, p, currency="MXN") for r, p in enumerate(WIDE, start=1)]
    text = render(AgentReply(text="Budget?"), state({1: rows}), banded=(1,))
    assert "1) around 30 MXN" in text


def test_nothing_to_say_renders_empty():
    s = state({1: wide()})
    assert render(AgentReply(text="https://x.example", listing_ids=("9-1",)), s) == ""
