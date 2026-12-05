"""Stage 1 Discovery Collectors: Official APIs, CTFtime, Codeforces, LeetCode, Sitemaps, RSS, Search, and Demo."""

from __future__ import annotations

import base64
import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from radar.config import ISTANBUL_TZ, Settings, today_istanbul
from radar.extractor import (
    WebExtractor,
    extract_links,
    extract_structured_page_metadata,
    html_to_markdown,
)
from radar.models import CandidateLink, Opportunity, parse_iso_date_safe

_DETAIL_PATH_KEYWORDS = (
    "/hackathon",
    "/hackathons/",
    "/etkinlik",
    "/event",
    "/yarisma",
    "/competition",
    "/bootcamp",
    "/program",
    "/challenge",
    "/kamp",
    "/egitim",
)

_SKIP_LINK_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".pdf",
    ".zip",
    ".css",
    ".js",
)

_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

_ENGLISH_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


def _parse_english_date_range(text: str) -> str | None:
    """Parse Devpost-style ranges like 'Dec 01 - Dec 20, 2026' into end-date YYYY-MM-DD."""
    cleaned = " ".join((text or "").replace("–", "-").split())
    if not cleaned:
        return None
    year_matches = re.findall(r"\b(20\d{2})\b", cleaned)
    if not year_matches:
        return None
    end_year = int(year_matches[-1])

    # Match the last 'Month DD' occurrence (submission deadline / period end)
    month_day_matches = re.findall(r"\b([A-Za-z]{3,9})\s+(\d{1,2})\b", cleaned)
    if not month_day_matches:
        return None
    month_name, day_str = month_day_matches[-1]
    month = _ENGLISH_MONTHS.get(month_name.lower())
    if not month:
        return None
    try:
        return datetime(end_year, month, int(day_str)).date().isoformat()
    except ValueError:
        return None


def _http_get_json(url: str, headers: dict[str, str] | None = None, timeout: int = 20) -> Any:
    req = Request(
        url,
        headers={
            "User-Agent": _BROWSER_UA,
            "Accept": "application/json",
            **(headers or {}),
        },
    )
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _http_post_json(
    url: str, payload: dict[str, Any], headers: dict[str, str] | None = None, timeout: int = 20
) -> Any:
    data = json.dumps(payload).encode("utf-8")
    req = Request(
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": _BROWSER_UA,
            **(headers or {}),
        },
    )
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


class DevpostCollector:
    """Fetch upcoming/open hackathons from Devpost's public JSON API."""

    API_URL = "https://devpost.com/api/hackathons?status[]=upcoming&status[]=open"

    def __init__(self, timeout: int = 20) -> None:
        self.timeout = timeout

    def collect(self, limit: int = 12) -> list[CandidateLink]:
        try:
            data = _http_get_json(self.API_URL, timeout=self.timeout)
        except Exception:
            return []

        candidates: list[CandidateLink] = []
        for item in (data.get("hackathons") or [])[:limit]:
            url = str(item.get("url") or "").strip()
            title = str(item.get("title") or "").strip()
            if not url or not title:
                continue

            themes = [
                str(t.get("name") or "").strip()
                for t in (item.get("themes") or [])
                if isinstance(t, dict) and t.get("name")
            ]
            location_obj = item.get("displayed_location") or {}
            location_str = str(location_obj.get("location") or "Online")
            location_type = "online" if "online" in location_str.lower() else "onsite"

            raw_deadline = item.get("submission_deadline") or item.get("end_date")
            deadline = parse_iso_date_safe(str(raw_deadline)[:10]) if raw_deadline else None
            if not deadline and item.get("submission_period_dates"):
                deadline = _parse_english_date_range(str(item["submission_period_dates"]))

            prize = str(item.get("prize_amount") or "").strip()
            prize = re.sub(r"<[^>]+>", "", prize).strip() or None

            summary_parts = [
                f"{title} — Devpost üzerinde yayınlanan aktif hackathon.",
                f"Konum: {location_str}.",
            ]
            if item.get("submission_period_dates"):
                summary_parts.append(f"Başvuru Dönemi: {item['submission_period_dates']}.")

            opp = Opportunity.validate_and_normalize(
                {
                    "title": title,
                    "organizer": item.get("organization_name") or "Devpost Community",
                    "category": "hackathon",
                    "deadline": deadline,
                    "event_date": deadline,
                    "location_type": location_type,
                    "city": None if location_type == "online" else location_str,
                    "tech_tags": themes or ["Hackathon", "Software"],
                    "summary": " ".join(summary_parts),
                    "prize_or_benefit": prize,
                    "primary_url": url,
                },
                fallback_url=url,
            )
            if opp:
                candidates.append(
                    CandidateLink(
                        url=opp.primary_url,
                        source_name="Devpost API",
                        discovery_type="api",
                        structured_opportunity=opp,
                    )
                )
        return candidates


