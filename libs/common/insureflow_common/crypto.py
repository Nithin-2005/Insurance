"""Application-level field encryption for highly sensitive columns
(health declarations, KYC numbers, income).

Defence in depth on top of PostgreSQL Flexible Server's storage encryption
(AES-256, customer-managed key in Key Vault). The data key is a Key Vault
secret mounted via CSI; rotation = add new key first in FIELD_ENCRYPTION_KEYS.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os

from cryptography.fernet import Fernet, MultiFernet

_DEV_KEY = "8xR2b0Vq0mN7lS4wq3uYyqF6f1C9wKX1tJmJwq0dA2E="  # local/test only


class FieldCipher:
    def __init__(self, keys: list[str] | None = None) -> None:
        raw = keys or [k for k in os.getenv("FIELD_ENCRYPTION_KEYS", _DEV_KEY).split(",") if k]
        self._f = MultiFernet([Fernet(k.encode()) for k in raw])
        self._pepper = os.getenv("HASH_PEPPER", "dev-pepper").encode()

    def encrypt(self, value) -> str | None:
        if value is None:
            return None
        return self._f.encrypt(json.dumps(value).encode()).decode()

    def decrypt(self, token: str | None):
        if token is None:
            return None
        return json.loads(self._f.decrypt(token.encode()))

    def blind_index(self, value: str) -> str:
        """Deterministic keyed hash -> lets us detect duplicate KYC numbers without storing them."""
        return hmac.new(self._pepper, value.strip().upper().encode(), hashlib.sha256).hexdigest()


cipher = FieldCipher()
