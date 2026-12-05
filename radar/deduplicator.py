"""Stage 3 Hybrid Deduplication: Embeddings + Sibling-Track Guard + Gray-Zone Verifier."""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date
from typing import Any, Callable
from urllib.request import Request, urlopen

from radar.models import Opportunity, canonicalize_url

_STOPWORDS = {
    "ve",
    "ile",
    "için",
    "icin",
    "the",
    "and",
    "for",
    "başvuruları",
    "basvurulari",
    "başvuru",
    "basvuru",
    "açıldı",
    "acildi",
    "duyurusu",
    "etkinliği",
    "etkinligi",
    "programı",
    "programi",
}

# Pairs of domain/track markers that distinguish sibling events under the same organizer.
_EXCLUSIVE_TRACK_GROUPS: list[tuple[str, ...]] = [
    ("yapay zeka", "ai", "llm", "nlp", "veri bilimi", "data science", "machine learning"),
    ("siber güvenlik", "siber guvenlik", "cybersecurity", "ctf", "devsecops", "ağ güvenliği"),
    ("gömülü", "embedded", "rtos", "donanım", "hardware", "iot"),
    ("insansız hava", "uav", "drone", "roket", "havacılık"),
    ("fintech", "finans", "blockchain", "web3"),
    ("oyun", "game", "unity", "unreal"),
    ("frontend", "react", "ui/ux"),
    ("backend", "microservices", "distributed"),
    ("lise", "high school"),
    ("üniversite", "universite", "university"),
    ("dönem 1", "donem 1", "phase 1", "1. dönem"),
    ("dönem 2", "donem 2", "phase 2", "2. dönem"),
]


def _tokenize(text: str) -> list[str]:
    cleaned = re.sub(r"[^\w\sçğıöşüÇĞİÖŞÜ]", " ", (text or "").lower())
    return [tok for tok in cleaned.split() if len(tok) >= 2 and tok not in _STOPWORDS]


def local_hash_embedding(text: str, dims: int = 256) -> list[float]:
    """Compute a deterministic L2-normalized hashed feature vector (word + 3-gram)."""
    vec = [0.0] * dims
    tokens = _tokenize(text)
    if not tokens:
        return vec

    for tok in tokens:
        idx = int(hashlib.md5(f"w:{tok}".encode("utf-8")).hexdigest(), 16) % dims
        vec[idx] += 2.0
        if len(tok) >= 3:
            for i in range(len(tok) - 2):
                gram = tok[i : i + 3]
                g_idx = int(hashlib.md5(f"g:{gram}".encode("utf-8")).hexdigest(), 16) % dims
                vec[g_idx] += 0.6

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity between two equal-length float vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class Embedder:
    """Generate embeddings via Gemini text-embedding-004 or local deterministic hashing."""

    def __init__(self, gemini_api_key: str = "", timeout: int = 15) -> None:
        self.gemini_api_key = gemini_api_key
        self.timeout = timeout

    def encode(self, opportunity: Opportunity) -> list[float]:
        text = f"{opportunity.title} | {opportunity.organizer} | {opportunity.summary}"
        if self.gemini_api_key:
            remote_vec = self._encode_gemini(text)
            if remote_vec:
                return remote_vec
        return local_hash_embedding(text)

    def _encode_gemini(self, text: str) -> list[float] | None:
        endpoint = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "text-embedding-004:embedContent"
        )
        payload = {
            "model": "models/text-embedding-004",
            "content": {"parts": [{"text": text[:4000]}]},
        }
        req = Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self.gemini_api_key,
            },
        )
        try:
            with urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8", errors="replace"))
            values = (body.get("embedding") or {}).get("values")
            if isinstance(values, list) and values:
                return [float(x) for x in values]
        except Exception:
            return None
        return None


def _matched_track_groups(title: str) -> set[int]:
    lower = (title or "").lower()
    matched: set[int] = set()
    for idx, group in enumerate(_EXCLUSIVE_TRACK_GROUPS):
        if any(re.search(rf"\b{re.escape(term)}\b", lower) for term in group):
            matched.add(idx)
    return matched