class CodeforcesCollector:
    """Fetch upcoming algorithm contests from Codeforces official JSON API."""

    API_URL = "https://codeforces.com/api/contest.list?gym=false"

    def __init__(self, timeout: int = 15) -> None:
        self.timeout = timeout

    def collect(self, limit: int = 5) -> list[CandidateLink]:
        try:
            data = _http_get_json(self.API_URL, timeout=self.timeout)
        except Exception:
            return []

        if data.get("status") != "OK":
            return []

        upcoming = [c for c in (data.get("result") or []) if c.get("phase") == "BEFORE"]
        upcoming.sort(key=lambda c: int(c.get("startTimeSeconds") or 0))

        candidates: list[CandidateLink] = []
        for contest in upcoming[:limit]:
            cid = contest.get("id")
            name = str(contest.get("name") or "").strip()
            start_ts = contest.get("startTimeSeconds")
            if not cid or not name or not start_ts:
                continue

            dt_istanbul = datetime.fromtimestamp(int(start_ts), tz=ISTANBUL_TZ)
            date_iso = dt_istanbul.date().isoformat()
            duration_min = int(contest.get("durationSeconds") or 7200) // 60
            url = f"https://codeforces.com/contests/{cid}"

            opp = Opportunity.validate_and_normalize(
                {
                    "title": name,
                    "organizer": "Codeforces",
                    "category": "competition",
                    "deadline": date_iso,
                    "event_date": date_iso,
                    "location_type": "online",
                    "city": None,
                    "tech_tags": ["Algorithms", "Data Structures", "C++", "Python"],
                    "summary": (
                        f"{name} — Başlangıç: {dt_istanbul.strftime('%Y-%m-%d %H:%M TSİ')}, "
                        f"Süre: {duration_min} dakika. Rekabetçi programlama ve algoritma yarışması."
                    ),
                    "prize_or_benefit": "Codeforces Rating & Global Sıralama",
                    "primary_url": url,
                },
                fallback_url=url,
            )
            if opp:
                candidates.append(
                    CandidateLink(
                        url=opp.primary_url,
                        source_name="Codeforces API",
                        discovery_type="api",
                        structured_opportunity=opp,
                    )
                )
        return candidates


class LeetCodeCollector:
    """Fetch upcoming LeetCode weekly/biweekly algorithm contests via public GraphQL."""

    GRAPHQL_URL = "https://leetcode.com/graphql"
    QUERY = """
    query {
      upcomingContests {
        title
        titleSlug
        startTime
        duration
      }
    }
    """

    def __init__(self, timeout: int = 15) -> None:
        self.timeout = timeout

    def collect(self, limit: int = 4) -> list[CandidateLink]:
        try:
            data = _http_post_json(
                self.GRAPHQL_URL,
                {"query": self.QUERY},
                headers={"Referer": "https://leetcode.com/contest/"},
                timeout=self.timeout,
            )
        except Exception:
            return []

        contests = ((data.get("data") or {}).get("upcomingContests")) or []
        candidates: list[CandidateLink] = []
        for contest in contests[:limit]:
            slug = str(contest.get("titleSlug") or "").strip()
            title = str(contest.get("title") or "").strip()
            start_ts = contest.get("startTime")
            if not slug or not title or not start_ts:
                continue

            dt_istanbul = datetime.fromtimestamp(int(start_ts), tz=ISTANBUL_TZ)
            date_iso = dt_istanbul.date().isoformat()
            url = f"https://leetcode.com/contest/{slug}/"

            opp = Opportunity.validate_and_normalize(
                {
                    "title": f"LeetCode {title}",
                    "organizer": "LeetCode",
                    "category": "competition",
                    "deadline": date_iso,
                    "event_date": date_iso,
                    "location_type": "online",
                    "city": None,
                    "tech_tags": ["Algorithms", "Python", "Interview Prep", "Data Structures"],
                    "summary": (
                        f"LeetCode {title} — Başlangıç: {dt_istanbul.strftime('%Y-%m-%d %H:%M TSİ')}. "
                        "Teknik mülakat hazırlığı ve algoritma sıralama yarışması."
                    ),
                    "prize_or_benefit": "LeetCode Contest Rating & Rozet",
                    "primary_url": url,
                },
                fallback_url=url,
            )
            if opp:
                candidates.append(
                    CandidateLink(
                        url=opp.primary_url,
                        source_name="LeetCode GraphQL",
                        discovery_type="api",
                        structured_opportunity=opp,
                    )
                )
        return candidates


