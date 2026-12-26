from pathlib import Path
from urllib.parse import urlparse

import pytest
from coolhunter_api import testing
from coolhunter_api.platform.settings import Settings, is_loopback_url
from pydantic import AnyHttpUrl, ValidationError


def test_defaults_load_with_no_environment(clean_env):
    settings = Settings(_env_file=None)
    assert settings.max_garments_per_photo == 6
    assert settings.description_max_chars == 60
    assert settings.crop_ttl_seconds == 900
    assert settings.cache_ttl_seconds == 7200
    assert all("/" not in host for host in settings.thumbnail_hosts)


def test_the_cutout_uses_one_thread_unless_the_environment_says_more(clean_env):
    assert Settings(_env_file=None).garment_cutout_threads == 1
    clean_env.setenv("COOLHUNTER_GARMENT_CUTOUT_THREADS", "2")
    assert Settings(_env_file=None).garment_cutout_threads == 2
    clean_env.setenv("COOLHUNTER_GARMENT_CUTOUT_THREADS", "0")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_class_hint_is_off_by_default(clean_env):
    assert Settings(_env_file=None).describe_with_class_hint is False


def test_person_describer_is_off_by_default_and_read_from_the_environment(clean_env):
    assert Settings(_env_file=None).person_describer_enabled is False
    clean_env.setenv("COOLHUNTER_PERSON_DESCRIBER_ENABLED", "true")
    assert Settings(_env_file=None).person_describer_enabled is True


@pytest.mark.parametrize(
    ("url", "loopback"),
    [
        ("http://127.0.0.1:11434/v1", True),
        ("http://localhost:11434/v1", True),
        ("http://LOCALHOST/v1", True),
        ("http://[::1]:8080/v1", True),
        ("https://api.openai.com/v1", False),
        ("http://localhost.example.com/v1", False),
        ("http://192.168.1.20:11434/v1", False),
        ("http://0.0.0.0:11434/v1", False),
    ],
)
def test_is_loopback_url(url, loopback):
    assert is_loopback_url(AnyHttpUrl(url)) is loopback


def test_thumbnail_hosts_include_serpapi_and_the_gstatic_hosts(clean_env):
    hosts = Settings(_env_file=None).thumbnail_hosts
    assert "serpapi.com" in hosts
    for n in range(4):
        assert f"encrypted-tbn{n}.gstatic.com" in hosts


def test_testing_thumbnail_hosts_match_the_settings_default(clean_env):
    assert testing.THUMBNAIL_HOSTS == Settings(_env_file=None).thumbnail_hosts


def test_fake_listing_hosts_are_accepted_by_settings(clean_env, fake):
    allowed = Settings(_env_file=None).thumbnail_hosts
    for position in range(20):
        host = urlparse(testing.fake_listing(fake, position).thumbnail_url).hostname
        assert host in allowed


def test_environment_is_read(clean_env):
    clean_env.setenv("COOLHUNTER_MAX_GARMENTS_PER_PHOTO", "3")
    assert Settings(_env_file=None).max_garments_per_photo == 3


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("description_max_chars", 0),
        ("description_max_chars", 201),
        ("max_garments_per_photo", 0),
        ("monthly_search_cap", -1),
        ("refine_top_n", 0),
        ("max_concurrency", 0),
        ("max_concurrency", 33),
        ("crop_ttl_seconds", 0),
        ("crop_ttl_seconds", 3601),
        ("cache_ttl_seconds", 0),
        ("search_gl", "USA"),
        ("thumbnail_hosts", ("https://x",)),
    ],
)
def test_out_of_range_values_are_rejected(clean_env, field, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})


def test_unknown_field_is_rejected(clean_env):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, nonsense=1)


def test_secrets_never_render(clean_env):
    clean_env.setenv("COOLHUNTER_SERPAPI_KEY", "sk-secret-123")
    clean_env.setenv("COOLHUNTER_VLM_API_KEY", "vk-secret-456")
    settings = Settings(_env_file=None)
    for rendered in (repr(settings), str(settings), settings.model_dump_json()):
        assert "sk-secret-123" not in rendered
        assert "vk-secret-456" not in rendered


