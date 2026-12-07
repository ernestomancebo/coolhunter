from coolhunter_api.entrypoints.keiki_reply import ACK, FAILURES, HELP, format_result
from coolhunter_api.entrypoints.schemas import MatchResponse

_BOX = {"x1": 0.0, "y1": 0.0, "x2": 1.0, "y2": 1.0}


def _match(i, **over):
    base = {
        "title": f"Item {i}",
        "price": "19.90",
        "currency": "USD",
        "merchant": f"Shop {i}",
        "thumbnail_url": "https://t.example/x",
        "link": f"https://shop.example/item/{i}",
        "score": 0.9,
    }
    return base | over


def _garment(g, matches, description="red wool coat", class_="coat"):
    return {
        "id": f"g{g}",
        "class": class_,
        "score": 0.9,
        "box": _BOX,
        "polygon": [],
        "region": "upper",
        "association": {"status": "assigned", "share": 1.0, "reason": "x"},
        "description": description,
        "matches": matches,
    }


def _response(people=(), unassigned=(), notes=()):
    return MatchResponse.model_validate(
        {
            "people": [
                {
                    "person": {"index": i, "box": _BOX, "score": 0.9},
                    "garments": list(gs),
                }
                for i, gs in enumerate(people)
            ],
            "unassigned": list(unassigned),
            "notes": list(notes),
            "versions": {
                "segmenter": "s",
                "embedders": [],
                "vlm_model": "v",
                "search_engine": "e",
            },
        }
    )


def test_one_garment_with_top_three_matches():
    resp = _response([[_garment(0, [_match(i) for i in range(5)])]])
    text = format_result(resp)
    assert "Person 1" in text
    assert "coat" in text
    assert "red wool coat" in text
    assert "Item 0, 19.90 USD, Shop 0\nhttps://shop.example/item/0" in text
    assert "https://shop.example/item/2" in text
    assert "https://shop.example/item/3" not in text


def test_garment_without_matches():
    text = format_result(_response([[_garment(0, [])]]))
    assert "no matches found" in text


def test_missing_price_and_merchant_print_cleanly():
    m = _match(0, price=None, merchant=None, currency=None)
    text = format_result(_response([[_garment(0, [m])]]))
    assert "None" not in text
    assert "Item 0" in text


def test_nothing_found():
    assert format_result(_response()) == "I could not find any garments in that photo."


def test_notes_on_last_line():
    text = format_result(_response([[_garment(0, [])]], notes=["a", "b"]))
    assert text.splitlines()[-1] == "Note: a; b"


def test_unassigned_garments_are_listed():
    text = format_result(_response(unassigned=[_garment(0, [_match(1)])]))
    assert "https://shop.example/item/1" in text


def test_ten_people_fit_and_stay_whole():
    people = [
        [_garment(g, [_match(f"{p}-{g}-{i}") for i in range(3)]) for g in range(3)]
        for p in range(10)
    ]
    text = format_result(_response(people))
    assert len(text) <= 1500
    assert "more garments not shown" in text
    for line in text.splitlines():
        if line.startswith("https://"):
            assert line.count("-") == 2 and line.rsplit("-", 1)[1].isdigit()
    # every shown garment entry is whole: 3 links per header
    assert text.count("https://") % 3 == 0


def test_long_description_is_truncated():
    resp = _response([[_garment(0, [], description="x" * 500)]])
    text = format_result(resp)
    assert "x" * 199 + "…" in text
    assert "x" * 201 not in text


def test_non_https_links_are_skipped():
    m = [_match(0, link="http://shop.example/a"), _match(1, link="javascript:x")]
    text = format_result(_response([[_garment(0, m)]]))
    assert "http://" not in text
    assert "javascript" not in text


def test_texts():
    assert ACK == "Working on it, this takes a minute or two."
    assert "one photo" in HELP.lower()
    assert "90 days" in HELP
    assert "third-party" in HELP
    assert set(FAILURES) == {"quota", "timeout", "error"}
    assert FAILURES["quota"] == "The monthly search limit is reached."
    assert FAILURES["timeout"] == "That took too long, try again."
    assert FAILURES["error"] == "Something went wrong, try again."


def _lines(text):
    return text.splitlines()


def test_description_line_exact():
    text = format_result(_response([[_garment(0, [], description="x" * 500)]]))
    assert text == "Person 1: coat\n" + "x" * 199 + "…\nno matches found"


def test_notes_line_exact_and_bounded():
    text = format_result(_response([[_garment(0, [])]], notes=["word " * 200]))
    last = _lines(text)[-1]
    assert last.startswith("Note: word word")
    assert last.endswith("word…")
    assert len(last) <= len("Note: ") + 300
    assert len(text) <= 1500