class CTFtimeCollector:
    """Fetch upcoming cybersecurity CTF competitions from CTFtime public REST API."""

    def __init__(self, timeout: int = 15) -> None:
        self.timeout = timeout

    def collect(self, limit: int = 8) -> list[CandidateLink]:
        now_ts = int(time.time())
        finish_ts = now_ts + (60 * 24 * 3600)
        url = f"https://ctftime.org/api/v1/events/?limit={limit}&start={now_ts}&finish={finish_ts}"
        try:
            events = _http_get_json(url, timeout=self.timeout)
        except Exception:
            return []

        if not isinstance(events, list):
            return []

        candidates: list[CandidateLink] = []
        for item in events[:limit]:
            title = str(item.get("title") or "").strip()
            event_url = str(item.get("ctftime_url") or item.get("url") or "").strip()
            if not title or not event_url:
                continue

            start_iso = parse_iso_date_safe(str(item.get("start") or "")[:10])
            onsite = bool(item.get("onsite", False))
            fmt = str(item.get("format") or "Jeopardy").strip()
            desc = re.sub(r"\s+", " ", str(item.get("description") or "")).strip()
            if len(desc) < 20:
                desc = f"{title} — CTFtime üzerinde listelenen {fmt} formatında siber güvenlik yarışması."

            organizers = item.get("organizers") or []
            org_name = (
                str(organizers[0].get("name"))
                if organizers and isinstance(organizers[0], dict) and organizers[0].get("name")
                else "CTFtime Community"
            )

            opp = Opportunity.validate_and_normalize(
                {
                    "title": title,
                    "organizer": org_name,
                    "category": "competition",
                    "deadline": start_iso,
                    "event_date": start_iso,
                    "location_type": "onsite" if onsite else "online",
                    "city": str(item.get("location") or "").strip() or None,
                    "tech_tags": ["Cybersecurity", "CTF", fmt, "Security"],
                    "summary": desc[:420],
                    "prize_or_benefit": (
                        f"CTFtime Ağırlık Puanı: {item['weight']}" if item.get("weight") else None
                    ),
                    "primary_url": event_url,
                },
                fallback_url=event_url,
            )
            if opp:
                candidates.append(
                    CandidateLink(
                        url=opp.primary_url,
                        source_name="CTFtime API",
                        discovery_type="api",
                        structured_opportunity=opp,
                    )
                )
        return candidates


class KaggleCollector:
    """Fetch active ML/Data Science competitions via official Kaggle REST API."""

    API_URL = "https://www.kaggle.com/api/v1/competitions/list?sortBy=latestDeadline"

    def __init__(self, username: str, api_key: str, timeout: int = 20) -> None:
        self.username = username
        self.api_key = api_key
        self.timeout = timeout

    def collect(self, limit: int = 15) -> list[CandidateLink]:
        if not (self.username and self.api_key):
            return []

        token = base64.b64encode(f"{self.username}:{self.api_key}".encode("utf-8")).decode("ascii")
        try:
            items = _http_get_json(
                self.API_URL,
                headers={"Authorization": f"Basic {token}"},
                timeout=self.timeout,
            )
        except Exception:
            return []

        candidates: list[CandidateLink] = []
        for item in (items or [])[:limit]:
            ref = str(item.get("ref") or item.get("url") or "").strip()
            if not ref:
                continue
            url = ref if ref.startswith("http") else f"https://www.kaggle.com/competitions/{ref}"
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            deadline = parse_iso_date_safe(str(item.get("deadline") or "")[:10])
            reward = str(item.get("reward") or "").strip() or None
            tags = [
                str(t.get("name") or "").strip()
                for t in (item.get("tags") or [])
                if isinstance(t, dict) and t.get("name")
            ]
            opp = Opportunity.validate_and_normalize(
                {
                    "title": title,
                    "organizer": item.get("organizationName") or "Kaggle",
                    "category": "competition",
                    "deadline": deadline,
                    "event_date": deadline,
                    "location_type": "online",
                    "city": None,
                    "tech_tags": tags or ["Machine Learning", "Data Science", "Python"],
                    "summary": str(item.get("description") or f"{title} veri bilimi yarışması."),
                    "prize_or_benefit": reward,
                    "primary_url": url,
                },
                fallback_url=url,
            )
            if opp:
                candidates.append(
                    CandidateLink(
                        url=opp.primary_url,
                        source_name="Kaggle API",
                        discovery_type="api",
                        structured_opportunity=opp,
                    )
                )
        return candidates


