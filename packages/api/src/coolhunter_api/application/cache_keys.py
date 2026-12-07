import hashlib
from datetime import UTC, datetime

from coolhunter_api.domain.description import Description, normalise

SEARCH_SCHEMA_VERSION = 1
# Bump when the describer prompt changes, so descriptions cached in the old style are not served.
PROMPT_VERSION = "2"
# The same for the person describer prompt: bump it when that prompt changes.
PERSON_PROMPT_VERSION = "1"


def _sha256(data: str | bytes) -> str:
    raw = data.encode() if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def crop_hash(crop: bytes) -> str:
    return _sha256(crop)


def description_key(
    crop_hash: str,
    hinted: bool,
    model_id: str,
    prompt_version: str = PROMPT_VERSION,
) -> str:
    """A description depends on the model and the prompt that wrote it, so both are part of the key."""
    mode = "hint" if hinted else "plain"
    return f"description:p{prompt_version}:{model_id}:{mode}:{crop_hash}"


def person_garments_key(
    person_crop_hash: str,
    model_id: str,
    prompt_version: str = PERSON_PROMPT_VERSION,
) -> str:
    """The garments listed for one person crop, by the model and prompt that listed them."""
    return f"person-garments:p{prompt_version}:{model_id}:{person_crop_hash}"


def search_key(
    description: Description,
    gl: str,
    hl: str,
    engine: str,
    schema: int = SEARCH_SCHEMA_VERSION,
) -> str:
    digest = _sha256("\x1f".join([normalise(description.text), gl, hl, engine]))
    return f"search:v{schema}:{digest}"


def embedding_key(url: str, embedder_name: str, revision: str) -> str:
    return f"embedding:{embedder_name}:{revision}:{_sha256(url)}"


def quota_period(now: datetime) -> str:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("quota_period needs a timezone-aware datetime")
    return now.astimezone(UTC).strftime("%Y-%m")
