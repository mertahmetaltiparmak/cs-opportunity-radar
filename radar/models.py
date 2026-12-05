"""Strict data models, URL canonicalization, and safe date validation."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

VALID_CATEGORIES = (
    "hackathon",
    "competition",
    "bootcamp_training",
    "internship_program",
    "fellowship_workshop",
)

VALID_LOCATIONS = ("online", "onsite", "hybrid")

_TRACKING_PARAM_PREFIXES = ("utm_", "fbclid", "gclid", "mc_", "ref", "source")

_CATEGORY_ALIASES = {
    "hackathon": "hackathon",
    "ideathon": "hackathon",
    "datathon": "competition",
    "competition": "competition",
    "yarisma": "competition",
    "yarışma": "competition",
    "ctf": "competition",
    "bootcamp": "bootcamp_training",
    "bootcamp_training": "bootcamp_training",
    "training": "bootcamp_training",
    "egitim": "bootcamp_training",
    "eğitim": "bootcamp_training",
    "kamp": "bootcamp_training",
    "internship": "internship_program",
    "internship_program": "internship_program",
    "staj": "internship_program",
    "fellowship": "fellowship_workshop",
    "fellowship_workshop": "fellowship_workshop",
    "workshop": "fellowship_workshop",
    "atolye": "fellowship_workshop",
    "atölye": "fellowship_workshop",
}

_LOCATION_ALIASES = {
    "online": "online",
    "remote": "online",
    "cevrimici": "online",
    "çevrimiçi": "online",
    "uzaktan": "online",
    "onsite": "onsite",
    "in-person": "onsite",
    "in_person": "onsite",
    "yuz yuze": "onsite",
    "yüz yüze": "onsite",
    "fiziksel": "onsite",
    "hybrid": "hybrid",
    "hibrit": "hybrid",
}

_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def canonicalize_url(url: str) -> str:
    """Normalize a URL by stripping fragments, tracking params, and trailing slashes."""
    raw = (url or "").strip()
    if not raw:
        return ""

    parsed = urlparse(raw)
    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]

    path = re.sub(r"/{2,}", "/", parsed.path or "/")
    if path != "/" and path.endswith("/"):
        path = path[:-1]

    filtered_params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not any(k.lower().startswith(prefix) for prefix in _TRACKING_PARAM_PREFIXES)
    ]
    filtered_params.sort(key=lambda pair: pair[0].lower())
    query = urlencode(filtered_params)

    return urlunparse((scheme, netloc, path, "", query, ""))


def url_hash(url: str) -> str:
    """Return a deterministic SHA-256 hex digest of a canonicalized URL."""
    canonical = canonicalize_url(url) or (url or "").strip()
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def parse_iso_date_safe(value: Any) -> str | None:
    """Validate an exact YYYY-MM-DD date string; return None for invalid or partial dates."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"null", "none", "belirsiz", "tbd", "n/a"}:
        return None
    match = _ISO_DATE_RE.match(text)
    if not match:
        return None
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return None
    return parsed.isoformat()


def normalize_category(value: Any) -> str:
    """Map category aliases to one of VALID_CATEGORIES."""
    text = str(value or "").strip().lower()
    if text in VALID_CATEGORIES:
        return text
    for alias, normalized in _CATEGORY_ALIASES.items():
        if alias in text:
            return normalized
    return "competition"


def normalize_location(value: Any) -> str:
    """Map location aliases to one of VALID_LOCATIONS."""
    text = str(value or "").strip().lower()
    if text in VALID_LOCATIONS:
        return text
    for alias, normalized in _LOCATION_ALIASES.items():
        if alias in text:
            return normalized
    return "online"


@dataclass
class Opportunity:
    """Normalized, schema-validated CS opportunity record."""

    title: str
    organizer: str
    category: str
    deadline: str | None
    event_date: str | None
    location_type: str
    city: str | None
    tech_tags: list[str]
    summary: str
    prize_or_benefit: str | None
    primary_url: str
    source_urls: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.primary_url = canonicalize_url(self.primary_url) or self.primary_url.strip()
        seen: list[str] = []
        for candidate in [self.primary_url, *self.source_urls]:
            norm = canonicalize_url(candidate) or candidate.strip()
            if norm and norm not in seen:
                seen.append(norm)
        self.source_urls = seen

    @classmethod
    def validate_and_normalize(
        cls, raw: dict[str, Any], fallback_url: str
    ) -> "Opportunity | None":
        """Validate a raw dictionary from an LLM or API and normalize fields."""
        if not isinstance(raw, dict):
            return None

        if raw.get("is_valid") is False:
            return None

        title = str(raw.get("title") or "").strip()
        summary = str(raw.get("summary") or "").strip()
        if len(title) < 4 or len(summary) < 12:
            return None

        organizer = str(raw.get("organizer") or "Belirtilmedi").strip() or "Belirtilmedi"
        category = normalize_category(raw.get("category"))
        deadline = parse_iso_date_safe(raw.get("deadline"))
        event_date = parse_iso_date_safe(raw.get("event_date"))
        location_type = normalize_location(raw.get("location_type"))
        city_raw = raw.get("city")
        city = str(city_raw).strip() if city_raw not in (None, "", "null") else None

        raw_tags = raw.get("tech_tags") or []
        if isinstance(raw_tags, str):
            raw_tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
        tech_tags: list[str] = []
        for tag in raw_tags:
            clean = str(tag).strip()
            if clean and clean not in tech_tags:
                tech_tags.append(clean[:32])
        tech_tags = tech_tags[:8]

        prize_raw = raw.get("prize_or_benefit")
        prize_or_benefit = (
            str(prize_raw).strip() if prize_raw not in (None, "", "null") else None
        )

        primary_url = str(raw.get("primary_url") or raw.get("url") or fallback_url).strip()
        if not primary_url:
            primary_url = fallback_url

        source_urls_raw = raw.get("source_urls") or []
        source_urls = [str(u).strip() for u in source_urls_raw if str(u).strip()]
        if fallback_url:
            source_urls.append(fallback_url)

        return cls(
            title=title[:180],
            organizer=organizer[:120],
            category=category,
            deadline=deadline,
            event_date=event_date,
            location_type=location_type,
            city=city[:80] if city else None,
            tech_tags=tech_tags,
            summary=summary[:500],
            prize_or_benefit=prize_or_benefit[:160] if prize_or_benefit else None,
            primary_url=primary_url,
            source_urls=source_urls,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize to JSON-compatible dictionary."""
        return {
            "title": self.title,
            "organizer": self.organizer,
            "category": self.category,
            "deadline": self.deadline,
            "event_date": self.event_date,
            "location_type": self.location_type,
            "city": self.city,
            "tech_tags": list(self.tech_tags),
            "summary": self.summary,
            "prize_or_benefit": self.prize_or_benefit,
            "primary_url": self.primary_url,
            "source_urls": list(self.source_urls),
        }


@dataclass
class CandidateLink:
    """A discovered opportunity or detail page candidate awaiting Stage 2 processing."""

    url: str
    source_name: str
    discovery_type: str  # "api" | "rss" | "listing" | "search" | "demo"
    prefetched_markdown: str | None = None
    structured_opportunity: Opportunity | None = None


@dataclass
class ExtractionBatch:
    """Stage 2 extraction result supporting multiple events on a single web page."""

    events: list[Opportunity] = field(default_factory=list)