class SitemapDiscoveryCollector:
    """Discover real event URLs from Turkish platform sitemaps + JSON-LD/OpenGraph metadata."""

    SITEMAP_SOURCES: list[dict[str, Any]] = [
        {
            "name": "Coderspace",
            "sitemap_url": "https://coderspace.io/sitemap.xml",
            "path_markers": ("/etkinlikler/", "/hackathons/", "/events/"),
            "default_category": "hackathon",
        },
        {
            "name": "Patika.dev",
            "sitemap_url": "https://www.patika.dev/sitemap.xml",
            "path_markers": ("/bootcamps/", "/bootcamp/"),
            "default_category": "bootcamp_training",
        },
        {
            "name": "Teknofest",
            "sitemap_url": "https://www.teknofest.org/sitemap.xml",
            "path_markers": ("/yarismalar/", "/tr/yarismalar/"),
            "default_category": "competition",
        },
    ]

    def __init__(self, extractor: WebExtractor, timeout: int = 12) -> None:
        self.extractor = extractor
        self.timeout = timeout

    def _fetch_xml(self, url: str) -> ET.Element | None:
        try:
            req = Request(url, headers={"User-Agent": _BROWSER_UA})
            with urlopen(req, timeout=self.timeout) as resp:
                return ET.fromstring(resp.read())
        except Exception:
            return None

    def _extract_sitemap_urls(self, root: ET.Element, markers: tuple[str, ...], limit: int) -> list[str]:
        found: list[str] = []
        # Handle sitemapindex (<sitemap><loc>...) recursively up to 1 level
        sub_sitemaps = [
            (el.text or "").strip()
            for el in root.findall(".//{*}sitemap/{*}loc")
            if (el.text or "").strip()
        ]
        for sub_url in sub_sitemaps[:4]:
            sub_root = self._fetch_xml(sub_url)
            if sub_root is not None:
                found.extend(self._extract_sitemap_urls(sub_root, markers, limit - len(found)))
                if len(found) >= limit:
                    return found[:limit]

        for loc_el in root.findall(".//{*}url/{*}loc"):
            loc = (loc_el.text or "").strip()
            if not loc:
                continue
            lower = urlparse(loc).path.lower()
            if any(marker in lower for marker in markers) and not lower.rstrip("/").endswith(
                tuple(m.rstrip("/") for m in markers)
            ):
                if loc not in found:
                    found.append(loc)
                    if len(found) >= limit:
                        break
        return found

    def collect(self, max_per_source: int = 5) -> list[CandidateLink]:
        candidates: list[CandidateLink] = []
        for src in self.SITEMAP_SOURCES:
            root = self._fetch_xml(src["sitemap_url"])
            if root is None:
                continue
            urls = self._extract_sitemap_urls(root, src["path_markers"], max_per_source)
            for detail_url in urls:
                try:
                    raw_html = self.extractor.fetch_raw_html(detail_url)
                except Exception:
                    continue
                meta = extract_structured_page_metadata(raw_html)
                title = (meta.get("title") or "").strip()
                desc = (meta.get("description") or "").strip()
                if len(title) < 5:
                    continue
                opp = Opportunity.validate_and_normalize(
                    {
                        "title": title,
                        "organizer": meta.get("organizer") or src["name"],
                        "category": src["default_category"],
                        "deadline": parse_iso_date_safe(meta.get("end_date")),
                        "event_date": parse_iso_date_safe(meta.get("start_date")),
                        "location_type": "hybrid" if meta.get("city") else "online",
                        "city": meta.get("city"),
                        "tech_tags": ["Software", "CS", src["name"]],
                        "summary": desc or f"{src['name']} üzerinde yayınlanan güncel teknoloji fırsatı.",
                        "primary_url": detail_url,
                    },
                    fallback_url=detail_url,
                )
                candidates.append(
                    CandidateLink(
                        url=detail_url,
                        source_name=f"{src['name']} Sitemap",
                        discovery_type="listing",
                        prefetched_markdown=html_to_markdown(raw_html, detail_url),
                        structured_opportunity=opp,
                    )
                )
        return candidates


