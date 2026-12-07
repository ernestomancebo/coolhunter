"""Link normalisation shared by the search adapter and the reply formatter. Pure."""

from __future__ import annotations

from urllib.parse import quote

_KEEP = ":/?&=%#+,;@~!$'()*[]"


def encode_link(link: str) -> str:
    """Percent-encode whitespace and other unsafe characters of an http(s) link.

    Existing %XX sequences are kept (no double encoding) and so are the URL
    delimiters, so scheme, host, path and query keep their structure. A link
    that is not http(s), or whose host part itself needs encoding, is returned
    unchanged.
    """
    scheme, sep, rest = link.partition("://")
    if not sep or scheme.lower() not in ("http", "https"):
        return link
    authority = rest
    for stop in "/?#":
        authority = authority.split(stop, 1)[0]
    if quote(authority, safe=_KEEP) != authority:
        return link
    return quote(link, safe=_KEEP)
