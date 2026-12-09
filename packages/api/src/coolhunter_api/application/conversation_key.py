"""The opaque keys a Conversation and a user are stored under."""

import hashlib
import hmac


def conversation_key(conversation_id: str, secret: str) -> str:
    """Hex HMAC-SHA256 of the id, so the store never sees the raw Conversation id."""
    return hmac.new(
        secret.encode(), conversation_id.encode(), hashlib.sha256
    ).hexdigest()


def user_key(owner: str, secret: str) -> str:
    """The user's opaque key: the HMAC of their sign-in id (the Clerk user id in D1).

    Rows and conversation files are kept under it, so neither the store nor the
    model ever sees the raw id.
    """
    return conversation_key(owner, secret)
