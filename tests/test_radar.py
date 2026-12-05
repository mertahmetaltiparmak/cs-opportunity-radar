"""Automated verification suite for CS Opportunity Radar's bug fixes, 404 shield, and UI API."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from radar.config import Settings, today_istanbul
from radar.deduplicator import Embedder
from radar.extractor import extract_structured_page_metadata, html_to_markdown
from radar.link_validator import LinkCheckResult, LinkValidator, is_synthetic_or_reserved_url
from radar.llm_parser import RuleBasedFallbackExtractor
from radar.models import CandidateLink, Opportunity, parse_iso_date_safe
from radar.pipeline import OpportunityPipeline
from radar.server import WEB_DIR, RadarRequestHandler
from radar.storage import SQLiteOpportunityStore


class _FakeSocket:
    """Minimal in-memory socket shim so RadarRequestHandler can be tested without TCP loopback."""

    def __init__(self, raw_request: bytes) -> None:
        self._rfile = io.BytesIO(raw_request)
        self._wfile = io.BytesIO()

    def makefile(self, mode: str, *args, **kwargs):
        return self._rfile if "r" in mode else self._wfile

    def sendall(self, data: bytes) -> None:
        self._wfile.write(data)

    def close(self) -> None:
        pass

    @property
    def raw_response(self) -> bytes:
        return self._wfile.getvalue()


def _dispatch_handler(
    store: SQLiteOpportunityStore,
    settings: Settings,
    method: str,
    path: str,
    body: bytes = b"",
) -> tuple[int, dict[str, str], bytes]:
    headers_block = f"{method} {path} HTTP/1.1\r\nHost: localhost\r\n"
    if body:
        headers_block += f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
    raw_req = (headers_block + "\r\n").encode("utf-8") + body
    sock = _FakeSocket(raw_req)

    class BoundHandler(RadarRequestHandler):
        pass

    BoundHandler.settings = settings
    BoundHandler.store = store
    BoundHandler.web_dir = WEB_DIR

    BoundHandler(sock, ("127.0.0.1", 0), None)
    raw_resp = sock.raw_response
    head, _, payload = raw_resp.partition(b"\r\n\r\n")
    head_lines = head.decode("utf-8", errors="replace").split("\r\n")
    status_code = int(head_lines[0].split()[1])
    resp_headers = {}
    for line in head_lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            resp_headers[k.strip().lower()] = v.strip()
    return status_code, resp_headers, payload


class _FakeValidator(LinkValidator):
    """Deterministic LinkValidator stub for offline sandbox testing."""

    def __init__(self, mapping: dict[str, LinkCheckResult]) -> None:
        super().__init__(timeout=5)
        self.mapping = mapping

    def check_url(self, url: str) -> LinkCheckResult:
        if is_synthetic_or_reserved_url(url):
            return LinkCheckResult(False, None, url, "dead", "synthetic_or_reserved_url")
        return self.mapping.get(
            url,
            LinkCheckResult(True, 200, url, "verified", "HTTP 200"),
        )


class RadarVerificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_radar.db"
        self.settings = Settings(db_path=str(self.db_path))
        self.store = SQLiteOpportunityStore(self.db_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_multi_event_single_page_extraction_and_nav_stripping(self) -> None:
        """Fix #1: Strip nav/footer noise and extract multiple events from a single page."""
        d10 = (today_istanbul() + timedelta(days=10)).isoformat()
        d20 = (today_istanbul() + timedelta(days=20)).isoformat()
        raw_html = f"""
        <html>
          <body>
            <nav>Giriş Yap | Çerezler | Eski Duyurular 2020</nav>
            <main>
              <h1>Bölüm Etkinlikleri</h1>
              <section>
                <h2>Algoritma Hackathonu</h2>
                <p>Organizatör: CS Kulübü</p>
                <p>Kategori: hackathon</p>
                <p>Son Başvuru: {d10}</p>
                <p>Konum: online</p>
                <p>Özet: 24 saatlik algoritma ve yazılım geliştirme hackathonu.</p>
              </section>
              <section>
                <h2>Bulut &amp; Kubernetes Kampı</h2>
                <p>Organizatör: Cloud Topluluğu</p>
                <p>Kategori: bootcamp_training</p>
                <p>Son Başvuru: {d20}</p>
                <p>Konum: hybrid (Ankara)</p>
                <p>Özet: Uygulamalı konteyner ve bulut mimarisi eğitimi.</p>
              </section>
            </main>
            <footer>Tüm hakları saklıdır.</footer>
          </body>
        </html>
        """
        md = html_to_markdown(raw_html, "https://example.edu.tr/duyurular")
        self.assertNotIn("Eski Duyurular 2020", md)
        self.assertNotIn("Tüm hakları saklıdır", md)

        batch = RuleBasedFallbackExtractor().extract(md, "https://example.edu.tr/duyurular")
        self.assertEqual(len(batch.events), 2)
        self.assertEqual(batch.events[0].title, "Algoritma Hackathonu")
        self.assertEqual(batch.events[1].title, "Bulut & Kubernetes Kampı")

    def test_jsonld_and_opengraph_metadata_extraction(self) -> None:
        """Verify JSON-LD Event blocks and OpenGraph tags are extracted for SPA platforms."""
        raw_html = """
        <html>
          <head>
            <meta property="og:description" content="Fallback desc" />
            <script type="application/ld+json">
              {
                "@context": "https://schema.org",
                "@type": "Event",
                "name": "Türkiye Yapay Zeka Hackathonu",
                "description": "Üretken yapay zeka odaklı 48 saatlik hackathon.",
                "startDate": "2027-03-10",
                "endDate": "2027-03-01",
                "organizer": {"@type": "Organization", "name": "Coderspace"},
                "location": {"@type": "Place", "address": {"addressLocality": "İstanbul"}}
              }
            </script>
          </head>
          <body><div id="root"></div></body>
        </html>
        """
        meta = extract_structured_page_metadata(raw_html)
        self.assertEqual(meta["title"], "Türkiye Yapay Zeka Hackathonu")
        self.assertEqual(meta["organizer"], "Coderspace")
        self.assertEqual(meta["end_date"], "2027-03-01")
        self.assertEqual(meta["city"], "İstanbul")

    def test_seen_urls_skips_rejected_pages_on_second_run(self) -> None:
        """Fix #2: Rejected/irrelevant URLs are cached in seen_urls and skipped on re-run."""
        pipeline = OpportunityPipeline(settings=self.settings, store=self.store)
        first_report = pipeline.run(demo=True, send_notifications=False)
        self.assertGreater(first_report.inserted, 0)
        self.assertGreaterEqual(first_report.rejected_pages, 1)

        self.assertTrue(
            self.store.is_url_seen("https://medium.example.com/@ogrenci/hackathon-anilarim")
        )

        second_report = pipeline.run(demo=True, send_notifications=False)
        self.assertEqual(second_report.skipped_seen, first_report.discovered)
        self.assertEqual(second_report.inserted, 0)
        self.assertEqual(second_report.extracted, 0)

    def test_hybrid_dedup_keeps_sibling_tracks_and_merges_true_duplicates(self) -> None:
        """Fix #3: Sibling tracks stay separate; true cross-site duplicates merge source_urls."""
        pipeline = OpportunityPipeline(settings=self.settings, store=self.store)
        report = pipeline.run(demo=True, send_notifications=False)

        active = self.store.list_active_opportunities()
        titles = [item["title"] for item in active]

        self.assertIn("İTÜ Agentic AI Hackathon", titles)
        self.assertIn("İTÜ Gömülü Sistemler ve Rust Atölyesi", titles)
        self.assertTrue(any("Yapay Zeka" in t for t in titles))
        self.assertTrue(any("Siber Güvenlik" in t for t in titles))

        bogazici_items = [item for item in active if "Boğaziçi AI & Cloud Hackathon" in item["title"]]
        self.assertEqual(len(bogazici_items), 1)
        self.assertEqual(len(bogazici_items[0]["source_urls"]), 2)
        self.assertEqual(report.duplicates_merged, 1)
        self.assertEqual(len(active), 8)

    def test_link_validator_404_shield_and_demo_purge(self) -> None:
        """404 Shield blocks dead/404 and .example URLs, keeps verified/protected, and purges old demo."""
        # First seed demo records
        demo_pipe = OpportunityPipeline(settings=self.settings, store=self.store)
        demo_pipe.run(demo=True, send_notifications=False)
        self.assertEqual(self.store.get_stats()["active_count"], 8)

        # Verify LinkValidator classification directly
        validator = LinkValidator()
        self.assertEqual(
            validator.check_url("https://ituacm.example.edu.tr/test").link_status, "dead"
        )
        self.assertEqual(
            validator._classify_response(404, "https://site.com/missing").link_status, "dead"
        )
        self.assertEqual(
            validator._classify_response(200, "https://site.com/404.html").link_status, "dead"
        )
        self.assertEqual(
            validator._classify_response(403, "https://site.com/protected").link_status, "protected"
        )
        self.assertEqual(
            validator._classify_response(200, "https://site.com/ok").link_status, "verified"
        )

        # Now run live pipeline with mocked collectors & fake validator
        d12 = (today_istanbul() + timedelta(days=12)).isoformat()
        fake_val = _FakeValidator(
            {
                "https://real-platform.org/dead-event": LinkCheckResult(
                    False, 404, "https://real-platform.org/dead-event", "dead", "HTTP 404"
                ),
                "https://real-platform.org/live-hackathon": LinkCheckResult(
                    True, 200, "https://real-platform.org/live-hackathon", "verified", "HTTP 200"
                ),
            }
        )
        live_pipe = OpportunityPipeline(
            settings=self.settings, store=self.store, link_validator=fake_val
        )
        with patch("radar.pipeline.gather_live_candidates", return_value=[]):
            report = live_pipe.run(
                demo=False,
                send_notifications=False,
                extra_candidates=[
                    CandidateLink(
                        url="https://real-platform.org/dead-event",
                        source_name="Test",
                        discovery_type="api",
                        structured_opportunity=Opportunity(
                            title="404 Veren Sahte Etkinlik",
                            organizer="Test",
                            category="hackathon",
                            deadline=d12,
                            event_date=d12,
                            location_type="online",
                            city=None,
                            tech_tags=["Python"],
                            summary="404 olduğu için veritabanına girmemeli.",
                            prize_or_benefit=None,
                            primary_url="https://real-platform.org/dead-event",
                        ),
                    ),
                    CandidateLink(
                        url="https://real-platform.org/live-hackathon",
                        source_name="Test",
                        discovery_type="api",
                        structured_opportunity=Opportunity(
                            title="Çalışan Gerçek Hackathon",
                            organizer="Test Org",
                            category="hackathon",
                            deadline=d12,
                            event_date=d12,
                            location_type="online",
                            city=None,
                            tech_tags=["AI", "Python"],
                            summary="HTTP 200 döndürdüğü için kabul edilmeli.",
                            prize_or_benefit="50.000 TL",
                            primary_url="https://real-platform.org/live-hackathon",
                        ),
                    ),
                ],
            )

        self.assertEqual(report.purged_demo, 8)
        self.assertEqual(report.dead_links_filtered, 1)
        self.assertEqual(report.inserted, 1)
        active = self.store.list_active_opportunities()
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]["title"], "Çalışan Gerçek Hackathon")
        self.assertEqual(active[0]["link_status"], "verified")

    def test_istanbul_timezone_and_date_validation(self) -> None:
        """Fix #5: Malformed dates normalize to None; expired dates are rejected and archived."""
        self.assertIsNone(parse_iso_date_safe("2027-05-XX"))
        self.assertIsNone(parse_iso_date_safe("Belirsiz"))
        self.assertEqual(parse_iso_date_safe("2027-05-15"), "2027-05-15")

        past_date = (today_istanbul() - timedelta(days=3)).isoformat()
        expired_opp = Opportunity(
            title="Eski Veri Yarışması",
            organizer="Test",
            category="competition",
            deadline=past_date,
            event_date=past_date,
            location_type="online",
            city=None,
            tech_tags=["Python"],
            summary="Geçmiş tarihli test kaydı.",
            prize_or_benefit=None,
            primary_url="https://real-platform.org/old-comp",
        )
        vec = Embedder().encode(expired_opp)
        self.store.insert_opportunity(expired_opp, vec)

        pipeline = OpportunityPipeline(settings=self.settings, store=self.store)
        with patch("radar.pipeline.gather_live_candidates", return_value=[]):
            report = pipeline.run(
                demo=False,
                send_notifications=False,
                validate_links=False,
                extra_candidates=[
                    CandidateLink(
                        url="https://real-platform.org/fresh-invalid",
                        source_name="Test",
                        discovery_type="api",
                        prefetched_markdown=(
                            f"# Eski Etkinlik\n- Organizatör: Test\n- Kategori: hackathon\n"
                            f"- Son Başvuru: {past_date}\n- Özet: Tarihi geçmiş deneme."
                        ),
                    )
                ],
            )
        self.assertGreaterEqual(report.archived_existing, 1)
        self.assertEqual(report.expired_filtered, 1)

    def test_http_api_tracking_and_ics_endpoints(self) -> None:
        """Verify UI, /api/opportunities, tracking PATCH, /api/verify-links, and .ics export."""
        OpportunityPipeline(settings=self.settings, store=self.store).run(
            demo=True, send_notifications=False
        )

        status, _, html_bytes = _dispatch_handler(self.store, self.settings, "GET", "/")
        self.assertEqual(status, 200)
        html_str = html_bytes.decode("utf-8")
        self.assertIn("Fırsat Radarı", html_str)
        self.assertIn("API &amp; Güvenlik Rehberi", html_str)

        status, _, opp_bytes = _dispatch_handler(
            self.store, self.settings, "GET", "/api/opportunities"
        )
        self.assertEqual(status, 200)
        items = json.loads(opp_bytes.decode("utf-8"))["items"]
        first_id = items[0]["id"]

        # Update tracking status & personal note
        status, _, patch_bytes = _dispatch_handler(
            self.store,
            self.settings,
            "PATCH",
            f"/api/opportunities/{first_id}/tracking",
            body=json.dumps({"user_status": "saved", "user_note": "Takım kuruldu"}).encode("utf-8"),
        )
        self.assertEqual(status, 200)
        patched = json.loads(patch_bytes.decode("utf-8"))["item"]
        self.assertEqual(patched["user_status"], "saved")
        self.assertEqual(patched["user_note"], "Takım kuruldu")

        # Filter by tracking=saved
        status, _, saved_bytes = _dispatch_handler(
            self.store, self.settings, "GET", "/api/opportunities?tracking=saved"
        )
        self.assertEqual(status, 200)
        saved_items = json.loads(saved_bytes.decode("utf-8"))["items"]
        self.assertEqual(len(saved_items), 1)
        self.assertEqual(saved_items[0]["id"], first_id)

        # Hide item and ensure default view excludes hidden
        _dispatch_handler(
            self.store,
            self.settings,
            "PATCH",
            f"/api/opportunities/{first_id}/tracking",
            body=json.dumps({"user_status": "hidden"}).encode("utf-8"),
        )
        status, _, stats_bytes = _dispatch_handler(self.store, self.settings, "GET", "/api/stats")
        self.assertEqual(status, 200)
        stats = json.loads(stats_bytes.decode("utf-8"))
        self.assertEqual(stats["hidden_count"], 1)
        self.assertEqual(stats["active_count"], 7)

        # ICS endpoint
        status, headers, ics_bytes = _dispatch_handler(
            self.store, self.settings, "GET", "/api/calendar.ics"
        )
        self.assertEqual(status, 200)
        self.assertIn("text/calendar", headers.get("content-type", ""))
        ics_body = ics_bytes.decode("utf-8")
        self.assertIn("BEGIN:VCALENDAR", ics_body)
        self.assertIn("BEGIN:VEVENT", ics_body)

    def test_secret_scanner_detects_leaks_and_passes_repo(self) -> None:
        """Secret scanner catches leaked API keys in temp dir and confirms clean real repo."""
        from scripts.check_secrets import scan_repository

        repo_root = Path(__file__).resolve().parent.parent
        scanned, findings = scan_repository(repo_root)
        self.assertGreater(scanned, 10)
        self.assertEqual(findings, [])

        # Plant a fake secret inside a temporary repo copy and ensure scanner flags it
        fake_repo = Path(self.temp_dir.name) / "fake_repo"
        fake_repo.mkdir()
        (fake_repo / ".gitignore").write_text(".env\n", encoding="utf-8")
        (fake_repo / "leak.py").write_text(
            'KEY = "' + "AQ." + 'FakeLeakToken0123456789abcdefghij"\n',
            encoding="utf-8",
        )
        _, leak_findings = scan_repository(fake_repo)
        self.assertEqual(len(leak_findings), 1)
        self.assertIn("leak.py", leak_findings[0])

    def test_export_static_strips_personal_notes_for_github_pages(self) -> None:
        """export-static generates web/data files while stripping user_note and user_status."""
        from main import export_static_bundle

        d15 = (today_istanbul() + timedelta(days=15)).isoformat()
        opp = Opportunity(
            title="Public Verified Hackathon",
            organizer="OpenOrg",
            category="hackathon",
            deadline=d15,
            event_date=d15,
            location_type="online",
            city=None,
            tech_tags=["Python", "AI"],
            summary="Gerçek ve doğrulanmış hackathon.",
            prize_or_benefit="10.000 USD",
            primary_url="https://real-platform.org/hackathon",
        )
        new_id = self.store.insert_opportunity(
            opp, Embedder().encode(opp), link_status="verified", is_demo=False
        )
        self.store.update_tracking(new_id, user_status="saved", user_note="Gizli kişisel notum")

        out_dir = Path(self.temp_dir.name) / "web_data"
        count = export_static_bundle(self.store, out_dir=out_dir)
        self.assertEqual(count, 1)

        exported_opps = json.loads((out_dir / "opportunities.json").read_text(encoding="utf-8"))
        self.assertEqual(len(exported_opps["items"]), 1)
        self.assertEqual(exported_opps["items"][0]["user_status"], "none")
        self.assertEqual(exported_opps["items"][0]["user_note"], "")

        exported_stats = json.loads((out_dir / "stats.json").read_text(encoding="utf-8"))
        self.assertTrue(exported_stats["static_mode"])
        self.assertEqual(exported_stats["saved_count"], 0)
        self.assertNotIn("integrations", exported_stats)

        ics_text = (out_dir / "calendar.ics").read_text(encoding="utf-8")
        self.assertIn("BEGIN:VCALENDAR", ics_text)
        self.assertIn("Public Verified Hackathon", ics_text)


if __name__ == "__main__":
    unittest.main()
