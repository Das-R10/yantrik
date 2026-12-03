"""
Centralized environment and production configuration validation for Yantrik.

Enforces strong, non-placeholder secrets and explicit CORS origins in production
while preserving convenient defaults for local development and Electron desktop mode.
"""
import os
from urllib.parse import urlparse

DEV_JWT_FALLBACK = "yantrik-secret-change-in-prod"
DEV_ENCRYPTION_FALLBACK = "yantrik-default-change-in-prod-please"

_KNOWN_PLACEHOLDERS = {
    DEV_JWT_FALLBACK,
    DEV_ENCRYPTION_FALLBACK,
    "change-this-to-random-32-byte-hex-string",
    "change-this-to-different-random-32-byte-hex-string",
    "your-super-secret-jwt-key-change-this",
    "another-secret-for-encryption",
}

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def get_allowed_origins() -> list[str]:
    """Parse ALLOWED_ORIGINS into normalized origin strings without trailing slashes."""
    raw = os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:3000,http://localhost:5173,http://localhost:8000",
    )
    return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]


def _is_local_origin(origin: str) -> bool:
    if origin == "*":
        return False
    parsed = urlparse(origin)
    return (parsed.hostname or "").lower() in _LOCAL_HOSTS


def is_production() -> bool:
    """
    Determine whether the backend is running in production mode.

    Production is active when ENVIRONMENT/APP_ENV/YANTRIK_ENV is 'production'/'prod',
    or when ALLOWED_ORIGINS contains any non-localhost origin.
    """
    env_name = (
        os.getenv("ENVIRONMENT")
        or os.getenv("APP_ENV")
        or os.getenv("YANTRIK_ENV")
        or ""
    ).strip().lower()
    if env_name in {"production", "prod"}:
        return True
    if env_name in {"development", "dev", "test", "testing", "local"}:
        return False

    origins = get_allowed_origins()
    return any(not _is_local_origin(origin) for origin in origins)


def is_insecure_secret(value: str) -> bool:
    """Return True if a secret is empty, too short, or a known placeholder/default."""
    cleaned = value.strip()
    if len(cleaned) < 32:
        return True
    lowered = cleaned.lower()
    if lowered in _KNOWN_PLACEHOLDERS:
        return True
    if lowered.startswith(("change-this", "your-", "replace-me")):
        return True
    return False


def get_jwt_secret() -> str:
    """Return JWT signing secret; fail fast in production if missing or insecure."""
    val = os.getenv("JWT_SECRET", "").strip()
    if is_production():
        if not val or is_insecure_secret(val):
            raise RuntimeError(
                "FATAL: JWT_SECRET must be set to a strong random secret (32+ chars, "
                "non-placeholder) in production. Generate one with: "
                "python -c \"import secrets; print(secrets.token_hex(32))\""
            )
        return val
    return val or DEV_JWT_FALLBACK


def get_encryption_secret() -> str:
    """Return Fernet derivation secret; fail fast in production if missing or insecure."""
    val = os.getenv("ENCRYPTION_SECRET", "").strip()
    if is_production():
        if not val or is_insecure_secret(val):
            raise RuntimeError(
                "FATAL: ENCRYPTION_SECRET must be set to a strong random secret (32+ chars, "
                "non-placeholder) in production. Generate one with: "
                "python -c \"import secrets; print(secrets.token_hex(32))\""
            )
        return val
    return val or DEV_ENCRYPTION_FALLBACK


def validate_production_config() -> list[str]:
    """
    Validate secrets and CORS configuration at startup.

    Raises RuntimeError in production if misconfigured; returns warning messages in dev.
    """
    warnings: list[str] = []
    jwt_secret = get_jwt_secret()
    enc_secret = get_encryption_secret()
    origins = get_allowed_origins()

    if is_production():
        if "*" in origins:
            raise RuntimeError(
                "FATAL: ALLOWED_ORIGINS cannot contain '*' in production. "
                "Specify explicit origin URLs (e.g. https://app.yourdomain.com)."
            )
        if not origins:
            raise RuntimeError(
                "FATAL: ALLOWED_ORIGINS cannot be empty in production."
            )
    else:
        if is_insecure_secret(jwt_secret):
            warnings.append("WARNING: JWT_SECRET is using a development/placeholder value.")
        if is_insecure_secret(enc_secret):
            warnings.append("WARNING: ENCRYPTION_SECRET is using a development/placeholder value.")

    return warnings