def test_hostname_is_lowercased(clean_env):
    settings = Settings(_env_file=None, thumbnail_hosts=("CDN.Example.COM",))
    assert settings.thumbnail_hosts == ("cdn.example.com",)


@pytest.mark.parametrize(
    "host", ["a..b", ".a.com", "a.com.", "-a.com", "a-.com", "a_b.com"]
)
def test_hostname_with_empty_or_malformed_label_is_rejected(clean_env, host):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, thumbnail_hosts=(host,))


def test_search_engine_setting_is_gone(clean_env):
    assert "search_engine" not in Settings.model_fields


def test_dinov2_revision_is_pinned_to_the_core_snapshot(clean_env):
    from coolhunter_core.embedders import DINOV2_REVISION

    revision = Settings(_env_file=None).dinov2_revision
    assert revision == "4685c99dabffe5affac90bd99dbffd25801ae58d"
    assert revision == DINOV2_REVISION


def test_local_model_defaults(clean_env):
    settings = Settings(_env_file=None)
    assert settings.vlm_timeout_seconds == 120
    assert str(settings.vlm_base_url) == "http://127.0.0.1:11434/v1"
    assert settings.vlm_model == "gemma3:12b"


def test_redis_defaults_to_the_loopback(clean_env):
    assert str(Settings(_env_file=None).redis_url) == "redis://127.0.0.1:6379/0"


@pytest.mark.parametrize("field", ["serpapi_key", "vlm_api_key", "chat_api_key"])
@pytest.mark.parametrize(
    "value", ['"abc123"', "'abc123'", 'abc123"', " abc123", "abc123\n", '"abc123']
)
def test_a_wrapped_key_is_rejected_without_echoing_it(clean_env, field, value):
    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None, **{field: value})
    text = str(caught.value)
    assert "must not be wrapped in quotes or whitespace" in text
    assert "abc123" not in text


@pytest.mark.parametrize("field", ["serpapi_key", "vlm_api_key", "chat_api_key"])
def test_a_clean_or_absent_key_is_accepted(clean_env, field):
    assert Settings(_env_file=None, **{field: "abc123"}).model_fields_set == {field}
    assert getattr(Settings(_env_file=None, **{field: None}), field) is None
    assert getattr(Settings(_env_file=None), field) is None


def test_refine_fetch_deadline_defaults_to_thirty_seconds_and_must_be_positive(
    clean_env,
):
    assert Settings(_env_file=None).refine_fetch_deadline_seconds == 30
    with pytest.raises(ValidationError):
        Settings(_env_file=None, refine_fetch_deadline_seconds=0)


def test_port_defaults_to_8000(clean_env):
    assert Settings(_env_file=None).port == 8000


@pytest.mark.parametrize("value", ["0", "70000"])
def test_port_outside_the_valid_range_is_rejected(clean_env, value):
    clean_env.setenv("COOLHUNTER_PORT", value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize("value", [1, 65535])
def test_port_bounds_are_accepted(clean_env, value):
    clean_env.setenv("COOLHUNTER_PORT", str(value))
    assert Settings(_env_file=None).port == value


def test_chat_settings_defaults(clean_env):
    settings = Settings(_env_file=None)
    assert settings.chat_enabled is False
    assert str(settings.chat_base_url) == "http://127.0.0.1:11434/v1"
    assert settings.chat_model == "llama3.2"
    assert settings.chat_api_key is None
    assert settings.chat_timeout_seconds == 45
    assert settings.chat_max_tool_calls == 6


def test_chat_settings_are_read_from_the_environment(clean_env):
    clean_env.setenv("COOLHUNTER_CHAT_ENABLED", "true")
    clean_env.setenv("COOLHUNTER_CHAT_BASE_URL", "https://openrouter.ai/api/v1")
    clean_env.setenv("COOLHUNTER_CHAT_MODEL", "some/model")
    clean_env.setenv("COOLHUNTER_CHAT_API_KEY", "abc123")
    settings = Settings(_env_file=None)
    assert settings.chat_enabled is True
    assert settings.chat_base_url.host == "openrouter.ai"
    assert settings.chat_model == "some/model"
    assert settings.chat_api_key is not None
    assert settings.chat_api_key.get_secret_value() == "abc123"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("chat_timeout_seconds", 0),
        ("chat_max_tool_calls", 0),
        ("chat_model", ""),
    ],
)
def test_chat_limits_are_validated(clean_env, field, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})


