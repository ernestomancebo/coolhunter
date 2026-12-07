import hashlib
import hmac

import pytest
from coolhunter_api.entrypoints.keiki_signature import verify_signature

SECRET = "whsec-test"
BODY = b'{"turn":"t1"}'
T = 1_800_000_000


def _v1(secret=SECRET, t=T, body=BODY):
    return hmac.new(
        secret.encode(), f"{t}.".encode() + body, hashlib.sha256
    ).hexdigest()


def _header(t=T, **kw):
    return f"t={t},v1={_v1(t=t, **kw)}"


def test_a_valid_header_is_accepted():
    assert verify_signature(_header(), BODY, SECRET, now=T) is True


def test_exactly_the_tolerance_is_accepted():
    assert verify_signature(_header(), BODY, SECRET, now=T + 300) is True
    assert verify_signature(_header(), BODY, SECRET, now=T - 300) is True


def test_one_second_past_the_tolerance_is_rejected():
    assert verify_signature(_header(), BODY, SECRET, now=T + 301) is False
    assert verify_signature(_header(), BODY, SECRET, now=T - 301) is False


def test_a_changed_body_is_rejected():
    assert verify_signature(_header(), BODY + b"x", SECRET, now=T) is False
    assert verify_signature(_header(), b'{"turn":"t2"}', SECRET, now=T) is False


def test_a_wrong_secret_is_rejected():
    assert verify_signature(_header(), BODY, "other", now=T) is False


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        f"t={T}",
        f"t={T},v1=",
        f"t={T},v1=zzzz",
        f"t=abc,v1={'0' * 64}",
        f"v1={'0' * 64}",
        "garbage",
        ",,,",
        "t=,v1=",
        f"t=nan,v1={'0' * 64}",
    ],
)
def test_malformed_headers_are_rejected(header):
    assert verify_signature(header, BODY, SECRET, now=T) is False


def test_unknown_fields_are_ignored():
    header = f"{_header()},v0=junk,extra"
    assert verify_signature(header, BODY, SECRET, now=T) is True


def test_one_valid_v1_among_several_is_enough():
    header = f"t={T},v1={'0' * 64},v1={_v1()}"
    assert verify_signature(header, BODY, SECRET, now=T) is True
    header = f"t={T},v1={_v1()},v1={'0' * 64}"
    assert verify_signature(header, BODY, SECRET, now=T) is True


def test_non_ascii_header_does_not_raise():
    assert verify_signature(f"t={T},v1=é", BODY, SECRET, now=T) is False


def test_uppercase_hex_is_accepted():
    header = f"t={T},v1={_v1().upper()}"
    assert verify_signature(header, BODY, SECRET, now=T) is True


@pytest.mark.parametrize(
    "stamp", [f"{T}.0", f"+{T}", f"-{T}", f" {T}", f"{T}e0", f"{T}²", f"١{T}"]
)
def test_a_timestamp_that_is_not_a_plain_integer_is_rejected(stamp):
    signed = hmac.new(
        SECRET.encode(), f"{stamp}.".encode() + BODY, hashlib.sha256
    ).hexdigest()
    assert verify_signature(f"t={stamp},v1={signed}", BODY, SECRET, now=T) is False


@pytest.mark.parametrize("now", [float("nan"), float("inf"), float("-inf")])
def test_a_non_finite_now_is_rejected(now):
    assert verify_signature(_header(), BODY, SECRET, now=now) is False