class VerifiedEcosystemCollector:
    """Real, verified Turkish & Global CS opportunity hubs checked live via LinkValidator."""

    CURATED_REAL_HUBS: list[dict[str, Any]] = [
        {
            "title": "Google Summer of Code (GSoC) Açık Kaynak Programı",
            "organizer": "Google Open Source",
            "category": "fellowship_workshop",
            "location_type": "online",
            "tech_tags": ["Open Source", "Python", "C++", "Rust", "Git"],
            "summary": "Üniversite öğrencileri ve yeni başlayanlar için küresel açık kaynak yazılım organizasyonlarıyla mentorlu proje geliştirme programı.",
            "prize_or_benefit": "Uluslararası Burs (Stipend) ve Mentorluk",
            "primary_url": "https://summerofcode.withgoogle.com",
            "source_name": "Google Open Source",
        },
        {
            "title": "Linux Foundation LFX Mentorship Programları",
            "organizer": "Linux Foundation",
            "category": "internship_program",
            "location_type": "online",
            "tech_tags": ["Kubernetes", "Cloud Native", "Go", "Linux", "Open Source"],
            "summary": "CNCF, Kubernetes ve Linux çekirdek projelerinde uzaktan ücretli açık kaynak mentorluk ve mühendislik programları.",
            "prize_or_benefit": "Ücretli Uzaktan Mentorluk",
            "primary_url": "https://lfx.linuxfoundation.org/tools/mentorship",
            "source_name": "Linux Foundation",
        },
        {
            "title": "Major League Hacking (MLH) Resmi Hackathon Takvimi",
            "organizer": "Major League Hacking",
            "category": "hackathon",
            "location_type": "online",
            "tech_tags": ["Hackathon", "AI", "Web", "Hardware", "Cloud"],
            "summary": "Dünya genelinde öğrencilere açık yüzlerce online ve kampüs hackathonunun yer aldığı resmi MLH sezon takvimi.",
            "prize_or_benefit": "Nakdi Ödüller, Donanım ve Sponsor İlanları",
            "primary_url": "https://mlh.io/seasons/2027/events",
            "source_name": "MLH",
        },
        {
            "title": "TEKNOFEST Teknoloji Yarışmaları Portalı",
            "organizer": "T3 Vakfı & TEKNOFEST",
            "category": "competition",
            "location_type": "hybrid",
            "city": "Türkiye",
            "tech_tags": ["Yapay Zeka", "Siber Güvenlik", "İHA", "FinTech", "Gömülü"],
            "summary": "Yapay zeka, siber güvenlik, çip tasarımı ve blokzincir dahil 40'tan fazla kategoride Türkiye'nin en büyük teknoloji yarışmaları.",
            "prize_or_benefit": "Milyonlarca TL Ödül ve Malzeme Desteği",
            "primary_url": "https://www.teknofest.org/tr/yarismalar/",
            "source_name": "Teknofest",
        },
        {
            "title": "Coderspace Yazılım Yarışmaları & Hackathonlar",
            "organizer": "Coderspace",
            "category": "hackathon",
            "location_type": "hybrid",
            "city": "İstanbul / Online",
            "tech_tags": ["Hackathon", "Datathon", "Backend", "AI", "Java"],
            "summary": "Türkiye'deki teknoloji şirketlerinin düzenlediği aktif hackathon, datathon, case study ve bootcamp ilanları.",
            "prize_or_benefit": "Nakit Ödül ve Teknoloji Şirketlerinde İş/Staj Fırsatı",
            "primary_url": "https://coderspace.io/etkinlikler",
            "source_name": "Coderspace",
        },
        {
            "title": "Patika.dev Ücretsiz Yazılım Bootcamp Programları",
            "organizer": "Patika.dev",
            "category": "bootcamp_training",
            "location_type": "online",
            "tech_tags": ["Bootcamp", "Java", "React", ".NET", "AI"],
            "summary": "Teknoloji şirketleriyle ortak yürütülen ücretsiz yazılım geliştirme, yapay zeka ve işe yerleştirme odaklı bootcamp ilanları.",
            "prize_or_benefit": "Ücretsiz Eğitim ve İşe Yerleştirme Desteği",
            "primary_url": "https://www.patika.dev/bootcamps",
            "source_name": "Patika.dev",
        },
        {
            "title": "BTK Akademi Teknik Eğitim & Etkinlik Portalı",
            "organizer": "BTK Akademi",
            "category": "bootcamp_training",
            "location_type": "online",
            "tech_tags": ["Siber Güvenlik", "Python", "Veri Bilimi", "Bulut"],
            "summary": "BTK Akademi tarafından düzenlenen ücretsiz çevrimiçi/yüz yüze yazılım kampları, seminerler ve sertifika programları.",
            "prize_or_benefit": "Ücretsiz Eğitim ve Resmi Katılım Sertifikası",
            "primary_url": "https://www.btkakademi.gov.tr/portal/event",
            "source_name": "BTK Akademi",
        },
        {
            "title": "Youthall Genç Yetenek & Teknoloji Etkinlikleri",
            "organizer": "Youthall",
            "category": "internship_program",
            "location_type": "hybrid",
            "city": "Türkiye",
            "tech_tags": ["Staj", "Ideathon", "Yazılım", "Mühendislik"],
            "summary": "Üniversite öğrencilerine yönelik staj programları, ideathonlar ve teknoloji şirketlerinin kariyer etkinlikleri.",
            "prize_or_benefit": "Staj, Yeni Mezun Programları ve Ödüller",
            "primary_url": "https://www.youthall.com/tr/events/",
            "source_name": "Youthall",
        },
    ]

    def collect(self) -> list[CandidateLink]:
        candidates: list[CandidateLink] = []
        for item in self.CURATED_REAL_HUBS:
            opp = Opportunity.validate_and_normalize(item, fallback_url=item["primary_url"])
            if opp:
                candidates.append(
                    CandidateLink(
                        url=opp.primary_url,
                        source_name=item["source_name"],
                        discovery_type="api",
                        structured_opportunity=opp,
                    )
                )
        return candidates


class RSSCollector:
    """Parse RSS 2.0 and Atom feeds into candidate detail URLs."""

    def __init__(self, feeds: list[dict[str, str]], timeout: int = 20) -> None:
        self.feeds = feeds
        self.timeout = timeout

    def collect(self, limit_per_feed: int = 15) -> list[CandidateLink]:
        candidates: list[CandidateLink] = []
        for feed in self.feeds:
            feed_url = feed.get("url", "").strip()
            feed_name = feed.get("name", "RSS Feed").strip()
            if not feed_url:
                continue
            try:
                req = Request(feed_url, headers={"User-Agent": _BROWSER_UA})
                with urlopen(req, timeout=self.timeout) as resp:
                    xml_bytes = resp.read()
                root = ET.fromstring(xml_bytes)
            except Exception:
                continue

            items = root.findall(".//item")
            if items:
                for item in items[:limit_per_feed]:
                    link = (item.findtext("link") or "").strip()
                    if link:
                        candidates.append(
                            CandidateLink(url=link, source_name=feed_name, discovery_type="rss")
                        )
            else:
                for entry in root.findall(".//{http://www.w3.org/2005/Atom}entry")[:limit_per_feed]:
                    link_el = entry.find("{http://www.w3.org/2005/Atom}link")
                    href = link_el.attrib.get("href", "").strip() if link_el is not None else ""
                    if href:
                        candidates.append(
                            CandidateLink(url=href, source_name=feed_name, discovery_type="rss")
                        )
        return candidates


