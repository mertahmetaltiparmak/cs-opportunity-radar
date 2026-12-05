"""Stage 3 Storage: SQLite persistence (seen_urls, tracking, link health) + Supabase sync."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import timedelta
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterator
from urllib.request import Request, urlopen

from radar.config import now_istanbul, today_istanbul
from radar.models import Opportunity, canonicalize_url, url_hash

VALID_USER_STATUSES = ("none", "saved", "applied", "hidden")


class SQLiteOpportunityStore:
    """Persistent local store with seen_urls cache, link health, and personal tracking."""

    def __init__(self, db_path: str | Path = "data/opportunities.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS seen_urls (
                    url_hash TEXT PRIMARY KEY,
                    canonical_url TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    checked_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS opportunities (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    organizer TEXT NOT NULL,
                    category TEXT NOT NULL,
                    deadline TEXT,
                    event_date TEXT,
                    location_type TEXT NOT NULL,
                    city TEXT,
                    tech_tags_json TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    prize_or_benefit TEXT,
                    primary_url TEXT NOT NULL,
                    source_urls_json TEXT NOT NULL,
                    embedding_json TEXT NOT NULL,
                    link_status TEXT NOT NULL DEFAULT 'unverified',
                    last_checked_at TEXT,
                    user_status TEXT NOT NULL DEFAULT 'none',
                    user_note TEXT NOT NULL DEFAULT '',
                    is_demo INTEGER NOT NULL DEFAULT 0,
                    is_archived INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(primary_url, title)
                );

                CREATE INDEX IF NOT EXISTS idx_opportunities_active_deadline
                    ON opportunities (is_archived, deadline);
                """
            )
            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(opportunities)").fetchall()
            }
            migrations = {
                "link_status": "ALTER TABLE opportunities ADD COLUMN link_status TEXT NOT NULL DEFAULT 'unverified'",
                "last_checked_at": "ALTER TABLE opportunities ADD COLUMN last_checked_at TEXT",
                "user_status": "ALTER TABLE opportunities ADD COLUMN user_status TEXT NOT NULL DEFAULT 'none'",
                "user_note": "ALTER TABLE opportunities ADD COLUMN user_note TEXT NOT NULL DEFAULT ''",
                "is_demo": "ALTER TABLE opportunities ADD COLUMN is_demo INTEGER NOT NULL DEFAULT 0",
            }
            for col_name, ddl in migrations.items():
                if col_name not in existing_cols:
                    conn.execute(ddl)

    def is_url_seen(self, url: str) -> bool:
        """Check whether a detail URL has already been inspected."""
        hashed = url_hash(url)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM seen_urls WHERE url_hash = ? LIMIT 1",
                (hashed,),
            ).fetchone()
            return row is not None

    def mark_url_seen(self, url: str, source_name: str, status: str) -> None:
        """Record any inspected detail URL so invalid/dead pages are never re-processed."""
        canonical = canonicalize_url(url) or url
        hashed = url_hash(canonical)
        now_iso = now_istanbul().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO seen_urls (url_hash, canonical_url, source_name, status, checked_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(url_hash) DO UPDATE SET
                    status = excluded.status,
                    checked_at = excluded.checked_at
                """,
                (hashed, canonical, source_name, status, now_iso),
            )

    def purge_demo_opportunities(self) -> int:
        """Remove synthetic demo records and their cached seen_urls entries."""
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM opportunities WHERE is_demo = 1 OR primary_url LIKE '%.example.%'"
            )
            conn.execute("DELETE FROM seen_urls WHERE canonical_url LIKE '%.example.%'")
            return cursor.rowcount

    def insert_opportunity(
        self,
        opp: Opportunity,
        embedding: list[float],
        link_status: str = "unverified",
        last_checked_at: str | None = None,
        is_demo: bool = False,
    ) -> int:
        """Insert a validated opportunity and return its database ID."""
        now_iso = now_istanbul().isoformat()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO opportunities (
                    title, organizer, category, deadline, event_date,
                    location_type, city, tech_tags_json, summary, prize_or_benefit,
                    primary_url, source_urls_json, embedding_json,
                    link_status, last_checked_at, user_status, user_note, is_demo,
                    is_archived, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'none', '', ?, 0, ?, ?)
                """,
                (
                    opp.title,
                    opp.organizer,
                    opp.category,
                    opp.deadline,
                    opp.event_date,
                    opp.location_type,
                    opp.city,
                    json.dumps(opp.tech_tags, ensure_ascii=False),
                    opp.summary,
                    opp.prize_or_benefit,
                    opp.primary_url,
                    json.dumps(opp.source_urls, ensure_ascii=False),
                    json.dumps(embedding),
                    link_status,
                    last_checked_at,
                    1 if is_demo else 0,
                    now_iso,
                    now_iso,
                ),
            )
            return int(cursor.lastrowid)

    def append_source_urls(self, opp_id: int, new_urls: list[str]) -> bool:
        """Merge alternative source URLs into an existing opportunity record."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT source_urls_json FROM opportunities WHERE id = ?",
                (opp_id,),
            ).fetchone()
            if not row:
                return False

            existing: list[str] = json.loads(row["source_urls_json"])
            changed = False
            for raw_url in new_urls:
                norm = canonicalize_url(raw_url) or raw_url
                if norm and norm not in existing:
                    existing.append(norm)
                    changed = True

            if changed:
                conn.execute(
                    """
                    UPDATE opportunities
                    SET source_urls_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        json.dumps(existing, ensure_ascii=False),
                        now_istanbul().isoformat(),
                        opp_id,
                    ),
                )
            return changed

    def update_tracking(
        self,
        opp_id: int,
        user_status: str | None = None,
        user_note: str | None = None,
    ) -> dict[str, Any] | None:
        """Update user_status ('none'|'saved'|'applied'|'hidden') and/or personal note."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM opportunities WHERE id = ?", (opp_id,)).fetchone()
            if not row:
                return None

            next_status = row["user_status"]
            if user_status is not None:
                cleaned = user_status.strip().lower()
                if cleaned not in VALID_USER_STATUSES:
                    raise ValueError(f"Geçersiz takip durumu: {user_status}")
                next_status = cleaned

            next_note = row["user_note"] if user_note is None else str(user_note)[:2000]
            conn.execute(
                """
                UPDATE opportunities
                SET user_status = ?, user_note = ?, updated_at = ?
                WHERE id = ?
                """,
                (next_status, next_note, now_istanbul().isoformat(), opp_id),
            )
        return self.get_opportunity_by_id(opp_id)

    def update_link_status(
        self,
        opp_id: int,
        link_status: str,
        final_url: str | None = None,
        archive_if_dead: bool = True,
    ) -> None:
        """Persist latest HTTP link verification status and optionally archive dead links."""
        now_iso = now_istanbul().isoformat()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT primary_url, source_urls_json, is_archived FROM opportunities WHERE id = ?",
                (opp_id,),
            ).fetchone()
            if not row:
                return

            new_primary = row["primary_url"]
            sources: list[str] = json.loads(row["source_urls_json"])
            if final_url and link_status in ("verified", "protected"):
                norm_final = canonicalize_url(final_url) or final_url
                if norm_final and norm_final not in sources:
                    sources.insert(0, norm_final)
                # Keep primary_url updated only if it doesn't break uniqueness
                new_primary = norm_final or new_primary

            next_archived = 1 if (archive_if_dead and link_status == "dead") else row["is_archived"]
            try:
                conn.execute(
                    """
                    UPDATE opportunities
                    SET link_status = ?, last_checked_at = ?, primary_url = ?,
                        source_urls_json = ?, is_archived = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        link_status,
                        now_iso,
                        new_primary,
                        json.dumps(sources, ensure_ascii=False),
                        next_archived,
                        now_iso,
                        opp_id,
                    ),
                )
            except sqlite3.IntegrityError:
                conn.execute(
                    """
                    UPDATE opportunities
                    SET link_status = ?, last_checked_at = ?, is_archived = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (link_status, now_iso, next_archived, now_iso, opp_id),
                )

    def archive_expired(self, today_iso: str) -> int:
        """Mark opportunities whose deadline has passed as archived."""
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE opportunities
                SET is_archived = 1, updated_at = ?
                WHERE is_archived = 0
                  AND deadline IS NOT NULL
                  AND deadline < ?
                """,
                (now_istanbul().isoformat(), today_iso),
            )
            return cursor.rowcount

    def _row_to_dict(self, row: sqlite3.Row, include_embedding: bool = False) -> dict[str, Any]:
        item = {
            "id": row["id"],
            "title": row["title"],
            "organizer": row["organizer"],
            "category": row["category"],
            "deadline": row["deadline"],
            "event_date": row["event_date"],
            "location_type": row["location_type"],
            "city": row["city"],
            "tech_tags": json.loads(row["tech_tags_json"]),
            "summary": row["summary"],
            "prize_or_benefit": row["prize_or_benefit"],
            "primary_url": row["primary_url"],
            "source_urls": json.loads(row["source_urls_json"]),
            "link_status": row["link_status"],
            "last_checked_at": row["last_checked_at"],
            "user_status": row["user_status"],
            "user_note": row["user_note"],
            "is_demo": bool(row["is_demo"]),
            "is_archived": bool(row["is_archived"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        if include_embedding:
            item["embedding"] = json.loads(row["embedding_json"])
        return item

    def list_active_opportunities(
        self,
        category: str = "",
        location_type: str = "",
        tag: str = "",
        query: str = "",
        tracking: str = "",
        include_embedding: bool = False,
    ) -> list[dict[str, Any]]:
        """List active opportunities filtered by category, location, tracking view, tag, and query."""
        sql = "SELECT * FROM opportunities WHERE is_archived = 0"
        params: list[Any] = []

        if tracking in ("saved", "applied", "hidden"):
            sql += " AND user_status = ?"
            params.append(tracking)
        else:
            sql += " AND user_status != 'hidden'"

        if category and category != "all":
            sql += " AND category = ?"
            params.append(category)
        if location_type and location_type != "all":
            sql += " AND location_type = ?"
            params.append(location_type)

        sql += " ORDER BY CASE WHEN deadline IS NULL THEN 1 ELSE 0 END, deadline ASC, id DESC"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()

        results = [self._row_to_dict(row, include_embedding=include_embedding) for row in rows]

        if tracking == "urgent":
            cutoff = (today_istanbul() + timedelta(days=7)).isoformat()
            results = [
                item
                for item in results
                if item.get("deadline") and item["deadline"] <= cutoff
            ]

        if tag:
            tag_lower = tag.lower()
            results = [
                item
                for item in results
                if any(t.lower() == tag_lower for t in item["tech_tags"])
            ]
        if query:
            q_lower = query.lower()
            results = [
                item
                for item in results
                if q_lower in item["title"].lower()
                or q_lower in item["summary"].lower()
                or q_lower in item["organizer"].lower()
                or q_lower in (item.get("user_note") or "").lower()
                or any(q_lower in t.lower() for t in item["tech_tags"])
            ]
        return results

    def get_opportunity_by_id(self, opp_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM opportunities WHERE id = ?", (opp_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def get_stats(self) -> dict[str, Any]:
        """Return aggregate dashboard, link health, and tracking statistics."""
        with self._connect() as conn:
            active_rows = conn.execute(
                "SELECT category, source_urls_json, link_status, user_status FROM opportunities WHERE is_archived = 0"
            ).fetchall()
            seen_total = conn.execute("SELECT COUNT(*) FROM seen_urls").fetchone()[0]
            seen_rejected = conn.execute(
                "SELECT COUNT(*) FROM seen_urls WHERE status IN ('rejected', 'expired', 'dead_link')"
            ).fetchone()[0]
            archived_total = conn.execute(
                "SELECT COUNT(*) FROM opportunities WHERE is_archived = 1"
            ).fetchone()[0]

        by_category: dict[str, int] = {}
        merged_sources = 0
        verified_links = 0
        saved_count = 0
        applied_count = 0
        hidden_count = 0
        visible_active = 0

        for row in active_rows:
            status = row["user_status"]
            if status == "saved":
                saved_count += 1
            elif status == "applied":
                applied_count += 1
            elif status == "hidden":
                hidden_count += 1

            if status != "hidden":
                visible_active += 1
                cat = row["category"]
                by_category[cat] = by_category.get(cat, 0) + 1
                if row["link_status"] in ("verified", "protected"):
                    verified_links += 1

            sources = json.loads(row["source_urls_json"])
            if len(sources) > 1:
                merged_sources += len(sources) - 1

        return {
            "active_count": visible_active,
            "archived_count": archived_total,
            "seen_urls_count": seen_total,
            "filtered_noise_count": seen_rejected,
            "merged_duplicates_count": merged_sources,
            "verified_links_count": verified_links,
            "saved_count": saved_count,
            "applied_count": applied_count,
            "hidden_count": hidden_count,
            "by_category": by_category,
        }


class SupabaseSyncClient:
    """Optional Supabase REST sync for cloud PostgreSQL + pgvector persistence."""

    def __init__(self, url: str, service_key: str, timeout: int = 15) -> None:
        self.url = url.rstrip("/")
        self.service_key = service_key
        self.timeout = timeout

    @property
    def enabled(self) -> bool:
        return bool(self.url and self.service_key)

    def _post(self, table: str, payload: dict[str, Any], on_conflict: str = "") -> None:
        if not self.enabled:
            return
        endpoint = f"{self.url}/rest/v1/{table}"
        if on_conflict:
            endpoint = f"{endpoint}?on_conflict={on_conflict}"
        req = Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "apikey": self.service_key,
                "Authorization": f"Bearer {self.service_key}",
                "Content-Type": "application/json",
                "Prefer": "resolution=merge-duplicates",
            },
        )
        try:
            with urlopen(req, timeout=self.timeout):
                pass
        except Exception:
            pass

    def upsert_seen_url(self, url: str, source_name: str, status: str) -> None:
        canonical = canonicalize_url(url) or url
        self._post(
            "seen_urls",
            {
                "url_hash": url_hash(canonical),
                "canonical_url": canonical,
                "source_name": source_name,
                "status": status,
                "checked_at": now_istanbul().isoformat(),
            },
            on_conflict="url_hash",
        )

    def upsert_opportunity(self, opp: Opportunity, embedding: list[float]) -> None:
        payload = opp.to_dict()
        payload["embedding"] = embedding if len(embedding) in (256, 768) else None
        payload["updated_at"] = now_istanbul().isoformat()
        self._post("opportunities", payload, on_conflict="primary_url,title")
