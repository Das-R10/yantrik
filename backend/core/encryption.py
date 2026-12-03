"""
Encryption for storing user API keys at rest.
Uses Fernet (AES-128-CBC + HMAC-SHA256) from cryptography lib.
Key is derived from ENCRYPTION_SECRET in .env.
The Fernet instance is cached per secret to avoid re-deriving on every call.
"""
import base64
import hashlib
from cryptography.fernet import Fernet

from core.config import get_encryption_secret

_fernet_cache: tuple[str, Fernet] | None = None


def _get_fernet() -> Fernet:
    global _fernet_cache
    secret = get_encryption_secret()
    if _fernet_cache is None or _fernet_cache[0] != secret:
        key = hashlib.sha256(secret.encode()).digest()
        fernet_key = base64.urlsafe_b64encode(key)
        _fernet_cache = (secret, Fernet(fernet_key))
    return _fernet_cache[1]


def encrypt(plain: str) -> str:
    return _get_fernet().encrypt(plain.encode()).decode()


def decrypt(token: str) -> str:
    return _get_fernet().decrypt(token.encode()).decode()
