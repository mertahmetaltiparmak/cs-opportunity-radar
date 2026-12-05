"""Smart HTTP Link Validator (404 / Dead Link Shield) for CS Opportunity Radar."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
}

_RESERVED_HOSTS = {
    "example.com",
    "example.org",
    "example.net",
    "localhost",
}

_RESERVED_SUFFIXES = (
    ".example.com",
    ".example.org",
    ".example.net",
    ".example.edu.tr",
    ".invalid",
    ".test",
    ".localhost",
)

_DEAD_REDIRECT_SUFFIXES = ("/404", "/404.html", "/not-found", "/notfound")


@dataclass
class LinkCheckResult:
    """Result of validating an opportunity URL over HTTP(S)."""

    ok: bool
    status_code: int | None
    final_url: str
    link_status: str  # "verified" | "protected" | "dead"
    reason: str


def is_synthetic_or_reserved_url(url: str) -> bool:
    """Return True for non-HTTP URLs or reserved/test domains (e.g. .example.*)."""
    raw = (url or "").strip()
    if not raw:
        return True
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https"):
        return True
    host = (parsed.hostname or "").lower()
    if not host or "." not in host:
        return True
    if host in _RESERVED_HOSTS or any(host.endswith(suffix) for suffix in _RESERVED_SUFFIXES):
        return True
    return False


class LinkValidator:
    """Verify that opportunity URLs actually resolve and do not return 404/dead pages."""

    def __init__(self, timeout: int = 10) -> None:
        self.timeout = timeout

    def _request(self, url: str, method: str) -> tuple[int, str]:
        headers = dict(_BROWSER_HEADERS)
        if method == "GET":
            headers["Range"] = "bytes=0-4096"
        req = Request(url, headers=headers, method=method)
        with urlopen(req, timeout=self.timeout) as resp:
            if method == "GET":
                resp.read(4096)
            return int(resp.status), str(resp.geturl() or url)

    def _classify_response(self, status: int, final_url: str) -> LinkCheckResult:
        final_path = (urlparse(final_url).path or "").rstrip("/").lower()
        if any(final_path.endswith(suffix) for suffix in _DEAD_REDIRECT_SUFFIXES):
            return LinkCheckResult(
                ok=False,
                status_code=status,
                final_url=final_url,
                link_status="dead",
                reason="redirected_to_404",
            )
        if 200 <= status < 400:
            return LinkCheckResult(
                ok=True,
                status_code=status,
                final_url=final_url,
                link_status="verified",
                reason=f"HTTP {status}",
            )
        if status in (401, 403, 429):
            return LinkCheckResult(
                ok=True,
                status_code=status,
                final_url=final_url,
                link_status="protected",
                reason=f"HTTP {status} (WAF/Bot Koruması)",
            )
        return LinkCheckResult(
            ok=False,
            status_code=status,
            final_url=final_url,
            link_status="dead",
            reason=f"HTTP {status}",
        )

    def check_url(self, url: str) -> LinkCheckResult:
        """Check whether a URL is reachable, retrying HEAD failures with lightweight GET."""
        if is_synthetic_or_reserved_url(url):
            return LinkCheckResult(
                ok=False,
                status_code=None,
                final_url=url,
                link_status="dead",
                reason="synthetic_or_reserved_url",
            )

        try:
            status, final_url = self._request(url, method="HEAD")
            return self._classify_response(status, final_url)
        except HTTPError as exc:
            if exc.code not in (403, 405, 406, 429, 501):
                return self._classify_response(int(exc.code), str(exc.geturl() or url))
        except (URLError, OSError, ValueError):
            pass

        try:
            status, final_url = self._request(url, method="GET")
            return self._classify_response(status, final_url)
        except HTTPError as exc:
            return self._classify_response(int(exc.code), str(exc.geturl() or url))
        except (URLError, OSError, ValueError) as exc:
            return LinkCheckResult(
                ok=False,
                status_code=None,
                final_url=url,
                link_status="dead",
                reason=str(getattr(exc, "reason", exc))[:120],
            )

    def check_many(
        self, items: list[tuple[int, str]], max_workers: int = 6
    ) -> dict[int, LinkCheckResult]:
        """Concurrently verify a batch of (record_id, url) pairs."""
        results: dict[int, LinkCheckResult] = {}
        if not items:
            return results

        worker_count = max(1, min(max_workers, len(items)))
        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            future_map = {
                pool.submit(self.check_url, url): item_id for item_id, url in items
            }
            for future in as_completed(future_map):
                item_id = future_map[future]
                try:
                    results[item_id] = future.result()
                except Exception as exc:
                    results[item_id] = LinkCheckResult(
                        ok=False,
                        status_code=None,
                        final_url="",
                        link_status="dead",
                        reason=str(exc)[:120],
                    )
        return results