# Shopper settings (D1). Vercel injects some names without our prefix.

VERCEL_ALIASES = {
    "database_url": "DATABASE_URL",
    "database_url_unpooled": "DATABASE_URL_UNPOOLED",
    "blob_read_write_token": "BLOB_READ_WRITE_TOKEN",
    "gateway_api_key": "AI_GATEWAY_API_KEY",
    "cron_secret": "CRON_SECRET",
    "closet_read_secret": "CLOSET_READ_SECRET",
    "logfire_token": "LOGFIRE_TOKEN",
    "logfire_api_key": "LOGFIRE_API_KEY",
}
SHOPPER_SECRETS = [
    "database_url",
    "database_url_unpooled",
    "user_key_secret",
    "blob_read_write_token",
    "gateway_api_key",
    "cron_secret",
    "closet_read_secret",
    "logfire_token",
    "logfire_api_key",
]
DATABASE_FIELDS = ["database_url", "database_url_unpooled"]


@pytest.fixture
def shopper_env(clean_env):
    """clean_env, plus the bare names Vercel injects, so the host can't leak in."""
    for name in [
        *VERCEL_ALIASES.values(),
        "PORT",
        "BLOB_STORE_ID",
        "CLERK_PUBLISHABLE_KEY",
        "NEXT_PUBLIC_COOLHUNTER_AUTHENTICATION_CLERK_PUBLISHABLE_KEY",
    ]:
        clean_env.delenv(name, raising=False)
    return clean_env


def _neon_url(fake, host=None):
    password = fake.password(length=16, special_chars=False)
    host = host or fake.hostname()
    return f"postgresql://{fake.user_name()}:{password}@{host}/neondb?sslmode=require"


def _secret_value(fake, field):
    return _neon_url(fake) if field in DATABASE_FIELDS else fake.sha256()


def test_shopper_settings_defaults(shopper_env):
    settings = Settings(_env_file=None)
    for field in SHOPPER_SECRETS:
        assert getattr(settings, field) is None
    assert settings.clerk_issuer is None
    assert settings.clerk_jwks_url is None
    assert settings.clerk_authorized_parties == []
    assert str(settings.gateway_base_url) == "https://ai-gateway.vercel.sh/v1"
    assert settings.shopper_model


@pytest.mark.parametrize(("field", "bare"), list(VERCEL_ALIASES.items()))
def test_each_bare_vercel_name_is_read(shopper_env, fake, field, bare):
    value = _secret_value(fake, field)
    shopper_env.setenv(bare, value)
    assert getattr(Settings(_env_file=None), field).get_secret_value() == value


@pytest.mark.parametrize(("field", "bare"), list(VERCEL_ALIASES.items()))
def test_each_prefixed_name_is_read(shopper_env, fake, field, bare):
    value = _secret_value(fake, field)
    shopper_env.setenv(f"COOLHUNTER_{bare}", value)
    assert getattr(Settings(_env_file=None), field).get_secret_value() == value


@pytest.mark.parametrize(("field", "bare"), list(VERCEL_ALIASES.items()))
def test_the_prefixed_name_beats_the_bare_one(shopper_env, fake, field, bare):
    prefixed, plain = _secret_value(fake, field), _secret_value(fake, field)
    shopper_env.setenv(f"COOLHUNTER_{bare}", prefixed)
    shopper_env.setenv(bare, plain)
    assert getattr(Settings(_env_file=None), field).get_secret_value() == prefixed


