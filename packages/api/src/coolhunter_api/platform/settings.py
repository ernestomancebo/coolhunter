"""Runtime settings, read from COOLHUNTER_* environment variables.

A few settings also read the bare name Vercel injects (DATABASE_URL, PORT, ...);
the COOLHUNTER_ name wins when both are set.
"""

import base64
import binascii
import ipaddress
import re
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    AliasChoices,
    AnyHttpUrl,
    Field,
    IPvAnyAddress,
    PostgresDsn,
    RedisDsn,
    SecretStr,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


def _bare_hostname(value: str) -> str:
    host = value.lower()
    if len(host) > 253 or not all(_LABEL.match(label) for label in host.split(".")):
        raise ValueError(f"{value!r} is not a bare hostname")
    return host


Hostname = Annotated[str, AfterValidator(_bare_hostname)]
Locale = Annotated[str, Field(pattern=r"^[a-z]{2}$")]


_QUOTES = ('"', "'")
_POSTGRES_DSN: TypeAdapter[PostgresDsn] = TypeAdapter(PostgresDsn)


def _env(name: str, *also: str) -> AliasChoices:
    """Read COOLHUNTER_<name> first, then any of `also`, then the bare <name> Vercel injects.

    A validation_alias bypasses env_prefix, so the prefixed name is listed here.
    The field's own name stays accepted for keyword construction (validate_by_name).
    """
    return AliasChoices(f"COOLHUNTER_{name}", *also, name)


_CLERK_KEY = re.compile(r"^pk_(test|live)_([A-Za-z0-9+/_-]+=*)$")
JWKS_PATH = "/.well-known/jwks.json"


def clerk_frontend_api(publishable_key: str) -> str:
    """The Frontend API host a Clerk publishable key names.

    The key is pk_test_ or pk_live_ followed by the base64 of "<host>$".
    """
    match = _CLERK_KEY.match(publishable_key)
    if match is None:
        raise ValueError("not a Clerk publishable key")
    encoded = match.group(2).rstrip("=")
    try:
        decoded = base64.b64decode(
            encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=False
        ).decode("ascii")
    except binascii.Error, UnicodeDecodeError:
        raise ValueError("not a Clerk publishable key") from None
    if not decoded.endswith("$"):
        raise ValueError("not a Clerk publishable key")
    return _bare_hostname(decoded.removesuffix("$"))


