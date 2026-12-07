"""The opaque key a Conversation is stored under."""

import hashlib
import hmac


def conversation_key(conversation_id: str, secret: str) -> str:
    """Hex HMAC-SHA256 of the id, so the store never sees the raw Conversation id."""
    return hmac.new(
        secret.encode(), conversation_id.encode(), hashlib.sha256
    ).hexdigest()
