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


def test_hostname_with_empty_label_is_rejected(clean_env):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, thumbnail_hosts=("a..b",))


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