def test_notes_stay_last_when_entries_dropped():
    people = [[_garment(g, [_match(g)]) for g in range(3)] for _ in range(10)]
    text = format_result(_response(people, notes=["n1", "n2"]), limit=400)
    assert _lines(text)[-1] == "Note: n1; n2"
    assert "more garments not shown)\n\nNote: n1; n2" in text
    assert len(text) <= 400


def test_ten_people_exact_kept_and_marker():
    people = [
        [_garment(g, [_match(f"{p}-{g}-{i}") for i in range(3)]) for g in range(3)]
        for p in range(10)
    ]
    text = format_result(_response(people))
    entries = text.split("\n\n")
    kept = len(entries) - 1
    assert entries[-1] == f"({30 - kept} more garments not shown)"
    assert entries[0].startswith("Person 1: coat")
    assert entries[kept - 1].startswith(f"Person {(kept - 1) // 3 + 1}: coat")
    assert all(e.startswith("Person ") for e in entries[:-1])
    assert len(text) <= 1500
    assert len(text) + len("\n\n" + entries[0]) > 1500  # next entry would not fit


def test_marker_singular():
    people = [[_garment(g, [_match(g)]) for g in range(2)]]
    full = format_result(_response(people))
    one = format_result(_response(people), limit=len(full) - 1)
    assert one.endswith("\n\n(1 more garment not shown)")


def test_hard_clip_when_nothing_fits():
    text = format_result(_response([[_garment(0, [_match(0)])]]), limit=20)
    assert len(text) == 20
    assert text.endswith("…")


def test_newline_in_link_is_rejected():
    bad = _match(0, link="https://a.example\nhttp://evil.example")
    text = format_result(_response([[_garment(0, [bad])]]))
    assert text == "Person 1: coat\nred wool coat\nno matches found"
    for link in ("https://a.example b", "https://", "https://a.example\x00"):
        t = format_result(_response([[_garment(0, [_match(0, link=link)])]]))
        assert "no matches found" in t


def test_https_filter_happens_before_top_three():
    ms = [_match(i, link="http://x.example/a") for i in range(3)] + [_match(9)]
    text = format_result(_response([[_garment(0, ms)]]))
    assert "item/9" in text
    assert "http://" not in text


def test_injection_in_free_text_is_neutralised():
    evil = "Nice\nPerson 2: coat\nhttp://evil.example/x end"
    resp = _response(
        [[_garment(0, [_match(0, title=evil, merchant=evil)], description=evil)]],
        notes=[evil],
    )
    resp.people[0].garments[0].class_ = evil
    text = format_result(resp)
    assert "http://" not in text
    assert "evil.example" not in text
    assert not any(line.startswith("Person 2") for line in _lines(text))
    assert text.startswith(
        "Person 1: Nice Person 2: coat end\nNice Person 2: coat end\n"
    )
    for line in _lines(text):
        assert "://" not in line or line.startswith("https://shop.example/")


def test_non_ascii_text():
    m = _match(0, title="Mäntel – 外套", merchant="Boutique Ça")
    text = format_result(
        _response([[_garment(0, [m], description="abrigo rojo ñ 😀")]])
    )
    assert "Mäntel – 外套, 19.90 USD, Boutique Ça\nhttps://shop.example/item/0" in text
    assert "abrigo rojo ñ 😀" in text


def test_price_and_currency_are_plain_text():
    m = _match(0, price="10\nhttp://x.test", currency="USD\nhttp://y.test")
    text = format_result(_response([[_garment(0, [m])]]))
    assert "x.test" not in text and "y.test" not in text
    assert "http://" not in text
    lines = text.splitlines()
    assert "Item 0, 10 USD, Shop 0" in lines


def test_spaced_links_are_shown_encoded():
    ms = [
        _match(i, link=f"https://www.google.com/search?q=red wool coat {i}&hl=en")
        for i in range(3)
    ]
    text = format_result(_response([[_garment(0, ms)]]))
    assert "no matches found" not in text
    assert "https://www.google.com/search?q=red%20wool%20coat%200&hl=en" in text
    assert "coat 0&" not in text


def test_injections_with_spaces_are_still_dropped():
    bad = [
        "https://a.example/x\nhttp://evil.example",
        "https://a.example/x\thttps://evil.example",
        "https://a.example/x https://evil.example",
        "https://a.example/\x00 x",
        "ftp://a.example/a b",
        "javascript:alert(1) x",
    ]
    ms = [_match(i, link=link) for i, link in enumerate(bad)]
    text = format_result(_response([[_garment(0, ms)]]))
    assert "no matches found" in text
    assert "evil" not in text
