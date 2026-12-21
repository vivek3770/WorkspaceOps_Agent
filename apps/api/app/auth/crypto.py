"""Token encryption at rest (Fernet) and one-way SHA-256 hashing helpers."""

from __future__ import annotations

import hashlib
import secrets

from cryptography.fernet import Fernet


class TokenCipher:
    """Encrypt and decrypt sensitive tokens using Fernet (AES-128-CBC + HMAC-SHA256)."""

    def __init__(self, key: str) -> None:
        if not key:
            raise ValueError("TOKEN_ENCRYPTION_KEY must be set before encrypting tokens")
        self._fernet = Fernet(key.encode("ascii"))

    def encrypt(self, plaintext: str) -> str:
        """Encrypt plaintext string into a UTF-8 Fernet token."""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> str:
        """Decrypt a Fernet token back to plaintext."""
        return self._fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")


def hash_secret(value: str) -> str:
    """Return a SHA-256 hex digest so raw session/state tokens are never stored."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def generate_random_token(num_bytes: int = 32) -> str:
    """Generate a URL-safe cryptographically random token."""
    return secrets.token_urlsafe(num_bytes)
