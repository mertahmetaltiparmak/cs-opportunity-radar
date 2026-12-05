"""Clean HTML-to-Markdown conversion, link extraction, and Jina/HTTP fetching."""

from __future__ import annotations

import html
import json
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

_IGNORED_TAGS = {
    "script",
    "style",
    "nav",
    "header",
    "footer",
    "svg",
    "noscript",
    "aside",
    "iframe",
}

_BLOCK_TAGS = {
    "p",
    "div",
    "section",
    "article",
    "main",
    "tr",
    "blockquote",
    "hr",
}

_HEADING_LEVELS = {"h1": "#", "h2": "##", "h3": "###", "h4": "####"}

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


class HTMLToMarkdownParser(HTMLParser):
    """Strip navigation/boilerplate HTML tags and convert content into clean Markdown."""

    def __init__(self, base_url: str = "") -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self._ignore_depth = 0
        self._chunks: list[str] = []
        self._active_href: str | None = None
        self._link_text: list[str] = []
        self.links: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if tag_lower in _IGNORED_TAGS:
            self._ignore_depth += 1
            return

        if self._ignore_depth > 0:
            return

        if tag_lower in _HEADING_LEVELS:
            self._chunks.append(f"\n\n{_HEADING_LEVELS[tag_lower]} ")
        elif tag_lower == "li":
            self._chunks.append("\n- ")
        elif tag_lower == "br":
            self._chunks.append("\n")
        elif tag_lower in _BLOCK_TAGS:
            self._chunks.append("\n")
        elif tag_lower == "a":
            href = attr_map.get("href", "").strip()
            if href and not href.startswith(("javascript:", "mailto:", "tel:", "#")):
                resolved = urljoin(self.base_url, href) if self.base_url else href
                self._active_href = resolved
                self._link_text = []

    def handle_endtag(self, tag: str) -> None:
        tag_lower = tag.lower()
        if tag_lower in _IGNORED_TAGS:
            if self._ignore_depth > 0:
                self._ignore_depth -= 1
            return

        if self._ignore_depth > 0:
            return

        if tag_lower == "a" and self._active_href is not None:
            anchor_label = " ".join("".join(self._link_text).split())
            self.links.append((self._active_href, anchor_label))
            if anchor_label:
                self._chunks.append(f"[{anchor_label}]({self._active_href})")
            self._active_href = None
            self._link_text = []
        elif tag_lower in _HEADING_LEVELS or tag_lower in _BLOCK_TAGS:
            self._chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._ignore_depth > 0:
            return
        cleaned = html.unescape(data)
        if self._active_href is not None:
            self._link_text.append(cleaned)
        else:
            self._chunks.append(cleaned)

    def get_markdown(self) -> str:
        """Return normalized Markdown text without excessive blank lines."""
        joined = "".join(self._chunks)
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in joined.splitlines()]
        collapsed: list[str] = []
        empty_streak = 0
        for line in lines:
            if not line:
                empty_streak += 1
                if empty_streak <= 1:
                    collapsed.append("")
            else:
                empty_streak = 0
                collapsed.append(line)
        return "\n".join(collapsed).strip()


_JSON_LD_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_META_TAG_RE = re.compile(r"<meta\s+([^>]+)>", re.IGNORECASE | re.DOTALL)
_ATTR_RE = re.compile(r'([a-zA-Z0-9_:-]+)\s*=\s*["\'](.*?)["\']', re.DOTALL)

_EVENT_LD_TYPES = {"event", "educationevent", "hackathon", "course", "socialevent", "businessevent"}


def _iter_jsonld_objects(node: Any):
    if isinstance(node, dict):
        yield node
        for child in node.get("@graph") or []:
            yield from _iter_jsonld_objects(child)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_jsonld_objects(item)


