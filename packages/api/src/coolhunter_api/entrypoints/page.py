"""GET /: a single-file test page that posts a photo to /v1/match and draws the result.

The page carries one inline script. Its SHA-256 goes into the Content-Security-Policy,
computed from the file at import time so an edit to the page cannot desync the two.
"""

import base64
import hashlib
import re
from importlib import resources

from fastapi.responses import HTMLResponse

_HTML = (
    resources.files("coolhunter_api.entrypoints")
    .joinpath("static/index.html")
    .read_text(encoding="utf-8")
)


def _script_hash(html: str) -> str:
    scripts = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
    if len(scripts) != 1:
        raise RuntimeError("the test page must hold exactly one inline script")
    digest = hashlib.sha256(scripts[0].encode("utf-8")).digest()
    return base64.b64encode(digest).decode("ascii")


_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; "
        f"script-src 'self' 'sha256-{_script_hash(_HTML)}'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' blob: data: https:; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}


def page_response() -> HTMLResponse:
    return HTMLResponse(_HTML, headers=_HEADERS)
