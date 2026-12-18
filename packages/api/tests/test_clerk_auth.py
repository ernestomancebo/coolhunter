import asyncio
import base64
import hashlib
import hmac
import json
import time

import httpx
import jwt
import pytest
from coolhunter_api.application.conversation_key import conversation_key, user_key
from coolhunter_api.infrastructure.clerk_auth import (
    ClerkNotConfigured,
    ClerkVerifier,
    VerifiedUser,
)
from coolhunter_api.platform.errors import Unauthorized, UpstreamError
from coolhunter_api.platform.settings import Settings, clerk_frontend_api
from coolhunter_api.testing import OWNER
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

HOST = "example-frontend.clerk.accounts.test"
ISSUER = f"https://{HOST}"
JWKS_URL = f"{ISSUER}/.well-known/jwks.json"
APP = "https://shopper.example.com"


def _rsa():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


KEY = _rsa()
OTHER_KEY = _rsa()


def jwk(private_key, kid: str) -> dict:
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    return public | {"kid": kid, "use": "sig", "alg": "RS256"}


def claims(**overrides) -> dict:
    now = int(time.time())
    body = {
        "iss": ISSUER,
        "sub": OWNER,
        "sid": "sess_123",
        "azp": APP,
        "iat": now - 5,
        "nbf": now - 5,
        "exp": now + 60,
    }
    body.update(overrides)
    return {k: v for k, v in body.items() if v is not None}


def sign(private_key=KEY, kid: str = "k1", alg: str = "RS256", **overrides) -> str:
    return jwt.encode(
        claims(**overrides), private_key, algorithm=alg, headers={"kid": kid}
    )