# The Vercel project's Neon integration injects its URLs under a custom prefix.
NEON_STORAGE_NAMES = {
    "database_url": "COOLHUNTER_STORAGE_DATABASE_URL",
    "database_url_unpooled": "COOLHUNTER_STORAGE_DATABASE_URL_UNPOOLED",
}


@pytest.mark.parametrize(("field", "name"), list(NEON_STORAGE_NAMES.items()))
def test_each_neon_storage_name_is_read(shopper_env, fake, field, name):
    value = _neon_url(fake)
    shopper_env.setenv(name, value)
    assert getattr(Settings(_env_file=None), field).get_secret_value() == value


@pytest.mark.parametrize(("field", "name"), list(NEON_STORAGE_NAMES.items()))
def test_the_prefixed_name_beats_the_neon_storage_one(shopper_env, fake, field, name):
    prefixed, storage = _neon_url(fake), _neon_url(fake)
    shopper_env.setenv(f"COOLHUNTER_{VERCEL_ALIASES[field]}", prefixed)
    shopper_env.setenv(name, storage)
    assert getattr(Settings(_env_file=None), field).get_secret_value() == prefixed


@pytest.mark.parametrize(("field", "name"), list(NEON_STORAGE_NAMES.items()))
def test_the_neon_storage_name_beats_the_bare_one(shopper_env, fake, field, name):
    storage, bare = _neon_url(fake), _neon_url(fake)
    shopper_env.setenv(name, storage)
    shopper_env.setenv(VERCEL_ALIASES[field], bare)
    assert getattr(Settings(_env_file=None), field).get_secret_value() == storage


def test_blob_store_id_defaults_to_none(shopper_env):
    assert Settings(_env_file=None).blob_store_id is None


@pytest.mark.parametrize("name", ["COOLHUNTER_BLOB_STORE_ID", "BLOB_STORE_ID"])
def test_blob_store_id_is_read(shopper_env, name):
    shopper_env.setenv(name, "store_abc123")
    assert Settings(_env_file=None).blob_store_id == "store_abc123"


def test_the_prefixed_blob_store_id_beats_the_bare_one(shopper_env):
    shopper_env.setenv("COOLHUNTER_BLOB_STORE_ID", "store_prefixed")
    shopper_env.setenv("BLOB_STORE_ID", "store_bare")
    assert Settings(_env_file=None).blob_store_id == "store_prefixed"


def test_blob_store_id_can_be_set_by_name(shopper_env):
    settings = Settings(_env_file=None, blob_store_id="store_abc123")
    assert settings.blob_store_id == "store_abc123"


def test_the_bare_port_is_read(shopper_env):
    shopper_env.setenv("PORT", "3001")
    assert Settings(_env_file=None).port == 3001


def test_the_prefixed_port_beats_the_bare_one(shopper_env):
    shopper_env.setenv("COOLHUNTER_PORT", "9001")
    shopper_env.setenv("PORT", "3001")
    assert Settings(_env_file=None).port == 9001


def test_an_out_of_range_bare_port_is_rejected(shopper_env):
    shopper_env.setenv("PORT", "70000")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    "field", [*VERCEL_ALIASES, "user_key_secret", "port", "shopper_model"]
)
def test_aliased_and_new_fields_can_be_set_by_name(shopper_env, field):
    assert field in Settings.model_fields
    value = (
        3001
        if field == "port"
        else "postgres://u:p@h/db"
        if field in DATABASE_FIELDS
        else "abc123"
    )
    assert Settings(_env_file=None, **{field: value}).model_fields_set == {field}


def test_unprefixed_names_without_an_alias_are_ignored(shopper_env, fake):
    shopper_env.setenv("USER_KEY_SECRET", fake.sha256())
    shopper_env.setenv("SHOPPER_MODEL", "other/model")
    settings = Settings(_env_file=None)
    assert settings.user_key_secret is None
    assert settings.shopper_model != "other/model"