class ListingPageCollector:
    """Extract detail-page URLs from listing pages (Stage 1) without polluting seen_urls."""

    def __init__(self, sources: list[dict[str, str]], extractor: WebExtractor) -> None:
        self.sources = sources
        self.extractor = extractor

    @staticmethod
    def is_likely_detail_link(link_url: str, listing_url: str, anchor_text: str) -> bool:
        parsed_link = urlparse(link_url)
        parsed_listing = urlparse(listing_url)
        if parsed_link.scheme not in ("http", "https"):
            return False
        if link_url.rstrip("/") == listing_url.rstrip("/"):
            return False
        lower_path = parsed_link.path.lower()
        if any(lower_path.endswith(ext) for ext in _SKIP_LINK_EXTENSIONS):
            return False
        if parsed_link.netloc != parsed_listing.netloc and not any(
            kw in lower_path for kw in _DETAIL_PATH_KEYWORDS
        ):
            return False
        combined = f"{lower_path} {anchor_text.lower()}"
        return any(kw in combined for kw in _DETAIL_PATH_KEYWORDS) and len(lower_path) > 4

    def collect(self, max_links_per_source: int = 8) -> list[CandidateLink]:
        candidates: list[CandidateLink] = []
        for source in self.sources:
            listing_url = source.get("url", "").strip()
            source_name = source.get("name", "Listing").strip()
            if not listing_url:
                continue
            try:
                raw_html = self.extractor.fetch_raw_html(listing_url)
            except Exception:
                continue

            links = extract_links(raw_html, base_url=listing_url)
            added = 0
            for href, label in links:
                if self.is_likely_detail_link(href, listing_url, label):
                    candidates.append(
                        CandidateLink(url=href, source_name=source_name, discovery_type="listing")
                    )
                    added += 1
                    if added >= max_links_per_source:
                        break
        return candidates


class SearchAPICollector:
    """Open-web discovery using Tavily or Serper.dev search APIs."""

    TAVILY_URL = "https://api.tavily.com/search"
    SERPER_URL = "https://google.serper.dev/search"

    def __init__(
        self,
        tavily_api_key: str = "",
        serper_api_key: str = "",
        timeout: int = 20,
    ) -> None:
        self.tavily_api_key = tavily_api_key
        self.serper_api_key = serper_api_key
        self.timeout = timeout

    def collect(self, queries: list[str], max_results_per_query: int = 8) -> list[CandidateLink]:
        candidates: list[CandidateLink] = []
        seen: set[str] = set()

        for query in queries:
            results: list[tuple[str, str]] = []
            if self.tavily_api_key:
                try:
                    data = _http_post_json(
                        self.TAVILY_URL,
                        {
                            "api_key": self.tavily_api_key,
                            "query": query,
                            "search_depth": "basic",
                            "days": 7,
                            "max_results": max_results_per_query,
                        },
                        timeout=self.timeout,
                    )
                    for item in data.get("results") or []:
                        url = str(item.get("url") or "").strip()
                        if url:
                            results.append((url, "Tavily Search"))
                except Exception:
                    pass
            elif self.serper_api_key:
                try:
                    data = _http_post_json(
                        self.SERPER_URL,
                        {"q": query, "tbs": "qdr:w", "num": max_results_per_query},
                        headers={"X-API-KEY": self.serper_api_key},
                        timeout=self.timeout,
                    )
                    for item in data.get("organic") or []:
                        url = str(item.get("link") or "").strip()
                        if url:
                            results.append((url, "Serper Search"))
                except Exception:
                    pass

            for url, source_name in results:
                if url not in seen:
                    seen.add(url)
                    candidates.append(
                        CandidateLink(url=url, source_name=source_name, discovery_type="search")
                    )
        return candidates