def extract_structured_page_metadata(raw_html: str) -> dict[str, Any]:
    """Extract JSON-LD Event/Course metadata and OpenGraph/HTML meta tags from raw HTML."""
    metadata: dict[str, Any] = {}
    if not raw_html:
        return metadata

    for raw_block in _JSON_LD_RE.findall(raw_html):
        try:
            parsed = json.loads(html.unescape(raw_block).strip())
        except Exception:
            continue
        for obj in _iter_jsonld_objects(parsed):
            raw_type = obj.get("@type")
            types = raw_type if isinstance(raw_type, list) else [raw_type]
            if any(str(t or "").lower() in _EVENT_LD_TYPES for t in types):
                if obj.get("name"):
                    metadata["title"] = str(obj["name"]).strip()
                if obj.get("description"):
                    metadata["description"] = str(obj["description"]).strip()
                if obj.get("startDate"):
                    metadata["start_date"] = str(obj["startDate"]).strip()[:10]
                if obj.get("endDate"):
                    metadata["end_date"] = str(obj["endDate"]).strip()[:10]
                org = obj.get("organizer")
                if isinstance(org, dict) and org.get("name"):
                    metadata["organizer"] = str(org["name"]).strip()
                elif isinstance(org, str) and org.strip():
                    metadata["organizer"] = org.strip()
                loc = obj.get("location")
                if isinstance(loc, dict):
                    addr = loc.get("address")
                    if isinstance(addr, dict) and addr.get("addressLocality"):
                        metadata["city"] = str(addr["addressLocality"]).strip()
                    elif loc.get("name"):
                        metadata["city"] = str(loc["name"]).strip()
                break
        if metadata.get("title"):
            break

    meta_map: dict[str, str] = {}
    for attrs_str in _META_TAG_RE.findall(raw_html):
        attrs = {k.lower(): html.unescape(v).strip() for k, v in _ATTR_RE.findall(attrs_str)}
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        content = attrs.get("content") or ""
        if key and content and key not in meta_map:
            meta_map[key] = content

    if "title" not in metadata:
        og_title = meta_map.get("og:title") or meta_map.get("twitter:title")
        if og_title:
            metadata["title"] = og_title
        else:
            title_match = _TITLE_RE.search(raw_html)
            if title_match:
                metadata["title"] = " ".join(html.unescape(title_match.group(1)).split())

    if "description" not in metadata:
        desc = meta_map.get("og:description") or meta_map.get("description")
        if desc:
            metadata["description"] = desc

    return metadata


def html_to_markdown(raw_html: str, base_url: str = "") -> str:
    """Convert raw HTML into clean Markdown while stripping nav/header/footer noise."""
    parser = HTMLToMarkdownParser(base_url=base_url)
    parser.feed(raw_html or "")
    parser.close()
    body_md = parser.get_markdown()

    meta = extract_structured_page_metadata(raw_html)
    prefix_lines: list[str] = []
    if meta.get("title") and meta["title"] not in body_md[:240]:
        prefix_lines.append(f"# {meta['title']}")
    if meta.get("organizer"):
        prefix_lines.append(f"- Organizatör: {meta['organizer']}")
    if meta.get("end_date"):
        prefix_lines.append(f"- Son Başvuru: {meta['end_date']}")
    if meta.get("start_date"):
        prefix_lines.append(f"- Etkinlik Tarihi: {meta['start_date']}")
    if meta.get("city"):
        prefix_lines.append(f"- Konum: hybrid ({meta['city']})")
    if meta.get("description") and meta["description"][:40] not in body_md:
        prefix_lines.append(f"- Özet: {meta['description']}")

    if prefix_lines:
        return ("\n".join(prefix_lines) + "\n\n" + body_md).strip()
    return body_md


def extract_links(raw_html: str, base_url: str = "") -> list[tuple[str, str]]:
    """Extract (absolute_url, anchor_text) links from main page HTML (skipping nav/footer)."""
    parser = HTMLToMarkdownParser(base_url=base_url)
    parser.feed(raw_html or "")
    parser.close()

    deduped: list[tuple[str, str]] = []
    seen_urls: set[str] = set()
    for href, label in parser.links:
        parsed = urlparse(href)
        if parsed.scheme not in ("http", "https"):
            continue
        if href not in seen_urls:
            seen_urls.add(href)
            deduped.append((href, label))
    return deduped


class WebExtractor:
    """Fetch web pages via Jina Reader API or direct HTTP and normalize to Markdown."""

    def __init__(self, jina_api_key: str = "", timeout: int = 20) -> None:
        self.jina_api_key = jina_api_key
        self.timeout = timeout

    def fetch_raw_html(self, url: str) -> str:
        """Fetch raw HTML content from an HTTP/HTTPS URL."""
        req = Request(
            url,
            headers={
                "User-Agent": _USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
            },
        )
        with urlopen(req, timeout=self.timeout) as resp:
            charset = resp.headers.get_content_charset() or "utf-8"
            return resp.read().decode(charset, errors="replace")

    def fetch_via_jina(self, url: str) -> str:
        """Fetch clean Markdown through Jina Reader (r.jina.ai)."""
        jina_url = f"https://r.jina.ai/{url}"
        headers = {
            "User-Agent": _USER_AGENT,
            "Accept": "text/markdown,text/plain;q=0.9",
        }
        if self.jina_api_key:
            headers["Authorization"] = f"Bearer {self.jina_api_key}"
        req = Request(jina_url, headers=headers)
        with urlopen(req, timeout=self.timeout) as resp:
            return resp.read().decode("utf-8", errors="replace").strip()

    def fetch_as_markdown(self, url: str, use_jina: bool | None = None, max_chars: int = 20000) -> str:
        """Fetch a URL as clean Markdown, stripping boilerplate before truncating."""
        should_try_jina = bool(self.jina_api_key) if use_jina is None else use_jina
        if should_try_jina:
            try:
                md = self.fetch_via_jina(url)
                if len(md) >= 120:
                    return md[:max_chars]
            except Exception:
                pass

        try:
            raw_html = self.fetch_raw_html(url)
        except Exception:
            return ""

        md = html_to_markdown(raw_html, base_url=url)
        return md[:max_chars]