def test_clerk_and_gateway_settings_are_read_from_the_environment(shopper_env, fake):
    issuer = f"https://{fake.domain_word()}.clerk.accounts.dev"
    shopper_env.setenv("COOLHUNTER_CLERK_ISSUER", issuer)
    shopper_env.setenv("COOLHUNTER_CLERK_JWKS_URL", f"{issuer}/.well-known/jwks.json")
    shopper_env.setenv("COOLHUNTER_GATEWAY_BASE_URL", "https://gateway.example.com/v1")
    shopper_env.setenv("COOLHUNTER_SHOPPER_MODEL", "openai/gpt-4o-mini")
    settings = Settings(_env_file=None)
    assert str(settings.clerk_issuer).rstrip("/") == issuer
    assert str(settings.clerk_jwks_url).endswith("/.well-known/jwks.json")
    assert settings.gateway_base_url.host == "gateway.example.com"
    assert settings.shopper_model == "openai/gpt-4o-mini"


@pytest.mark.parametrize(
    ("raw", "parties"),
    [
        ("https://a.example.com", ["https://a.example.com"]),
        (
            "https://a.example.com,http://localhost:3000",
            ["https://a.example.com", "http://localhost:3000"],
        ),
        (
            " https://a.example.com , http://localhost:3000 ,",
            ["https://a.example.com", "http://localhost:3000"],
        ),
        ("", []),
    ],
)
def test_authorized_parties_are_parsed_from_a_comma_string(shopper_env, raw, parties):
    shopper_env.setenv("COOLHUNTER_CLERK_AUTHORIZED_PARTIES", raw)
    assert Settings(_env_file=None).clerk_authorized_parties == parties


def test_authorized_parties_also_accept_a_json_list(shopper_env):
    shopper_env.setenv(
        "COOLHUNTER_CLERK_AUTHORIZED_PARTIES", '["https://a.example.com"]'
    )
    assert Settings(_env_file=None).clerk_authorized_parties == [
        "https://a.example.com"
    ]


def test_authorized_parties_accept_a_list_by_name(shopper_env):
    settings = Settings(
        _env_file=None, clerk_authorized_parties=["https://a.example.com"]
    )
    assert settings.clerk_authorized_parties == ["https://a.example.com"]


@pytest.mark.parametrize(
    "field", ["clerk_issuer", "clerk_jwks_url", "gateway_base_url"]
)
def test_shopper_urls_must_be_http(shopper_env, field):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: "not a url"})


def test_shopper_model_must_not_be_empty(shopper_env):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, shopper_model="")


@pytest.mark.parametrize(
    "value",
    [
        "postgres://u:p@ep-x.neon.tech/neondb?sslmode=require",
        "postgresql://u:p@ep-x-pooler.neon.tech/neondb?sslmode=require&channel_binding=require",
    ],
)
@pytest.mark.parametrize("field", DATABASE_FIELDS)
def test_neon_database_urls_are_accepted(shopper_env, field, value):
    assert (
        getattr(Settings(_env_file=None, **{field: value}), field).get_secret_value()
        == value
    )


@pytest.mark.parametrize("value", ["mysql://u:p@h/db", "not a url", "redis://h:6379/0"])
@pytest.mark.parametrize("field", DATABASE_FIELDS)
def test_a_non_postgres_database_url_is_rejected_without_echoing_it(
    shopper_env, field, value
):
    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None, **{field: value})
    assert value not in str(caught.value)


@pytest.mark.parametrize("field", SHOPPER_SECRETS)
@pytest.mark.parametrize("wrap", ['"{}"', "'{}'", " {}", "{}\n", '"{}'])
def test_a_wrapped_shopper_secret_is_rejected_without_echoing_it(
    shopper_env, fake, field, wrap
):
    value = _secret_value(fake, field)
    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None, **{field: wrap.format(value)})
    text = str(caught.value)
    assert "must not be wrapped in quotes or whitespace" in text
    assert value not in text


def test_shopper_secrets_never_render(shopper_env, fake):
    values = {field: _secret_value(fake, field) for field in SHOPPER_SECRETS}
    for field, value in values.items():
        shopper_env.setenv(f"COOLHUNTER_{field.upper()}", value)
    settings = Settings(_env_file=None)
    rendered = (
        repr(settings),
        str(settings),
        str(settings.model_dump()),
        settings.model_dump_json(),
    )
    for field, value in values.items():
        assert getattr(settings, field).get_secret_value() == value
        for text in rendered:
            assert value not in text