def has_sibling_conflict(a: Opportunity, b: Opportunity) -> bool:
    """Return True if two records clearly represent distinct sibling tracks or periods."""
    if a.category != b.category:
        return True

    if a.deadline and b.deadline:
        try:
            delta = abs((date.fromisoformat(a.deadline) - date.fromisoformat(b.deadline)).days)
            if delta > 3:
                return True
        except ValueError:
            pass

    groups_a = _matched_track_groups(a.title)
    groups_b = _matched_track_groups(b.title)
    if groups_a and groups_b and groups_a != groups_b:
        return True

    return False


class HybridDeduplicator:
    """Hybrid deduplication combining canonical URL match, vector similarity, and metadata guards."""

    def __init__(
        self,
        high_threshold: float = 0.94,
        gray_threshold: float = 0.72,
        llm_verifier: Callable[[Opportunity, Opportunity], bool | None] | None = None,
    ) -> None:
        self.high_threshold = high_threshold
        self.gray_threshold = gray_threshold
        self.llm_verifier = llm_verifier

    def find_duplicate(
        self,
        candidate: Opportunity,
        candidate_vec: list[float],
        existing_records: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        """Return the matching stored opportunity dict if duplicate, else None."""
        cand_urls = {canonicalize_url(u) for u in candidate.source_urls if u}
        cand_title_tokens = set(_tokenize(candidate.title))

        # 1. Exact canonical URL overlap (skip if sibling conflict or clearly different title on a multi-event page)
        for record in existing_records:
            existing_urls = {
                canonicalize_url(u)
                for u in [record.get("primary_url", ""), *(record.get("source_urls") or [])]
                if u
            }
            if cand_urls & existing_urls:
                existing_opp = Opportunity.validate_and_normalize(
                    record, fallback_url=record.get("primary_url", "")
                )
                if not existing_opp or has_sibling_conflict(candidate, existing_opp):
                    continue
                existing_tokens = set(_tokenize(existing_opp.title))
                if cand_title_tokens and existing_tokens:
                    jaccard = len(cand_title_tokens & existing_tokens) / len(
                        cand_title_tokens | existing_tokens
                    )
                    if jaccard < 0.45:
                        continue
                return record

        # 2. Vector similarity + sibling conflict guard + gray-zone verification
        best_match: dict[str, Any] | None = None
        best_score = 0.0

        for record in existing_records:
            existing_opp = Opportunity.validate_and_normalize(
                record, fallback_url=record.get("primary_url", "")
            )
            if not existing_opp:
                continue

            if has_sibling_conflict(candidate, existing_opp):
                continue

            existing_vec = record.get("embedding") or []
            if not existing_vec or len(existing_vec) != len(candidate_vec):
                existing_vec = local_hash_embedding(
                    f"{existing_opp.title} | {existing_opp.organizer} | {existing_opp.summary}"
                )

            score = cosine_similarity(candidate_vec, existing_vec)
            if score > best_score:
                best_score = score
                best_match = record

        if not best_match:
            return None

        if best_score >= self.high_threshold:
            return best_match

        if best_score >= self.gray_threshold:
            existing_opp = Opportunity.validate_and_normalize(
                best_match, fallback_url=best_match.get("primary_url", "")
            )
            if not existing_opp:
                return None

            if self.llm_verifier is not None:
                verdict = self.llm_verifier(candidate, existing_opp)
                if verdict is not None:
                    return best_match if verdict else None

            # Deterministic gray-zone fallback: require strong title overlap + matching deadline
            existing_tokens = set(_tokenize(existing_opp.title))
            if not cand_title_tokens or not existing_tokens:
                return None
            jaccard = len(cand_title_tokens & existing_tokens) / len(
                cand_title_tokens | existing_tokens
            )
            same_deadline = (
                candidate.deadline is not None
                and existing_opp.deadline is not None
                and candidate.deadline == existing_opp.deadline
            )
            if jaccard >= 0.55 and (same_deadline or candidate.deadline is None):
                return best_match

        return None