# The Vercel project's Neon integration injects its URLs under this custom prefix.
_NEON_PREFIX = "COOLHUNTER_STORAGE_"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="COOLHUNTER_",
        env_file=None,
        extra="forbid",
        hide_input_in_errors=True,  # a rejected key must never be echoed back
        validate_by_name=True,
        validate_by_alias=True,
    )

    # Models. Embedder defaults are copied from coolhunter_core.embedders
    # (platform must not import core); both revisions are pinned snapshots.
    segmenter_weights: Path = Path("weights/segmenter.pt")
    person_weights: Path = Path("yolo11n-seg.pt")
    dinov2_model_id: str = "vit_base_patch14_dinov2.lvd142m"
    dinov2_revision: str = "4685c99dabffe5affac90bd99dbffd25801ae58d"
    fashionclip_model_id: str = "patrickjohncyh/fashion-clip"
    fashionclip_revision: str = "7e3ba62ce16b379a1ab479346b66f192e76f51b7"
    # Colour study (MediaPipe); fetched and checksummed by entrypoints.fetch_models.
    selfie_segmenter_weights: Path = Path(
        "weights/mediapipe/selfie_multiclass_256x256.tflite"
    )
    face_landmarker_weights: Path = Path("weights/mediapipe/face_landmarker.task")
    # Closet (U2-Netp), fetched the same way.
    garment_cutout_weights: Path = Path("weights/cutout/u2netp.onnx")
    # ONNX threads for the cutout: the server's CPU count (1 CPU: 1; 2 CPUs: 2).
    garment_cutout_threads: int = Field(1, ge=1)
    # The hosted model that names a cut-out garment; no fallback.
    closet_reader_model: str = Field("openai/gpt-6-luna", min_length=1)
    closet_reader_timeout_seconds: float = Field(20, gt=0)
    # The closet's routes and navigation entry. While off, the Clerk user ids listed
    # (comma-separated, or a JSON list) have it all the same.
    closet_enabled: bool = False
    closet_account_ids: Annotated[tuple[str, ...], NoDecode] = ()
    # photos read at once across every container
    closet_reads_at_once: int = Field(3, ge=1, le=50)
    # what the web app's queue consumer sends to /internal/closet/read
    closet_read_secret: SecretStr | None = Field(
        None, validation_alias=_env("CLOSET_READ_SECRET")
    )

    # VLM
    vlm_base_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:11434/v1")
    vlm_model: str = "gemma3:12b"
    vlm_api_key: SecretStr | None = None
    description_max_chars: int = Field(60, ge=1, le=200)
    vlm_timeout_seconds: float = Field(120, gt=0)

    # Search
    serpapi_key: SecretStr | None = None
    search_gl: Locale = "us"
    search_hl: Locale = "en"

    # Caps and refinement
    max_garments_per_photo: int = Field(6, ge=1)
    monthly_search_cap: int = Field(250, ge=0)
    refine_top_n: int = Field(5, ge=1)
    max_concurrency: int = Field(4, ge=1, le=32)
    refine_fetch_deadline_seconds: float = Field(30, gt=0)

    # TTLs
    crop_ttl_seconds: int = Field(900, ge=1, le=3600)
    cache_ttl_seconds: int = Field(7200, ge=1)

    # Redis
    redis_url: RedisDsn = RedisDsn("redis://127.0.0.1:6379/0")

    # Quota and description
    quota_db_path: Path = Path("data/quota.db")
    # Chat memory (ADR 0007): text only, deleted after the retention period.
    conversation_db_path: Path = Path("data/conversations.db")
    conversation_retention_days: int = Field(30, ge=1)
    describe_with_class_hint: bool = False
    # Describe each person once from their person crop (ADR 0006): needs a loopback VLM.
    person_describer_enabled: bool = False

    # Thumbnails
    thumbnail_hosts: tuple[Hostname, ...] = (
        "encrypted-tbn0.gstatic.com",
        "encrypted-tbn1.gstatic.com",
        "encrypted-tbn2.gstatic.com",
        "encrypted-tbn3.gstatic.com",
        "serpapi.com",
    )
    thumbnail_max_bytes: int = Field(2_000_000, gt=0)
    thumbnail_timeout_seconds: float = Field(5, gt=0)

    # Uploads
    upload_max_bytes: int = Field(10 * 1024 * 1024, gt=0)
    upload_max_pixels: int = Field(40_000_000, gt=0)

    # Keiki
    keiki_enabled: bool = False
    keiki_signing_secret: SecretStr | None = None
    keiki_conversation_id: str | None = None
    keiki_pairing: bool = False
    keiki_hosts: tuple[Hostname, ...] = ("onkeiki.com",)
    keiki_turn_timeout_seconds: float = Field(480, gt=0)

    # Chat (ADR 0007): text only. A loopback endpoint may run without a key.
    chat_enabled: bool = False
    chat_base_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:11434/v1")
    chat_model: str = Field("llama3.2", min_length=1)
    chat_api_key: SecretStr | None = None
    chat_timeout_seconds: float = Field(45, gt=0)
    chat_max_tool_calls: int = Field(6, ge=1)

    # The model-led shopper (ADR 0016) in place of the routed graph. Off by default.
    # It keeps its profile, hunts and study in the LangGraph store and one
    # conversation per person in the checkpointer, both on the database (ADR 0012).
    agent_enabled: bool = False
    # the smallest model's context window; history is compacted at 85% of it
    agent_window_tokens: int = Field(64_000, ge=4_000)
    agent_max_tool_calls: int = Field(4, ge=1)
    # The shopper's fragrance tools over the 10ML MCP (ADR 0019). Off until the
    # results panel ships; only with the agent on.
    fragrance_tools_enabled: bool = False

    # Shopify Global Catalog over its UCP MCP endpoint. Off by default. With no key
    # the catalog is called without a token; the profile names this agent.
    catalog_enabled: bool = False
    shopify_catalog_url: AnyHttpUrl = AnyHttpUrl(
        "https://catalog.shopify.com/api/ucp/mcp"
    )
    shopify_agent_profile_url: AnyHttpUrl = AnyHttpUrl(
        "https://www.coolhunter.app/.well-known/ucp/profile.json"
    )
    shopify_api_key: SecretStr | None = None
    shopify_client_secret: SecretStr | None = None
    # The shopper's shared catalog cache; not the vision API's redis_url. Empty is unset.
    cache_redis_url: SecretStr | None = None

    # Olfactory profile discovery (10ML Fragrance Index).
    tenml_api_url: AnyHttpUrl = AnyHttpUrl("https://mcp.10ml.com/api/v1")
    tenml_mcp_url: AnyHttpUrl = AnyHttpUrl("https://mcp.10ml.com/mcp")

    # Service
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    host: IPvAnyAddress = IPvAnyAddress("127.0.0.1")
    port: int = Field(8000, ge=1, le=65535, validation_alias=_env("PORT"))

    # Shopper (ADR 0009). Postgres DSNs carry a password, so they are secrets.
    database_url: SecretStr | None = Field(
        None,
        validation_alias=_env("DATABASE_URL", f"{_NEON_PREFIX}DATABASE_URL"),
    )
    database_url_unpooled: SecretStr | None = Field(
        None,
        validation_alias=_env(
            "DATABASE_URL_UNPOOLED", f"{_NEON_PREFIX}DATABASE_URL_UNPOOLED"
        ),
    )
    user_key_secret: SecretStr | None = None
    # Where the Alembic scripts live. Unset means packages/api/migrations, beside
    # src/; the image installs into site-packages and sets this to its own copy.
    migrations_dir: Path | None = None
    # Public; the Clerk Marketplace integration injects it for the web app.
    clerk_publishable_key: str | None = Field(
        None,
        validation_alias=_env(
            "CLERK_PUBLISHABLE_KEY",
            "NEXT_PUBLIC_COOLHUNTER_AUTHENTICATION_CLERK_PUBLISHABLE_KEY",
        ),
    )
    # Derived from the publishable key (issuer) and the issuer (JWKS) when unset.
    clerk_issuer: AnyHttpUrl | None = None
    clerk_jwks_url: AnyHttpUrl | None = None
    # A comma-separated list in the environment; a JSON list is accepted too.
    clerk_authorized_parties: Annotated[list[str], NoDecode] = []
    blob_read_write_token: SecretStr | None = Field(
        None, validation_alias=_env("BLOB_READ_WRITE_TOKEN")
    )
    # The private Blob store, reached by Vercel OIDC instead of a token.
    blob_store_id: str | None = Field(None, validation_alias=_env("BLOB_STORE_ID"))
    gateway_base_url: AnyHttpUrl = AnyHttpUrl("https://ai-gateway.vercel.sh/v1")
    gateway_api_key: SecretStr | None = Field(
        None, validation_alias=_env("AI_GATEWAY_API_KEY")
    )
    # The shopper's chat model (Router and Stylist), and the model a call falls back
    # to when the first fails or runs past shopper_primary_timeout_seconds (ADR 0016).
    # An empty COOLHUNTER_SHOPPER_FALLBACK_MODEL turns the fallback off.
    shopper_model: str = Field("deepseek/deepseek-v4.1-flash", min_length=1)
    shopper_fallback_model: str | None = "openai/gpt-6-luna"
    shopper_primary_timeout_seconds: float = Field(15, gt=0)
    # AI Gateway decision models, tried in order by the intent classifier
    decision_models: tuple[str, ...] = Field(
        ("typesafe-ai/jev-1.14.0", "openai/gpt-6-luna-decisions"), min_length=1
    )
    decision_timeout_seconds: float = Field(3.0, gt=0)
    decision_min_confidence: float = Field(0.6, ge=0, le=1)
    cron_secret: SecretStr | None = Field(None, validation_alias=_env("CRON_SECRET"))
    # Logfire write token (project mancebo/coolhunter). Unset: the SDK falls back to
    # the git-ignored .logfire/ file, and with neither nothing is sent.
    logfire_token: SecretStr | None = Field(
        None, validation_alias=_env("LOGFIRE_TOKEN")
    )
    # Logfire API key with the project:read_datasets and project:write_datasets
    # scopes: only `just api evals-push` uses it, to upload the eval datasets
    logfire_api_key: SecretStr | None = Field(
        None, validation_alias=_env("LOGFIRE_API_KEY")
    )
    # Send the shopper's structlog events to Logfire too (platform/logging.py). Also
    # needs a write credential; the JSON stream on the console stays either way.
    logfire_export_logs: bool = False
    # Longest the shutdown flush of the Logfire exporter may take (platform/flush.py)
    logfire_flush_timeout_seconds: float = Field(5.0, gt=0, le=60)

    @field_validator("clerk_publishable_key")
    @classmethod
    def _is_publishable_key(cls, value: str | None) -> str | None:
        if value is not None:
            clerk_frontend_api(value)
        return value

    @model_validator(mode="after")
    def _derive_clerk_urls(self) -> Settings:
        if self.clerk_issuer is None and self.clerk_publishable_key is not None:
            host = clerk_frontend_api(self.clerk_publishable_key)
            self.clerk_issuer = AnyHttpUrl(f"https://{host}")
        if self.clerk_jwks_url is None and self.clerk_issuer is not None:
            issuer = str(self.clerk_issuer).rstrip("/")
            self.clerk_jwks_url = AnyHttpUrl(f"{issuer}{JWKS_PATH}")
        return self

    @model_validator(mode="after")
    def _read_secret_is_its_own(self) -> Settings:
        read, cron = self.closet_read_secret, self.cron_secret
        same = (
            read is not None
            and cron is not None
            and read.get_secret_value() == cron.get_secret_value()
        )
        # both empty is both unset
        if same and read is not None and read.get_secret_value():
            raise ValueError("CLOSET_READ_SECRET must differ from CRON_SECRET")
        return self

    @field_validator("clerk_authorized_parties", "closet_account_ids", mode="before")
    @classmethod
    def _split_list(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        if value.lstrip().startswith("["):
            return TypeAdapter(list[str]).validate_json(value)
        return [party.strip() for party in value.split(",") if party.strip()]

    @field_validator(
        "serpapi_key",
        "vlm_api_key",
        "keiki_signing_secret",
        "chat_api_key",
        "database_url",
        "database_url_unpooled",
        "user_key_secret",
        "blob_read_write_token",
        "gateway_api_key",
        "cron_secret",
        "closet_read_secret",
        "logfire_token",
        "logfire_api_key",
        "shopify_api_key",
        "shopify_client_secret",
    )
    @classmethod
    def _key_is_clean(cls, value: SecretStr | None) -> SecretStr | None:
        """A key pasted with its quotes or a trailing newline never authenticates."""
        if value is None:
            return None
        raw = value.get_secret_value()
        if raw.startswith(_QUOTES) or raw.endswith(_QUOTES) or raw != raw.strip():
            raise ValueError("must not be wrapped in quotes or whitespace")
        return value

    @field_validator("cache_redis_url", mode="before")
    @classmethod
    def _empty_cache_redis_url_is_unset(cls, value: Any) -> Any:
        """.env.example leaves the name empty; that means no shared cache."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("cache_redis_url")
    @classmethod
    def _is_redis_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().startswith(
            ("redis://", "rediss://")
        ):
            raise ValueError("must be a redis:// or rediss:// URL")
        return value

    @field_validator("database_url", "database_url_unpooled")
    @classmethod
    def _is_postgres_dsn(cls, value: SecretStr | None) -> SecretStr | None:
        """Neon gives postgres:// or postgresql:// URLs with sslmode in the query."""
        if value is None:
            return None
        try:
            _POSTGRES_DSN.validate_python(value.get_secret_value())
        except ValidationError:
            # Raised fresh so the DSN, password included, is never echoed back.
            raise ValueError("must be a postgres:// or postgresql:// URL") from None
        return value


def is_loopback_url(url: AnyHttpUrl) -> bool:
    """True when the URL's host is this machine: localhost or a loopback address."""
    host = (url.host or "").strip("[]").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