class Jwks:
    """A JWKS endpoint over httpx.MockTransport that counts its fetches."""

    def __init__(self, *keys: dict, status: int = 200) -> None:
        self.keys = list(keys)
        self.status = status
        self.fetches = 0
        self.error: Exception | None = None

    def client(self) -> httpx.Client:
        def handle(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == JWKS_URL
            self.fetches += 1
            if self.error is not None:
                raise self.error
            return httpx.Response(self.status, json={"keys": self.keys})

        return httpx.Client(transport=httpx.MockTransport(handle))


def verifier(jwks: Jwks, **kwargs) -> ClerkVerifier:
    kwargs.setdefault("authorized_parties", [APP])
    return ClerkVerifier(
        issuer=ISSUER, jwks_url=JWKS_URL, http_client=jwks.client(), **kwargs
    )


def verify(v: ClerkVerifier, token: str) -> VerifiedUser:
    return asyncio.run(v.verify(token))


def rejected(v: ClerkVerifier, token: str) -> Unauthorized:
    with pytest.raises(Unauthorized) as raised:
        verify(v, token)
    assert not token or token not in str(raised.value)
    assert raised.value.__cause__ is None
    return raised.value


def test_a_valid_session_token_gives_its_user():
    user = verify(verifier(Jwks(jwk(KEY, "k1"))), sign())

    assert user == VerifiedUser(sub=OWNER, session_id="sess_123", authorized_party=APP)


def test_the_keys_are_fetched_once_and_cached():
    jwks = Jwks(jwk(KEY, "k1"))
    v = verifier(jwks)

    for _ in range(3):
        verify(v, sign())

    assert jwks.fetches == 1


def test_an_expired_token_is_rejected():
    now = int(time.time())
    rejected(
        verifier(Jwks(jwk(KEY, "k1"))), sign(exp=now - 60, iat=now - 120, nbf=now - 120)
    )


def test_a_token_not_yet_valid_is_rejected():
    rejected(verifier(Jwks(jwk(KEY, "k1"))), sign(nbf=int(time.time()) + 120))


def test_small_clock_skew_is_tolerated():
    now = int(time.time())

    user = verify(verifier(Jwks(jwk(KEY, "k1"))), sign(nbf=now + 2, iat=now + 2))

    assert user.sub == OWNER


def test_a_wrong_issuer_is_rejected():
    rejected(verifier(Jwks(jwk(KEY, "k1"))), sign(iss="https://evil.example.com"))


def test_a_wrong_authorized_party_is_rejected():
    rejected(verifier(Jwks(jwk(KEY, "k1"))), sign(azp="https://evil.example.com"))


def test_a_missing_authorized_party_is_rejected():
    rejected(verifier(Jwks(jwk(KEY, "k1"))), sign(azp=None))


@pytest.mark.parametrize("azp", ["", 1, [APP]])
def test_an_authorized_party_that_is_not_a_listed_origin_is_rejected(azp):
    rejected(verifier(Jwks(jwk(KEY, "k1"))), sign(azp=azp))


def test_a_listed_authorized_party_is_accepted():
    v = verifier(Jwks(jwk(KEY, "k1")), authorized_parties=["https://a.test", APP])

    assert verify(v, sign()).authorized_party == APP


@pytest.mark.parametrize("parties", [[], (), [""], ["  "]])
def test_a_verifier_without_authorized_parties_cannot_be_built(parties):
    with pytest.raises(ValueError, match="authorized part"):
        verifier(Jwks(jwk(KEY, "k1")), authorized_parties=parties)


def test_the_authorized_parties_are_a_required_argument():
    with pytest.raises(TypeError):
        ClerkVerifier(issuer=ISSUER, jwks_url=JWKS_URL)  # type: ignore[call-arg]


@pytest.mark.parametrize("missing", ["exp", "iat", "sub"])
def test_a_required_claim_missing_is_rejected(missing):
    rejected(verifier(Jwks(jwk(KEY, "k1"))), sign(**{missing: None}))


@pytest.mark.parametrize("sub", ["", "user/../x", "a b", "u" * 200])
def test_a_subject_that_cannot_be_a_path_segment_is_rejected(sub):
    rejected(verifier(Jwks(jwk(KEY, "k1"))), sign(sub=sub))


def test_a_bad_signature_is_rejected():
    rejected(verifier(Jwks(jwk(KEY, "k1"))), sign(private_key=OTHER_KEY))


def test_a_tampered_payload_is_rejected():
    header, payload, signature = sign().split(".")
    forged = json.loads(base64.urlsafe_b64decode(payload + "=="))
    forged["sub"] = "user_someoneelse"
    body = base64.urlsafe_b64encode(json.dumps(forged).encode()).rstrip(b"=").decode()

    rejected(verifier(Jwks(jwk(KEY, "k1"))), f"{header}.{body}.{signature}")


def _unsigned(alg: str) -> str:
    def part(value: dict) -> str:
        raw = json.dumps(value).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"{part({'alg': alg, 'kid': 'k1', 'typ': 'JWT'})}.{part(claims())}."


def test_alg_none_is_rejected_without_fetching_keys():
    jwks = Jwks(jwk(KEY, "k1"))

    rejected(verifier(jwks), _unsigned("none"))

    assert jwks.fetches == 0


def test_an_hs256_token_signed_with_the_public_key_is_rejected():
    public_pem = KEY.public_key().public_bytes(
        Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
    )
    header, payload, _ = _unsigned("HS256").split(".")
    mac = hmac.new(public_pem, f"{header}.{payload}".encode(), hashlib.sha256).digest()
    signature = base64.urlsafe_b64encode(mac).rstrip(b"=").decode()

    rejected(verifier(Jwks(jwk(KEY, "k1"))), f"{header}.{payload}.{signature}")


@pytest.mark.parametrize("token", ["", "not-a-jwt", "a.b.c", "x" * 20_000])
def test_garbage_is_rejected(token):
    rejected(verifier(Jwks(jwk(KEY, "k1"))), token)


def test_an_unknown_kid_triggers_one_refetch():
    jwks = Jwks(jwk(KEY, "k1"))
    v = verifier(jwks, refetch_cooldown_seconds=0)
    verify(v, sign())
    jwks.keys = [jwk(KEY, "k1"), jwk(OTHER_KEY, "k2")]

    user = verify(v, sign(private_key=OTHER_KEY, kid="k2"))

    assert user.sub == OWNER
    assert jwks.fetches == 2


def test_a_kid_still_unknown_after_the_refetch_is_rejected():
    jwks = Jwks(jwk(KEY, "k1"))
    v = verifier(jwks, refetch_cooldown_seconds=0)
    verify(v, sign())

    rejected(v, sign(kid="nope"))

    assert jwks.fetches == 2


def test_unknown_kids_cannot_force_a_fetch_storm():
    jwks = Jwks(jwk(KEY, "k1"))
    v = verifier(jwks)  # default cooldown
    verify(v, sign())

    for n in range(5):
        rejected(v, sign(kid=f"random-{n}"))

    assert jwks.fetches == 1


@pytest.mark.parametrize("status", [500, 404])
def test_an_unreachable_jwks_is_an_upstream_error_not_a_401(status):
    with pytest.raises(UpstreamError) as raised:
        verify(verifier(Jwks(jwk(KEY, "k1"), status=status)), sign())

    assert not isinstance(raised.value, Unauthorized)
    assert JWKS_URL not in str(raised.value)


def test_a_jwks_transport_error_is_an_upstream_error():
    jwks = Jwks(jwk(KEY, "k1"))
    jwks.error = httpx.ConnectError(f"cannot reach {JWKS_URL}")

    with pytest.raises(UpstreamError) as raised:
        verify(verifier(jwks), sign())

    assert JWKS_URL not in str(raised.value)


def test_unauthorized_is_a_401_problem():
    assert (Unauthorized.status, Unauthorized.slug) == (401, "unauthorized")


# Building from settings, and the publishable key


def publishable_key(host: str = HOST, mode: str = "test") -> str:
    encoded = base64.b64encode(f"{host}$".encode()).decode()
    return f"pk_{mode}_{encoded}"


@pytest.mark.parametrize("mode", ["test", "live"])
def test_the_frontend_api_host_comes_from_the_publishable_key(mode):
    assert clerk_frontend_api(publishable_key(mode=mode)) == HOST


def test_an_unpadded_publishable_key_still_decodes():
    key = publishable_key().rstrip("=")

    assert clerk_frontend_api(key) == HOST


@pytest.mark.parametrize(
    "key",
    [
        "sk_test_" + base64.b64encode(f"{HOST}$".encode()).decode(),
        "pk_test_" + base64.b64encode(HOST.encode()).decode(),
        "pk_test_!!!",
        "pk_test_" + base64.b64encode(b"not a host/$").decode(),
        "",
    ],
)
def test_a_malformed_publishable_key_is_refused(key):
    with pytest.raises(ValueError):
        clerk_frontend_api(key)


@pytest.fixture
def clerk_env(clean_env):
    for name in [
        "CLERK_PUBLISHABLE_KEY",
        "NEXT_PUBLIC_COOLHUNTER_AUTHENTICATION_CLERK_PUBLISHABLE_KEY",
    ]:
        clean_env.delenv(name, raising=False)
    return clean_env


@pytest.mark.parametrize(
    "name",
    [
        "COOLHUNTER_CLERK_PUBLISHABLE_KEY",
        "NEXT_PUBLIC_COOLHUNTER_AUTHENTICATION_CLERK_PUBLISHABLE_KEY",
        "CLERK_PUBLISHABLE_KEY",
    ],
)
def test_settings_derive_the_issuer_and_jwks_from_the_publishable_key(clerk_env, name):
    clerk_env.setenv(name, publishable_key())

    settings = Settings(_env_file=None)

    assert settings.clerk_publishable_key == publishable_key()
    assert str(settings.clerk_issuer).rstrip("/") == ISSUER
    assert str(settings.clerk_jwks_url) == JWKS_URL


def test_explicit_issuer_and_jwks_win_over_the_publishable_key(clerk_env):
    clerk_env.setenv("COOLHUNTER_CLERK_PUBLISHABLE_KEY", publishable_key())
    clerk_env.setenv("COOLHUNTER_CLERK_ISSUER", "https://clerk.shopper.example.com")
    clerk_env.setenv(
        "COOLHUNTER_CLERK_JWKS_URL", "https://keys.example.com/.well-known/jwks.json"
    )

    settings = Settings(_env_file=None)

    assert str(settings.clerk_issuer).rstrip("/") == "https://clerk.shopper.example.com"
    assert str(settings.clerk_jwks_url).startswith("https://keys.example.com/")


def test_an_explicit_issuer_alone_gives_its_jwks(clerk_env):
    clerk_env.setenv("COOLHUNTER_CLERK_ISSUER", "https://clerk.shopper.example.com")

    settings = Settings(_env_file=None)

    assert (
        str(settings.clerk_jwks_url)
        == "https://clerk.shopper.example.com/.well-known/jwks.json"
    )


def test_a_malformed_publishable_key_fails_settings(clerk_env):
    from pydantic import ValidationError

    clerk_env.setenv("COOLHUNTER_CLERK_PUBLISHABLE_KEY", "pk_test_!!!")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_the_verifier_is_built_from_settings(clerk_env):
    clerk_env.setenv("COOLHUNTER_CLERK_PUBLISHABLE_KEY", publishable_key())
    clerk_env.setenv("COOLHUNTER_CLERK_AUTHORIZED_PARTIES", APP)
    jwks = Jwks(jwk(KEY, "k1"))

    v = ClerkVerifier.from_settings(Settings(_env_file=None), http_client=jwks.client())

    assert verify(v, sign()).sub == OWNER
    rejected(v, sign(azp="https://evil.example.com"))


def test_settings_without_clerk_fail_to_build_a_verifier(clerk_env):
    with pytest.raises(ClerkNotConfigured):
        ClerkVerifier.from_settings(Settings(_env_file=None))


def test_settings_without_authorized_parties_fail_to_build_a_verifier(clerk_env):
    clerk_env.setenv("COOLHUNTER_CLERK_PUBLISHABLE_KEY", publishable_key())
    clerk_env.delenv("COOLHUNTER_CLERK_AUTHORIZED_PARTIES", raising=False)

    with pytest.raises(ClerkNotConfigured, match="COOLHUNTER_CLERK_AUTHORIZED_PARTIES"):
        ClerkVerifier.from_settings(Settings(_env_file=None))


# The owner's user key


def test_the_user_key_is_the_hmac_of_the_owner():
    key = user_key(OWNER, "secret")

    assert key == conversation_key(OWNER, "secret")
    assert key != user_key(OWNER, "other-secret")
    assert key != user_key("user_other", "secret")
    assert OWNER not in key and len(key) == 64


PREVIEW = "https://coolhunter-*-team.vercel.app"


@pytest.mark.parametrize(
    "azp",
    [
        "https://coolhunter-g9nuaexws-team.vercel.app",
        "https://coolhunter-Ab-12-team.vercel.app",
    ],
)
def test_an_origin_matching_a_wildcard_party_is_accepted(azp):
    v = verifier(Jwks(jwk(KEY, "k1")), authorized_parties=[APP, PREVIEW])
    assert verify(v, sign(azp=azp)).authorized_party == azp


@pytest.mark.parametrize(
    "azp",
    [
        "https://coolhunter--team.vercel.app",
        "https://coolhunter-a.b-team.vercel.app",
        "https://coolhunter-a-team.vercel.app.evil.com",
        "https://evil.com/coolhunter-a-team.vercel.app",
        "https://coolhunter-a-team.vercel.app:8443",
        "http://coolhunter-a-team.vercel.app",
        "https://xcoolhunter-a-team.vercel.app",
    ],
)
def test_an_origin_outside_a_wildcard_party_is_rejected(azp):
    v = verifier(Jwks(jwk(KEY, "k1")), authorized_parties=[PREVIEW])
    rejected(v, sign(azp=azp))


@pytest.mark.parametrize("party", ["*", "*.vercel.app", "https*://a.test", "a-*.test"])
def test_a_wildcard_that_is_not_inside_an_origin_cannot_be_built(party):
    with pytest.raises(ValueError, match="authorized party pattern"):
        verifier(Jwks(jwk(KEY, "k1")), authorized_parties=[party])
