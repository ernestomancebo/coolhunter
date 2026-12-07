"""Verify the signature header Keiki puts on a turn delivery."""

import hashlib
import hmac
import math


def verify_signature(
    header: str | None,
    body: bytes,
    secret: str,
    now: float,
    tolerance: float = 300.0,
) -> bool:
    """True when the header is `t=<unix>,v1=<hex>[,v1=<hex>]` and signs the body.

    The HMAC-SHA256 covers `"<t>." + body`. Never raises: any problem is False.
    """
    try:
        if not header or not math.isfinite(now):
            return False
        timestamp: str | None = None
        candidates: list[str] = []
        for part in header.split(","):
            key, sep, value = part.strip().partition("=")
            if not sep:
                continue
            if key == "t" and timestamp is None:
                timestamp = value
            elif key == "v1":
                candidates.append(value.lower())
        if timestamp is None or not candidates:
            return False
        if not (timestamp.isascii() and timestamp.isdigit()):
            return False
        if abs(now - int(timestamp)) > tolerance:
            return False
        signed = f"{timestamp}.".encode() + body
        expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
        return any(
            hmac.compare_digest(candidate.encode(), expected.encode())
            for candidate in candidates
        )
    except ValueError, OverflowError:
        return False
