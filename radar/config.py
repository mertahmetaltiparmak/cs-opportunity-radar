"""Configuration, environment loading, and Istanbul timezone utilities."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def _load_istanbul_tz():
    """Return Europe/Istanbul timezone, falling back to fixed UTC+3 on Windows without tzdata."""
    try:
        return ZoneInfo("Europe/Istanbul")
    except ZoneInfoNotFoundError:
        # Türkiye permanently observes UTC+3 year-round.
        return timezone(timedelta(hours=3), name="Europe/Istanbul")


ISTANBUL_TZ = _load_istanbul_tz()


def now_istanbul() -> datetime:
    """Return the current datetime in Europe/Istanbul."""
    return datetime.now(ISTANBUL_TZ)


def today_istanbul() -> date:
    """Return today's date in Europe/Istanbul."""
    return now_istanbul().date()


def today_istanbul_iso() -> str:
    """Return today's ISO-8601 date string (YYYY-MM-DD) in Europe/Istanbul."""
    return today_istanbul().isoformat()


def load_dotenv_file(path: str | Path = ".env") -> None:
    """Load simple KEY=VALUE lines from a .env file without overwriting existing env vars."""
    env_path = Path(path)
    if not env_path.is_file():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and (
            (value[0] == '"' and value[-1] == '"')
            or (value[0] == "'" and value[-1] == "'")
        ):
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


DEFAULT_SEED_LISTING_SOURCES: list[dict[str, str]] = [
    {"name": "Coderspace", "url": "https://coderspace.io/etkinlikler"},
    {"name": "Youthall", "url": "https://www.youthall.com/tr/events/"},
    {"name": "Patika.dev", "url": "https://www.patika.dev/bootcamps"},
    {"name": "BTK Akademi", "url": "https://www.btkakademi.gov.tr/portal/event"},
    {"name": "Teknofest", "url": "https://www.teknofest.org/tr/yarismalar/"},
    {"name": "Kommunity", "url": "https://kommunity.com/discover/events"},
    {"name": "MLH", "url": "https://mlh.io/seasons/2027/events"},
]

DEFAULT_SEARCH_QUERIES: list[str] = [
    '"hackathon" "son başvuru" Türkiye yazılım',
    '"yapay zeka yarışması" OR "siber güvenlik yarışması" başvuru',
    '"bootcamp" "bilgisayar mühendisliği" ücretsiz başvuru',
    '"coding competition" OR "AI hackathon" online registration open',
]

DEFAULT_RSS_FEEDS: list[dict[str, str]] = []


@dataclass
class Settings:
    """Runtime settings loaded from environment variables."""

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash"
    tavily_api_key: str = ""
    serper_api_key: str = ""
    jina_api_key: str = ""
    kaggle_username: str = ""
    kaggle_key: str = ""
    supabase_url: str = ""
    supabase_service_key: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    db_path: str = "data/opportunities.db"
    http_timeout: int = 20
    seed_listing_sources: list[dict[str, str]] = field(
        default_factory=lambda: list(DEFAULT_SEED_LISTING_SOURCES)
    )
    search_queries: list[str] = field(
        default_factory=lambda: list(DEFAULT_SEARCH_QUERIES)
    )
    rss_feeds: list[dict[str, str]] = field(
        default_factory=lambda: list(DEFAULT_RSS_FEEDS)
    )

    @classmethod
    def from_env(cls, env_path: str | Path = ".env") -> "Settings":
        """Build Settings from .env (if present) and process environment."""
        load_dotenv_file(env_path)
        return cls(
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash").strip() or "gemini-3.5-flash",
            tavily_api_key=os.getenv("TAVILY_API_KEY", "").strip(),
            serper_api_key=os.getenv("SERPER_API_KEY", "").strip(),
            jina_api_key=os.getenv("JINA_API_KEY", "").strip(),
            kaggle_username=os.getenv("KAGGLE_USERNAME", "").strip(),
            kaggle_key=os.getenv("KAGGLE_KEY", "").strip(),
            supabase_url=os.getenv("SUPABASE_URL", "").strip().rstrip("/"),
            supabase_service_key=os.getenv("SUPABASE_SERVICE_KEY", "").strip(),
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
            db_path=os.getenv("DB_PATH", "data/opportunities.db").strip() or "data/opportunities.db",
        )

    def integration_status(self) -> dict[str, bool]:
        """Return availability flags for external integrations."""
        return {
            "gemini_llm": bool(self.gemini_api_key),
            "tavily_search": bool(self.tavily_api_key),
            "serper_search": bool(self.serper_api_key),
            "jina_reader": bool(self.jina_api_key),
            "kaggle_api": bool(self.kaggle_username and self.kaggle_key),
            "supabase_sync": bool(self.supabase_url and self.supabase_service_key),
            "telegram_bot": bool(self.telegram_bot_token and self.telegram_chat_id),
        }
