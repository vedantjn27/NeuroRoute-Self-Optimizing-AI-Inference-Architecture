"""Cryptographic API keys. Never log raw credentials."""

import hashlib
import secrets


def generate_api_key() -> str:
    return secrets.token_urlsafe(48)


def hash_api_key(value: str) -> str:
    # SHA-256 is appropriate for high-entropy random keys, not user passwords.
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