def test_mediapipe_models_default_under_weights(clean_env):
    settings = Settings(_env_file=None)
    assert settings.selfie_segmenter_weights == Path(
        "weights/mediapipe/selfie_multiclass_256x256.tflite"
    )
    assert settings.face_landmarker_weights == Path(
        "weights/mediapipe/face_landmarker.task"
    )


def test_mediapipe_model_paths_are_read_from_the_environment(clean_env, tmp_path):
    clean_env.setenv("COOLHUNTER_SELFIE_SEGMENTER_WEIGHTS", str(tmp_path / "s.tflite"))
    clean_env.setenv("COOLHUNTER_FACE_LANDMARKER_WEIGHTS", str(tmp_path / "f.task"))
    settings = Settings(_env_file=None)
    assert settings.selfie_segmenter_weights == tmp_path / "s.tflite"
    assert settings.face_landmarker_weights == tmp_path / "f.task"


def test_catalog_settings_defaults(clean_env):
    settings = Settings(_env_file=None)
    assert settings.catalog_enabled is False
    assert (
        str(settings.shopify_catalog_url) == "https://catalog.shopify.com/api/ucp/mcp"
    )
    assert (
        str(settings.shopify_agent_profile_url)
        == "https://www.coolhunter.app/.well-known/ucp/profile.json"
    )
    assert settings.shopify_api_key is None
    assert settings.shopify_client_secret is None


def test_shopify_secrets_are_secret(clean_env):
    clean_env.setenv("COOLHUNTER_SHOPIFY_API_KEY", "shop-id-123")
    clean_env.setenv("COOLHUNTER_SHOPIFY_CLIENT_SECRET", "shop-secret-456")
    settings = Settings(_env_file=None)
    assert settings.shopify_api_key.get_secret_value() == "shop-id-123"
    assert settings.shopify_client_secret.get_secret_value() == "shop-secret-456"
    for rendered in (repr(settings), str(settings), settings.model_dump_json()):
        assert "shop-id-123" not in rendered
        assert "shop-secret-456" not in rendered


def test_settings_reads_cache_redis_url(clean_env):
    assert Settings(_env_file=None).cache_redis_url is None
    clean_env.setenv("COOLHUNTER_CACHE_REDIS_URL", "")
    assert Settings(_env_file=None).cache_redis_url is None
    clean_env.setenv("COOLHUNTER_CACHE_REDIS_URL", "rediss://user:pw-789@host:6379/0")
    settings = Settings(_env_file=None)
    assert settings.cache_redis_url.get_secret_value().startswith("rediss://")
    for rendered in (repr(settings), str(settings), settings.model_dump_json()):
        assert "pw-789" not in rendered


@pytest.mark.parametrize(
    "url", ["http://host:6379/0", "postgres://u:pw-789@h/db", "host:6379"]
)
def test_cache_redis_url_must_be_a_redis_scheme(clean_env, url):
    clean_env.setenv("COOLHUNTER_CACHE_REDIS_URL", url)
    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None)
    assert "pw-789" not in str(caught.value)
    assert "host:6379" not in str(caught.value)


def test_the_fragrance_mcp_url_defaults_to_the_public_endpoint_and_can_be_overridden(
    clean_env,
):
    assert str(Settings(_env_file=None).tenml_mcp_url) == "https://mcp.10ml.com/mcp"
    clean_env.setenv("COOLHUNTER_TENML_MCP_URL", "https://mcp.example.test/mcp")
    assert str(Settings(_env_file=None).tenml_mcp_url) == "https://mcp.example.test/mcp"


def test_the_fragrance_tools_are_off_by_default_and_can_be_switched_on(clean_env):
    assert Settings(_env_file=None).fragrance_tools_enabled is False
    clean_env.setenv("COOLHUNTER_FRAGRANCE_TOOLS_ENABLED", "true")
    assert Settings(_env_file=None).fragrance_tools_enabled is True