class DemoSeedCollector:
    """Offline synthetic test fixture exercising all 5 architectural bug fixes."""

    def collect(self) -> list[CandidateLink]:
        today = today_istanbul()
        d5 = (today + timedelta(days=5)).isoformat()
        d10 = (today + timedelta(days=10)).isoformat()
        d14 = (today + timedelta(days=14)).isoformat()
        d21 = (today + timedelta(days=21)).isoformat()
        d28 = (today + timedelta(days=28)).isoformat()
        d35 = (today + timedelta(days=35)).isoformat()
        d42 = (today + timedelta(days=42)).isoformat()
        past_d5 = (today - timedelta(days=5)).isoformat()

        multi_event_html = f"""
        <html>
          <body>
            <header><nav>Anasayfa | Hakkımızda | İletişim | Arşiv 2021 | Giriş Yap</nav></header>
            <main>
              <h1>İTÜ Bilgisayar Mühendisliği Kulübü Dönem İlanları</h1>
              <section>
                <h2>İTÜ Agentic AI Hackathon</h2>
                <p>Organizatör: İTÜ ACM & Yapay Zeka Kulübü</p>
                <p>Kategori: hackathon</p>
                <p>Son Başvuru: {d10}</p>
                <p>Etkinlik Tarihi: {d14}</p>
                <p>Konum: hybrid (İstanbul)</p>
                <p>Ödül: 150.000 TL Nakit Ödül ve Bulut Kredisi</p>
                <p>Teknolojiler: Python, LLM, RAG, FastAPI, LangGraph</p>
                <p>Özet: Üniversite öğrencilerine yönelik 36 saatlik otonom ajan sistemleri geliştirme hackathonu.</p>
              </section>
              <section>
                <h2>İTÜ Gömülü Sistemler ve Rust Atölyesi</h2>
                <p>Organizatör: İTÜ IEEE CS</p>
                <p>Kategori: fellowship_workshop</p>
                <p>Son Başvuru: {d21}</p>
                <p>Etkinlik Tarihi: {d28}</p>
                <p>Konum: onsite (İstanbul)</p>
                <p>Ödül: Katılım Sertifikası ve Donanım Kiti</p>
                <p>Teknolojiler: Rust, Embedded, C++, RTOS</p>
                <p>Özet: Mikrodenetleyiciler üzerinde güvenli Rust programlama ve gerçek zamanlı işletim sistemleri atölyesi.</p>
              </section>
            </main>
            <footer>© 2026 Tüm hakları saklıdır. Çerez Politikası.</footer>
          </body>
        </html>
        """

        teknofest_ai_md = f"""
        # TEKNOFEST Yapay Zeka ve Büyük Dil Modelleri Yarışması
        - Organizatör: T3 Vakfı & TEKNOFEST
        - Kategori: competition
        - Son Başvuru: {d28}
        - Etkinlik Tarihi: {d42}
        - Konum: hybrid (Ankara)
        - Ödül: 400.000 TL Ödül Havuzu
        - Teknolojiler: Python, PyTorch, LLM, NLP, CUDA
        - Özet: Türkçe doğal dil işleme ve çok modlu yapay zeka modelleri geliştirmeye odaklanan ulusal teknoloji yarışması.
        """

        teknofest_cyber_md = f"""
        # TEKNOFEST Siber Güvenlik ve CTF Yarışması
        - Organizatör: T3 Vakfı & TEKNOFEST
        - Kategori: competition
        - Son Başvuru: {d28}
        - Etkinlik Tarihi: {d42}
        - Konum: hybrid (Ankara)
        - Ödül: 350.000 TL Ödül Havuzu
        - Teknolojiler: Cybersecurity, CTF, Linux, Reverse Engineering, Network
        - Özet: Saldırı-savunma senaryoları, zafiyet analizi ve ağ güvenliği üzerine ulusal siber güvenlik yarışması.
        """

        bogazici_official_md = f"""
        # Boğaziçi AI & Cloud Hackathon
        - Organizatör: Boğaziçi Üniversitesi Compec
        - Kategori: hackathon
        - Son Başvuru: {d5}
        - Etkinlik Tarihi: {d14}
        - Konum: onsite (İstanbul)
        - Ödül: 120.000 TL ve Staj Mülakatı
        - Teknolojiler: AI, Cloud, Docker, Python, React
        - Özet: Boğaziçi Üniversitesi ev sahipliğinde bulut mimarisi ve üretken yapay zeka temalı 48 saatlik hackathon.
        """

        bogazici_portal_md = f"""
        # Boğaziçi AI & Cloud Hackathon Başvuruları Açıldı
        - Organizatör: Boğaziçi Compec
        - Kategori: hackathon
        - Son Başvuru: {d5}
        - Etkinlik Tarihi: {d14}
        - Konum: onsite (İstanbul)
        - Ödül: 120.000 TL Ödül
        - Teknolojiler: AI, Cloud, Python, Docker
        - Özet: Boğaziçi Üniversitesi Compec tarafından düzenlenen 48 saatlik bulut ve yapay zeka hackathonuna başvurular devam ediyor.
        """

        btk_camp_md = f"""
        # BTK Akademi Uygulamalı Siber Güvenlik ve DevSecOps Kampı
        - Organizatör: BTK Akademi
        - Kategori: bootcamp_training
        - Son Başvuru: {d14}
        - Etkinlik Tarihi: {d21}
        - Konum: online
        - Ödül: Ücretsiz Eğitim ve Resmi Sertifika
        - Teknolojiler: Cybersecurity, DevSecOps, Docker, Kubernetes, Linux
        - Özet: Bilgisayar mühendisliği öğrencileri için ücretsiz, uygulamalı bulut güvenliği ve DevSecOps eğitim kampı.
        """

        patika_bootcamp_md = f"""
        # Patika.dev & Cloud Türkiye Full-Stack ve Yapay Zeka Bootcamp
        - Organizatör: Patika.dev
        - Kategori: bootcamp_training
        - Son Başvuru: {d21}
        - Etkinlik Tarihi: {d35}
        - Konum: online
        - Ödül: Ücretsiz Canlı Eğitim ve İşe Yerleştirme Desteği
        - Teknolojiler: TypeScript, React, Python, PostgreSQL, AI
        - Özet: 8 haftalık canlı kodlama, takım projesi ve teknik mülakat hazırlığı içeren yoğun yazılım bootcamp programı.
        """

        global_kaggle_md = f"""
        # Global Agentic AI & Systems Engineering Challenge
        - Organizatör: Open Systems Foundation
        - Kategori: competition
        - Son Başvuru: {d35}
        - Etkinlik Tarihi: {d42}
        - Konum: online
        - Ödül: $25,000 Toplam Ödül
        - Teknolojiler: Python, AI, Distributed Systems, Go, Evaluation
        - Özet: Dağıtık sistemler ve otonom yazılım geliştirme ajanları için uluslararası açık kaynak kodlama yarışması.
        """

        expired_md = f"""
        # Geçmiş Dönem Veri Bilimi Datathon
        - Organizatör: Örnek Teknoloji Topluluğu
        - Kategori: competition
        - Son Başvuru: {past_d5}
        - Etkinlik Tarihi: {past_d5}
        - Konum: online
        - Teknolojiler: Python, Pandas, SQL
        - Özet: Son başvuru tarihi geçmiş örnek bir veri bilimi datathon ilanıdır.
        """

        irrelevant_blog_md = """
        # Geçen Yıl Katıldığım Hackathon Anılarım ve Tavsiyeler
        Merhaba arkadaşlar! Bu blog yazımda 2024 yılında katıldığım ilk hackathon deneyimimi,
        sabahlarken içtiğimiz kahveleri ve sunum sırasında yaşadığımız teknik aksaklıkları anlattım.
        Yeni başlayanlar için kişisel notlarımı aşağıda paylaşıyorum.
        """

        return [
            CandidateLink(
                url="https://ituacm.example.edu.tr/duyurular/donem-etkinlikleri",
                source_name="İTÜ ACM Bülten",
                discovery_type="demo",
                prefetched_markdown=html_to_markdown(
                    multi_event_html, "https://ituacm.example.edu.tr/duyurular/donem-etkinlikleri"
                ),
            ),
            CandidateLink(
                url="https://www.teknofest.org/tr/yarismalar/yapay-zeka-llm",
                source_name="Teknofest",
                discovery_type="demo",
                prefetched_markdown=teknofest_ai_md.strip(),
            ),
            CandidateLink(
                url="https://www.teknofest.org/tr/yarismalar/siber-guvenlik-ctf",
                source_name="Teknofest",
                discovery_type="demo",
                prefetched_markdown=teknofest_cyber_md.strip(),
            ),
            CandidateLink(
                url="https://compec.boun.edu.tr/ai-cloud-hackathon",
                source_name="Boğaziçi Compec",
                discovery_type="demo",
                prefetched_markdown=bogazici_official_md.strip(),
            ),
            CandidateLink(
                url="https://coderspace.io/etkinlikler/bogazici-ai-cloud-hackathon?utm_source=linkedin",
                source_name="Coderspace",
                discovery_type="demo",
                prefetched_markdown=bogazici_portal_md.strip(),
            ),
            CandidateLink(
                url="https://www.btkakademi.gov.tr/portal/event/devsecops-kampi",
                source_name="BTK Akademi",
                discovery_type="demo",
                prefetched_markdown=btk_camp_md.strip(),
            ),
            CandidateLink(
                url="https://www.patika.dev/bootcamps/fullstack-ai-bootcamp",
                source_name="Patika.dev",
                discovery_type="demo",
                prefetched_markdown=patika_bootcamp_md.strip(),
            ),
            CandidateLink(
                url="https://devpost.com/software/agentic-ai-systems-challenge",
                source_name="Global Search",
                discovery_type="demo",
                prefetched_markdown=global_kaggle_md.strip(),
            ),
            CandidateLink(
                url="https://example.org/events/gecmis-datathon",
                source_name="Tavily Search",
                discovery_type="demo",
                prefetched_markdown=expired_md.strip(),
            ),
            CandidateLink(
                url="https://medium.example.com/@ogrenci/hackathon-anilarim",
                source_name="Tavily Search",
                discovery_type="demo",
                prefetched_markdown=irrelevant_blog_md.strip(),
            ),
        ]


