"""Environment-backed configuration for SeasonShield v2 (no hardcoded secrets)."""

from __future__ import annotations

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
V2_DATA_DIR = BACKEND_DIR / "data" / "v2"
DEFAULT_SQLITE_PATH = V2_DATA_DIR / "seasonshield_v2.db"

DEFAULT_DEV_ORIGINS = (
    "http://localhost:3000,"
    "http://localhost:5173,"
    "http://127.0.0.1:3000,"
    "http://127.0.0.1:5173"
)

JWT_ALGORITHM = "HS256"
JWT_ISSUER = "seasonshield-v2"
MIN_JWT_SECRET_LEN = 32


def get_database_url() -> str:
    """Return configured SQLAlchemy database URL (defaults to local SQLite file)."""
    env_url = os.getenv("V2_DATABASE_URL") or os.getenv("DATABASE_URL")
    if env_url and env_url.strip():
        return env_url.strip()
    V2_DATA_DIR.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"


def get_jwt_secret() -> str:
    """Return JWT signing secret from environment; fail closed if missing/weak."""
    secret = os.getenv("JWT_SECRET", "")
    if not secret or len(secret) < MIN_JWT_SECRET_LEN:
        raise RuntimeError(
            "JWT_SECRET environment variable must be set to a random string "
            f"of at least {MIN_JWT_SECRET_LEN} characters."
        )
    return secret


def get_token_expire_minutes() -> int:
    raw = os.getenv("V2_TOKEN_EXPIRE_MINUTES", "60")
    try:
        minutes = int(raw)
    except ValueError as exc:
        raise RuntimeError("V2_TOKEN_EXPIRE_MINUTES must be an integer.") from exc
    if not (1 <= minutes <= 10080):
        raise RuntimeError("V2_TOKEN_EXPIRE_MINUTES must be between 1 and 10080.")
    return minutes


def get_allowed_origins() -> list[str]:
    raw = os.getenv("V2_ALLOWED_ORIGINS") or os.getenv("ALLOWED_ORIGINS") or DEFAULT_DEV_ORIGINS
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    return origins


# ---------------------------------------------------------------------------
# Milestone 4 automation, alerting & admin configuration (Option A)
# ---------------------------------------------------------------------------

MIN_ADMIN_API_KEY_LEN = 32


def get_admin_api_key() -> str | None:
    """Return V2_ADMIN_API_KEY if valid (>= 32 chars), else None (fail closed)."""
    key = os.getenv("V2_ADMIN_API_KEY", "")
    if not key or len(key) < MIN_ADMIN_API_KEY_LEN:
        return None
    return key


def _get_positive_int_env(name: str, default: int, minimum: int = 1, maximum: int = 86400) -> int:
    raw = os.getenv(name, str(default)).strip()
    try:
        val = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer.") from exc
    if not (minimum <= val <= maximum):
        raise RuntimeError(f"{name} must be between {minimum} and {maximum}.")
    return val


def get_job_lease_seconds() -> int:
    return _get_positive_int_env("V2_JOB_LEASE_SECONDS", 600, minimum=10, maximum=86400)


def get_job_max_retries() -> int:
    return _get_positive_int_env("V2_JOB_MAX_RETRIES", 2, minimum=0, maximum=5)


def get_alert_cooldown_hours() -> dict[str, int]:
    return {
        "INFO": _get_positive_int_env("V2_ALERT_COOLDOWN_HOURS_INFO", 72, minimum=1, maximum=720),
        "MODERATE": _get_positive_int_env("V2_ALERT_COOLDOWN_HOURS_MOD", 24, minimum=1, maximum=720),
        "HIGH": _get_positive_int_env("V2_ALERT_COOLDOWN_HOURS_HIGH", 12, minimum=1, maximum=720),
        "CRITICAL": _get_positive_int_env("V2_ALERT_COOLDOWN_HOURS_CRIT", 6, minimum=1, maximum=720),
    }


# ---------------------------------------------------------------------------
# Milestone 5 Browser Web Push configuration (fail-closed)
# ---------------------------------------------------------------------------


def get_vapid_public_key() -> str | None:
    val = os.getenv("VAPID_PUBLIC_KEY", "").strip()
    return val or None


def get_vapid_private_key() -> str | None:
    val = os.getenv("VAPID_PRIVATE_KEY", "").strip()
    return val or None


def get_vapid_subject() -> str | None:
    val = os.getenv("VAPID_SUBJECT", "").strip()
    if not val:
        return None
    if not (val.startswith("mailto:") or val.startswith("https://")):
        return None
    return val


def get_push_encryption_keys() -> list[str]:
    """Return ordered Fernet keys (newest first) from PUSH_ENCRYPTION_KEYS or PUSH_ENCRYPTION_KEY."""
    multi = os.getenv("PUSH_ENCRYPTION_KEYS", "").strip()
    if multi:
        return [k.strip() for k in multi.split(",") if k.strip()]
    single = os.getenv("PUSH_ENCRYPTION_KEY", "").strip()
    return [single] if single else []


def get_push_encryption_key_version() -> str:
    return (os.getenv("PUSH_ENCRYPTION_KEY_VERSION", "k1").strip() or "k1")[:16]


def get_push_max_attempts() -> int:
    return _get_positive_int_env("V2_PUSH_MAX_ATTEMPTS", 3, minimum=1, maximum=5)


def get_push_timeout_seconds() -> int:
    return _get_positive_int_env("V2_PUSH_TIMEOUT_SECONDS", 10, minimum=2, maximum=30)


def get_push_stale_sending_seconds() -> int:
    return _get_positive_int_env("V2_PUSH_STALE_SENDING_SECONDS", 300, minimum=30, maximum=3600)


def get_push_max_consecutive_failures() -> int:
    return _get_positive_int_env("V2_PUSH_MAX_CONSECUTIVE_FAILURES", 10, minimum=3, maximum=50)
