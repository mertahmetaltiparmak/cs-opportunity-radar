"""Lightweight threaded HTTP server and REST/ICS API for CS Opportunity Radar."""

from __future__ import annotations

import json
import mimetypes
import re
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from radar.config import Settings, today_istanbul
from radar.ics_generator import build_google_calendar_url, generate_ics_for_opportunities
from radar.pipeline import OpportunityPipeline
from radar.storage import SQLiteOpportunityStore

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
_SINGLE_ICS_RE = re.compile(r"^/api/opportunities/(\d+)/calendar\.ics$")
_TRACKING_RE = re.compile(r"^/api/opportunities/(\d+)/tracking$")


def enrich_opportunity(item: dict[str, Any]) -> dict[str, Any]:
    """Attach UI helper fields (days_left, google_calendar_url) to an opportunity dict."""
    enriched = dict(item)
    days_left: int | None = None
    deadline = item.get("deadline")
    if deadline:
        try:
            days_left = (date.fromisoformat(str(deadline)) - today_istanbul()).days
        except ValueError:
            days_left = None
    enriched["days_left"] = days_left
    enriched["google_calendar_url"] = build_google_calendar_url(item)
    return enriched


class RadarRequestHandler(BaseHTTPRequestHandler):
    """HTTP handler serving the static dashboard and JSON/ICS API endpoints."""

    settings: Settings
    store: SQLiteOpportunityStore
    web_dir: Path = WEB_DIR

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _read_json_body(self) -> dict[str, Any]:
        content_len = int(self.headers.get("Content-Length") or "0")
        raw_body = self.rfile.read(content_len) if content_len > 0 else b"{}"
        try:
            parsed = json.loads(raw_body.decode("utf-8") or "{}")
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}

    def _send_bytes(
        self,
        body: bytes,
        content_type: str,
        status: int = HTTPStatus.OK,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for key, val in extra_headers.items():
                self.send_header(key, val)
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status=status)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/opportunities":
            qs = parse_qs(parsed.query)
            items = self.store.list_active_opportunities(
                category=(qs.get("category") or [""])[0],
                location_type=(qs.get("location") or [""])[0],
                tag=(qs.get("tag") or [""])[0],
                query=(qs.get("q") or [""])[0],
                tracking=(qs.get("tracking") or [""])[0],
            )
            self._send_json({"items": [enrich_opportunity(item) for item in items]})
            return

        if path == "/api/stats":
            stats = self.store.get_stats()
            stats["integrations"] = self.settings.integration_status()
            stats["today_istanbul"] = today_istanbul().isoformat()
            self._send_json(stats)
            return

        if path == "/api/calendar.ics":
            items = self.store.list_active_opportunities()
            ics_text = generate_ics_for_opportunities(items)
            self._send_bytes(
                ics_text.encode("utf-8"),
                "text/calendar; charset=utf-8",
                extra_headers={
                    "Content-Disposition": 'attachment; filename="cs-firsat-radari.ics"'
                },
            )
            return

        single_match = _SINGLE_ICS_RE.match(path)
        if single_match:
            opp_id = int(single_match.group(1))
            item = self.store.get_opportunity_by_id(opp_id)
            if not item:
                self._send_json({"error": "Fırsat bulunamadı."}, status=HTTPStatus.NOT_FOUND)
                return
            ics_text = generate_ics_for_opportunities([item])
            self._send_bytes(
                ics_text.encode("utf-8"),
                "text/calendar; charset=utf-8",
                extra_headers={
                    "Content-Disposition": f'attachment; filename="firsat-{opp_id}.ics"'
                },
            )
            return

        self._serve_static(path)

    def _handle_tracking_update(self, opp_id: int) -> None:
        body = self._read_json_body()
        user_status = body.get("user_status")
        user_note = body.get("user_note")
        try:
            updated = self.store.update_tracking(
                opp_id=opp_id,
                user_status=str(user_status) if user_status is not None else None,
                user_note=str(user_note) if user_note is not None else None,
            )
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        if not updated:
            self._send_json({"error": "Fırsat bulunamadı."}, status=HTTPStatus.NOT_FOUND)
            return
        self._send_json({"item": enrich_opportunity(updated)})

    def do_PATCH(self) -> None:
        parsed = urlparse(self.path)
        tracking_match = _TRACKING_RE.match(parsed.path)
        if tracking_match:
            self._handle_tracking_update(int(tracking_match.group(1)))
            return
        self._send_json({"error": "Desteklenmeyen uç nokta."}, status=HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)

        tracking_match = _TRACKING_RE.match(parsed.path)
        if tracking_match:
            self._handle_tracking_update(int(tracking_match.group(1)))
            return

        if parsed.path == "/api/verify-links":
            pipeline = OpportunityPipeline(settings=self.settings, store=self.store)
            summary = pipeline.verify_stored_links()
            self._send_json(summary)
            return

        if parsed.path == "/api/scan":
            body = self._read_json_body()
            demo_mode = bool(body.get("demo", False))
            pipeline = OpportunityPipeline(settings=self.settings, store=self.store)
            report = pipeline.run(demo=demo_mode, send_notifications=not demo_mode)
            self._send_json(report.to_dict())
            return

        self._send_json({"error": "Desteklenmeyen uç nokta."}, status=HTTPStatus.NOT_FOUND)

    def _serve_static(self, path: str) -> None:
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        root = self.web_dir.resolve()
        target = (root / rel).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            self._send_json({"error": "Erişim reddedildi."}, status=HTTPStatus.FORBIDDEN)
            return

        if not target.is_file():
            self._send_json({"error": "Dosya bulunamadı."}, status=HTTPStatus.NOT_FOUND)
            return

        mime_type, _ = mimetypes.guess_type(str(target))
        content_type = mime_type or "application/octet-stream"
        if content_type.startswith("text/") or content_type == "application/javascript":
            content_type = f"{content_type}; charset=utf-8"
        self._send_bytes(target.read_bytes(), content_type)


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    settings: Settings | None = None,
    store: SQLiteOpportunityStore | None = None,
    web_dir: Path | None = None,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer bound to host:port."""
    resolved_settings = settings or Settings.from_env()
    resolved_store = store or SQLiteOpportunityStore(resolved_settings.db_path)

    class BoundHandler(RadarRequestHandler):
        pass

    BoundHandler.settings = resolved_settings
    BoundHandler.store = resolved_store
    if web_dir is not None:
        BoundHandler.web_dir = web_dir

    return ThreadingHTTPServer((host, port), BoundHandler)
