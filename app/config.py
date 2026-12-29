import os
import secrets
from dataclasses import dataclass, field


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


@dataclass
class Settings:
    database_url: str = field(
        default_factory=lambda: os.environ.get("LIBRARY_DATABASE_URL", "sqlite:///./library.db")
    )
    secret_key: str = field(
        default_factory=lambda: os.environ.get("LIBRARY_SECRET_KEY") or secrets.token_urlsafe(32)
    )
    timezone: str = field(
        default_factory=lambda: os.environ.get("LIBRARY_TIMEZONE", "Asia/Kolkata")
    )
    token_hours: int = field(default_factory=lambda: _int("LIBRARY_TOKEN_HOURS", 12))
    loan_days: int = field(default_factory=lambda: _int("LIBRARY_LOAN_DAYS", 14))
    max_loans: int = field(default_factory=lambda: _int("LIBRARY_MAX_LOANS", 5))
    max_renewals: int = field(default_factory=lambda: _int("LIBRARY_MAX_RENEWALS", 2))
    fine_per_day: int = field(default_factory=lambda: _int("LIBRARY_FINE_PER_DAY", 5))


settings = Settings()
