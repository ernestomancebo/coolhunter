import pytest
from coolhunter_api.platform.settings import Settings
from pydantic import ValidationError


def test_keiki_defaults(clean_env):
    settings = Settings(_env_file=None)
    assert settings.keiki_enabled is False
    assert settings.keiki_signing_secret is None
    assert settings.keiki_conversation_id is None
    assert settings.keiki_pairing is False
    assert settings.keiki_hosts == ("onkeiki.com",)
    assert settings.keiki_turn_timeout_seconds == 480


def test_enabled_without_a_secret_is_not_a_settings_error(clean_env):
    settings = Settings(_env_file=None, keiki_enabled=True)
    assert settings.keiki_enabled is True
    assert settings.keiki_signing_secret is None


def test_timeout_must_be_positive(clean_env):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, keiki_turn_timeout_seconds=0)


def test_hosts_are_validated_as_bare_hostnames(clean_env):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, keiki_hosts=("https://onkeiki.com",))


@pytest.mark.parametrize(
    "value", ['"abc123"', "'abc123'", 'abc123"', " abc123", "abc123\n", '"abc123']
)
def test_a_wrapped_signing_secret_is_rejected_without_echoing_it(clean_env, value):
    clean_env.setenv("COOLHUNTER_KEIKI_SIGNING_SECRET", value)
    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None)
    text = str(caught.value)
    assert "must not be wrapped in quotes or whitespace" in text
    assert "abc123" not in text


def test_the_signing_secret_never_renders(clean_env):
    clean_env.setenv("COOLHUNTER_KEIKI_SIGNING_SECRET", "placeholder-secret")
    settings = Settings(_env_file=None)
    for rendered in (repr(settings), str(settings), settings.model_dump_json()):
        assert "placeholder-secret" not in rendered