def gather_live_candidates(settings: Settings, extractor: WebExtractor) -> list[CandidateLink]:
    """Run all enabled Stage 1 live collectors (keyless + optional APIs)."""
    candidates: list[CandidateLink] = []
    candidates.extend(DevpostCollector(timeout=settings.http_timeout).collect(limit=12))
    candidates.extend(CTFtimeCollector(timeout=settings.http_timeout).collect(limit=8))
    candidates.extend(CodeforcesCollector(timeout=settings.http_timeout).collect(limit=5))
    candidates.extend(LeetCodeCollector(timeout=settings.http_timeout).collect(limit=4))
    candidates.extend(
        KaggleCollector(
            username=settings.kaggle_username,
            api_key=settings.kaggle_key,
            timeout=settings.http_timeout,
        ).collect(limit=12)
    )
    candidates.extend(SitemapDiscoveryCollector(extractor).collect(max_per_source=4))
    candidates.extend(VerifiedEcosystemCollector().collect())
    candidates.extend(RSSCollector(settings.rss_feeds, timeout=settings.http_timeout).collect())
    candidates.extend(ListingPageCollector(settings.seed_listing_sources, extractor).collect())
    candidates.extend(
        SearchAPICollector(
            tavily_api_key=settings.tavily_api_key,
            serper_api_key=settings.serper_api_key,
            timeout=settings.http_timeout,
        ).collect(settings.search_queries)
    )
    return candidates
