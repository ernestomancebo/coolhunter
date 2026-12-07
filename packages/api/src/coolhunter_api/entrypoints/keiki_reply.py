"""Fixed texts and the result formatter for the Keiki replies. Pure, no I/O."""

from __future__ import annotations

from urllib.parse import urlsplit

from coolhunter_api.entrypoints.schemas import GarmentOut, MatchOut, MatchResponse
from coolhunter_api.platform.links import encode_link

ACK = "Working on it, this takes a minute or two."

HELP = (
    "Send me one photo of an outfit and I will find the garments in it and "
    "the closest matches for sale.\n"
    "Keiki stores photos for up to 90 days and describes them with a "
    "third-party model."
)

FAILURES = {
    "quota": "The monthly search limit is reached.",
    "timeout": "That took too long, try again.",
    "error": "Something went wrong, try again.",
}

_EMPTY = "I could not find any garments in that photo."
_MAX_MATCHES = 3
_MAX_DESCRIPTION = 200
_MAX_TITLE = 100
_MAX_NOTE = 300


def clip(text: str, size: int) -> str:
    return text if len(text) <= size else text[: size - 1] + "…"


def _clip_words(text: str, size: int) -> str:
    if len(text) <= size:
        return text
    head = text[: size - 1]
    if " " in head and text[size - 1] != " ":
        head = head.rsplit(" ", 1)[0]
    return head.rstrip() + "…"


def plain(text: str | None) -> str:
    """One line, no URLs: free text from third parties never prints a link."""
    return " ".join(t for t in (text or "").split() if "://" not in t)


def shown_link(link: str) -> str:
    """The link with plain spaces encoded (older cached links); anything else untouched."""
    tokens = link.split(" ")
    odd = any(c != " " and (c.isspace() or ord(c) < 32 or ord(c) == 127) for c in link)
    if odd or any("://" in t for t in tokens[1:]):
        return link
    return encode_link(link)


def safe_link(link: str) -> bool:
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in link):
        return False
    try:
        parts = urlsplit(link)
        return parts.scheme == "https" and bool(parts.hostname)
    except ValueError:
        return False


def _match_lines(match: MatchOut) -> str:
    price = " ".join(p for p in (plain(match.price), plain(match.currency)) if p)
    title = clip(plain(match.title), _MAX_TITLE)
    head = ", ".join(p for p in (title, price, plain(match.merchant)) if p)
    link = shown_link(match.link)
    return f"{head}\n{link}" if head else link


def _entry(label: str, garment: GarmentOut) -> str:
    lines = [f"{label}: {plain(garment.class_)}"]
    if garment.description:
        lines.append(clip(plain(garment.description), _MAX_DESCRIPTION))
    safe = [m for m in garment.matches if safe_link(shown_link(m.link))]
    lines.extend(_match_lines(m) for m in safe[:_MAX_MATCHES])
    if not safe:
        lines.append("no matches found")
    return "\n".join(lines)


def format_result(response: MatchResponse, limit: int = 1500) -> str:
    entries = [
        _entry(f"Person {n}", garment)
        for n, person in enumerate(response.people, start=1)
        for garment in person.garments
    ]
    entries += [_entry("Other", garment) for garment in response.unassigned]
    if not entries:
        return _EMPTY
    notes = plain("; ".join(response.notes))
    note = f"Note: {_clip_words(notes, _MAX_NOTE)}" if notes else ""
    for kept in range(len(entries), -1, -1):
        parts = entries[:kept]
        if kept < len(entries):
            dropped = len(entries) - kept
            noun = "garment" if dropped == 1 else "garments"
            parts.append(f"({dropped} more {noun} not shown)")
        if note:
            parts.append(note)
        text = "\n\n".join(parts)
        if len(text) <= limit:
            return text
    return clip(text, limit)
