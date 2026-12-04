import os
from dataclasses import dataclass

DEFAULT_LOCK_TTL_SECONDS = 1800
DEFAULT_SUMMARY_MAX_CHARS = 150
DEFAULT_REASON_MIN_CHARS = 5
DEFAULT_REVIEWER_ROLES = ("member_manager", "content_operator")
DEFAULT_GATEWAY_SIGNATURE_SKEW_SECONDS = 300


class ConfigurationError(RuntimeError):
    """Raised when a required environment variable is missing."""


@dataclass(frozen=True)
class Settings:
    database_url: str
    lock_ttl_seconds: int = DEFAULT_LOCK_TTL_SECONDS
    summary_max_chars: int = DEFAULT_SUMMARY_MAX_CHARS
    reason_min_chars: int = DEFAULT_REASON_MIN_CHARS
    reviewer_roles: tuple[str, ...] = DEFAULT_REVIEWER_ROLES
    link_probe_mode: str = "rule"
    gateway_shared_secret: str = ""
    gateway_signature_skew_seconds: int = DEFAULT_GATEWAY_SIGNATURE_SKEW_SECONDS


def load_settings() -> Settings:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise ConfigurationError(
            "DATABASE_URL is required; provide a postgresql+psycopg connection string"
        )
    return Settings(
        database_url=url,
        lock_ttl_seconds=int(os.environ.get("LOCK_TTL_SECONDS", DEFAULT_LOCK_TTL_SECONDS)),
        summary_max_chars=int(os.environ.get("SUMMARY_MAX_CHARS", DEFAULT_SUMMARY_MAX_CHARS)),
        reason_min_chars=int(os.environ.get("REASON_MIN_CHARS", DEFAULT_REASON_MIN_CHARS)),
        link_probe_mode=os.environ.get("LINK_PROBE_MODE", "rule"),
        gateway_shared_secret=os.environ.get("GATEWAY_SHARED_SECRET", "").strip(),
        gateway_signature_skew_seconds=int(
            os.environ.get("GATEWAY_SIGNATURE_SKEW_SECONDS", DEFAULT_GATEWAY_SIGNATURE_SKEW_SECONDS)
        ),
    )


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = load_settings()
    return _settings


def reset_settings() -> None:
    global _settings
    _settings = None
