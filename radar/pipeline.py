"""End-to-end 3-stage opportunity pipeline orchestrator with 404 Link Shield."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from radar.collectors import DemoSeedCollector, gather_live_candidates
from radar.config import Settings, now_istanbul, today_istanbul_iso
from radar.deduplicator import Embedder, HybridDeduplicator
from radar.extractor import WebExtractor
from radar.link_validator import LinkValidator
from radar.llm_parser import OpportunityParser
from radar.models import CandidateLink, Opportunity, canonicalize_url
from radar.notifier import TelegramNotifier
from radar.storage import SQLiteOpportunityStore, SupabaseSyncClient


@dataclass
class PipelineReport:
    """Structured telemetry report returned after every pipeline execution."""

    mode: str
    today_istanbul: str
    purged_demo: int = 0
    archived_existing: int = 0
    discovered: int = 0
    skipped_seen: int = 0
    extracted: int = 0
    rejected_pages: int = 0
    expired_filtered: int = 0
    dead_links_filtered: int = 0
    duplicates_merged: int = 0
    inserted: int = 0
    notifications_sent: int = 0
    inserted_titles: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class OpportunityPipeline:
    """Coordinate Stage 1 discovery, Stage 2 batch extraction, Link Shield, and Stage 3 dedup."""

    def __init__(
        self,
        settings: Settings | None = None,
        store: SQLiteOpportunityStore | None = None,
        link_validator: LinkValidator | None = None,
    ) -> None:
        self.settings = settings or Settings.from_env()
        self.store = store or SQLiteOpportunityStore(self.settings.db_path)
        self.extractor = WebExtractor(
            jina_api_key=self.settings.jina_api_key,
            timeout=self.settings.http_timeout,
        )
        self.parser = OpportunityParser(
            gemini_api_key=self.settings.gemini_api_key,
            gemini_model=self.settings.gemini_model,
        )
        self.embedder = Embedder(
            gemini_api_key=self.settings.gemini_api_key,
            timeout=self.settings.http_timeout,
        )
        self.deduplicator = HybridDeduplicator(
            llm_verifier=self.parser.verify_same_event if self.settings.gemini_api_key else None
        )
        self.link_validator = link_validator or LinkValidator(timeout=10)
        self.notifier = TelegramNotifier(
            bot_token=self.settings.telegram_bot_token,
            chat_id=self.settings.telegram_chat_id,
            timeout=self.settings.http_timeout,
        )
        self.supabase = SupabaseSyncClient(
            url=self.settings.supabase_url,
            service_key=self.settings.supabase_service_key,
            timeout=self.settings.http_timeout,
        )

    def _record_seen(self, url: str, source_name: str, status: str) -> None:
        self.store.mark_url_seen(url, source_name, status)
        if self.supabase.enabled:
            self.supabase.upsert_seen_url(url, source_name, status)

    def _process_candidate(
        self,
        candidate: CandidateLink,
        today_iso: str,
        active_records: list[dict],
        report: PipelineReport,
        send_notifications: bool,
        validate_links: bool,
    ) -> None:
        if self.store.is_url_seen(candidate.url):
            report.skipped_seen += 1
            return

        events: list[Opportunity]
        if candidate.structured_opportunity is not None:
            events = [candidate.structured_opportunity]
        else:
            markdown = candidate.prefetched_markdown
            if markdown is None:
                markdown = self.extractor.fetch_as_markdown(candidate.url)
            if not markdown or len(markdown.strip()) < 80:
                self._record_seen(candidate.url, candidate.source_name, "error")
                report.rejected_pages += 1
                return

            batch = self.parser.extract(markdown, candidate.url)
            events = batch.events

        if not events:
            self._record_seen(candidate.url, candidate.source_name, "rejected")
            report.rejected_pages += 1
            return

        report.extracted += len(events)

        any_valid = False
        any_duplicate = False
        any_dead = False
        all_expired = True
        is_demo_item = candidate.discovery_type == "demo"

        for opp in events:
            if opp.deadline and opp.deadline < today_iso:
                report.expired_filtered += 1
                continue

            all_expired = False

            link_status = "demo" if is_demo_item else "unverified"
            checked_at: str | None = None
            if validate_links and not is_demo_item:
                check = self.link_validator.check_url(opp.primary_url)
                if not check.ok:
                    any_dead = True
                    report.dead_links_filtered += 1
                    continue
                link_status = check.link_status
                checked_at = now_istanbul().isoformat()
                if check.final_url:
                    resolved = canonicalize_url(check.final_url) or check.final_url
                    if resolved and resolved != opp.primary_url:
                        opp.primary_url = resolved
                        if resolved not in opp.source_urls:
                            opp.source_urls.insert(0, resolved)

            embedding = self.embedder.encode(opp)
            duplicate_of = self.deduplicator.find_duplicate(opp, embedding, active_records)

            if duplicate_of is not None:
                any_duplicate = True
                self.store.append_source_urls(duplicate_of["id"], opp.source_urls)
                for src in opp.source_urls:
                    if src not in duplicate_of["source_urls"]:
                        duplicate_of["source_urls"].append(src)
                report.duplicates_merged += 1
                continue

            any_valid = True
            new_id = self.store.insert_opportunity(
                opp,
                embedding,
                link_status=link_status,
                last_checked_at=checked_at,
                is_demo=is_demo_item,
            )
            stored_dict = {
                "id": new_id,
                **opp.to_dict(),
                "embedding": embedding,
            }
            active_records.append(stored_dict)
            report.inserted += 1
            report.inserted_titles.append(opp.title)

            if self.supabase.enabled and not is_demo_item:
                self.supabase.upsert_opportunity(opp, embedding)

            if send_notifications and not is_demo_item and self.notifier.send(opp):
                report.notifications_sent += 1

        if any_valid:
            status = "valid"
        elif any_duplicate:
            status = "duplicate"
        elif any_dead:
            status = "dead_link"
        elif all_expired:
            status = "expired"
        else:
            status = "rejected"
        self._record_seen(candidate.url, candidate.source_name, status)

    def verify_stored_links(self) -> dict[str, int]:
        """Re-check all active non-demo stored links and archive any 404/dead URLs."""
        records = self.store.list_active_opportunities()
        items = [
            (rec["id"], rec["primary_url"])
            for rec in records
            if not rec.get("is_demo")
        ]
        results = self.link_validator.check_many(items, max_workers=6)
        verified = 0
        protected = 0
        archived_dead = 0

        for opp_id, check in results.items():
            self.store.update_link_status(
                opp_id,
                link_status=check.link_status,
                final_url=check.final_url if check.ok else None,
                archive_if_dead=True,
            )
            if check.link_status == "verified":
                verified += 1
            elif check.link_status == "protected":
                protected += 1
            else:
                archived_dead += 1

        return {
            "checked": len(items),
            "verified": verified,
            "protected": protected,
            "archived_dead": archived_dead,
        }

    def run(
        self,
        demo: bool = False,
        include_demo: bool = False,
        send_notifications: bool = True,
        validate_links: bool | None = None,
        extra_candidates: list[CandidateLink] | None = None,
    ) -> PipelineReport:
        """Execute full pipeline run and return structured metrics."""
        today_iso = today_istanbul_iso()
        mode = "demo" if demo else ("live+demo" if include_demo else "live")
        report = PipelineReport(mode=mode, today_istanbul=today_iso)

        if not demo and not include_demo:
            report.purged_demo = self.store.purge_demo_opportunities()

        report.archived_existing = self.store.archive_expired(today_iso)

        candidates: list[CandidateLink] = []
        if demo or include_demo:
            candidates.extend(DemoSeedCollector().collect())
        if not demo:
            candidates.extend(gather_live_candidates(self.settings, self.extractor))
        if extra_candidates:
            candidates.extend(extra_candidates)

        report.discovered = len(candidates)
        active_records = self.store.list_active_opportunities(include_embedding=True)
        should_validate = (not demo) if validate_links is None else validate_links

        for candidate in candidates:
            self._process_candidate(
                candidate=candidate,
                today_iso=today_iso,
                active_records=active_records,
                report=report,
                send_notifications=send_notifications and not demo,
                validate_links=should_validate,
            )

        return report
