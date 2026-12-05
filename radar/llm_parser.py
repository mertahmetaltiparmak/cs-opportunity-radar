"""Stage 2 Structured Extraction: Gemini Flash JSON Schema + Deterministic Offline Fallback."""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.request import Request, urlopen

from radar.config import today_istanbul_iso
from radar.models import ExtractionBatch, Opportunity, parse_iso_date_safe

EXTRACTION_BATCH_JSON_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "events": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "title": {"type": "STRING"},
                    "organizer": {"type": "STRING"},
                    "category": {
                        "type": "STRING",
                        "enum": [
                            "hackathon",
                            "competition",
                            "bootcamp_training",
                            "internship_program",
                            "fellowship_workshop",
                        ],
                    },
                    "deadline": {"type": "STRING", "nullable": True},
                    "event_date": {"type": "STRING", "nullable": True},
                    "location_type": {
                        "type": "STRING",
                        "enum": ["online", "onsite", "hybrid"],
                    },
                    "city": {"type": "STRING", "nullable": True},
                    "tech_tags": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "summary": {"type": "STRING"},
                    "prize_or_benefit": {"type": "STRING", "nullable": True},
                    "primary_url": {"type": "STRING"},
                },
                "required": [
                    "title",
                    "organizer",
                    "category",
                    "location_type",
                    "tech_tags",
                    "summary",
                    "primary_url",
                ],
            },
        }
    },
    "required": ["events"],
}

_DEDUP_VERIFY_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "same_event": {"type": "BOOLEAN"},
        "reason": {"type": "STRING"},
    },
    "required": ["same_event"],
}

_CS_KEYWORDS = (
    "hackathon",
    "yarışma",
    "yarisma",
    "competition",
    "datathon",
    "ideathon",
    "bootcamp",
    "kamp",
    "eğitim",
    "egitim",
    "atölye",
    "atolye",
    "workshop",
    "staj",
    "internship",
    "ctf",
    "yapay zeka",
    "siber güvenlik",
    "yazılım",
    "bilgisayar mühendisliği",
    "cloud",
    "python",
    "rust",
    "ai",
)

_TECH_TAG_VOCAB = (
    "Python",
    "AI",
    "LLM",
    "RAG",
    "PyTorch",
    "NLP",
    "CUDA",
    "Cybersecurity",
    "CTF",
    "DevSecOps",
    "Docker",
    "Kubernetes",
    "Linux",
    "Cloud",
    "React",
    "TypeScript",
    "FastAPI",
    "PostgreSQL",
    "Rust",
    "Embedded",
    "C++",
    "Go",
    "Distributed Systems",
    "Data Science",
    "Machine Learning",
    "SQL",
)

_RETROSPECTIVE_MARKERS = (
    "anılarım",
    "deneyimimi",
    "katıldığım ilk",
    "kişisel notlarımı",
    "neler yaşadım",
)


class GeminiStructuredExtractor:
    """Extract a list of CS opportunities from Markdown via Gemini Structured Outputs."""

    def __init__(self, api_key: str, model: str = "gemini-3.5-flash", timeout: int = 25) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def _generate_json(
        self, system_prompt: str, user_prompt: str, schema: dict[str, Any]
    ) -> dict[str, Any] | None:
        if not self.api_key:
            return None

        aistudio_endpoint = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        vertex_endpoint = (
            f"https://aiplatform.googleapis.com/v1/publishers/google/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )
        candidates = [
            (
                aistudio_endpoint,
                {"Content-Type": "application/json", "x-goog-api-key": self.api_key},
            ),
            (vertex_endpoint, {"Content-Type": "application/json"}),
        ]

        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
                "responseSchema": schema,
            },
        }
        encoded_payload = json.dumps(payload).encode("utf-8")

        for endpoint, headers in candidates:
            req = Request(endpoint, data=encoded_payload, method="POST", headers=headers)
            try:
                with urlopen(req, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8", errors="replace"))
                text = (
                    body.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                )
                if text:
                    return json.loads(text)
            except Exception:
                continue
        return None

    def extract(self, markdown: str, source_url: str) -> ExtractionBatch:
        today_iso = today_istanbul_iso()
        system_prompt = (
            f"Bugünün tarihi (Europe/Istanbul): {today_iso}. "
            "Sen Bilgisayar Mühendisliği öğrencileri ve yazılımcılar için fırsatları analiz eden bir uzmansın. "
            "Verilen sayfa içeriğinde YALNIZCA Bilgisayar Mühendisliği, yazılım, yapay zeka, veri bilimi, "
            "siber güvenlik, gömülü sistemler veya bulut bilişim ile ilgili GELECEK tarihli "
            "(veya son başvurusu geçmemiş) hackathon, yarışma, bootcamp, teknik eğitim/atölye ve "
            "staj programlarını çıkar. Sayfada birden fazla etkinlik varsa HEPSİNİ ayrı nesneler olarak "
            "events dizisine ekle. Geçmiş tarihli haberler, anı/blog yazıları veya ilgisiz sayfalar için "
            "events: [] döndür. Tarihleri yalnızca kesin biliyorsan YYYY-MM-DD formatında ver, yoksa null bırak."
        )
        user_prompt = f"Kaynak URL: {source_url}\n\nSayfa İçeriği (Markdown):\n{markdown[:18000]}"
        parsed = self._generate_json(system_prompt, user_prompt, EXTRACTION_BATCH_JSON_SCHEMA)
        if not parsed:
            return ExtractionBatch(events=[])

        events: list[Opportunity] = []
        for raw_item in parsed.get("events") or []:
            opp = Opportunity.validate_and_normalize(raw_item, fallback_url=source_url)
            if opp:
                events.append(opp)
        return ExtractionBatch(events=events)

    def verify_same_event(self, event_a: Opportunity, event_b: Opportunity) -> bool | None:
        """Ask Gemini Flash to disambiguate gray-zone duplicate candidates."""
        system_prompt = (
            "İki etkinlik kaydının gerçek dünyada tamamen AYNI etkinliğe mi yoksa farklı bir kategori/kulvar/"
            "dönem etkinliğine mi ait olduğunu belirle. Aynı organizasyonun farklı yarışma kulvarları "
            "(ör. Yapay Zeka vs Siber Güvenlik) FARKLI etkinliktir (same_event=false)."
        )
        user_prompt = (
            f"Etkinlik A: {json.dumps(event_a.to_dict(), ensure_ascii=False)}\n"
            f"Etkinlik B: {json.dumps(event_b.to_dict(), ensure_ascii=False)}"
        )
        parsed = self._generate_json(system_prompt, user_prompt, _DEDUP_VERIFY_SCHEMA)
        if not parsed or "same_event" not in parsed:
            return None
        return bool(parsed["same_event"])


class RuleBasedFallbackExtractor:
    """Deterministic Markdown extractor used when GEMINI_API_KEY is not configured."""

    def extract(self, markdown: str, source_url: str) -> ExtractionBatch:
        if not markdown or len(markdown.strip()) < 60:
            return ExtractionBatch(events=[])

        lower_all = markdown.lower()
        if any(marker in lower_all for marker in _RETROSPECTIVE_MARKERS) and "son başvuru" not in lower_all:
            return ExtractionBatch(events=[])

        sections = self._split_event_sections(markdown)
        events: list[Opportunity] = []
        for title, body in sections:
            opp = self._parse_section(title, body, source_url)
            if opp:
                events.append(opp)
        return ExtractionBatch(events=events)

    @staticmethod
    def _split_event_sections(markdown: str) -> list[tuple[str, str]]:
        """Split a page into multiple event sections when H2 blocks each look like an event."""
        h2_matches = list(re.finditer(r"(?m)^##\s+(.+)$", markdown))
        if len(h2_matches) >= 2:
            sections: list[tuple[str, str]] = []
            for idx, match in enumerate(h2_matches):
                start = match.end()
                end = h2_matches[idx + 1].start() if idx + 1 < len(h2_matches) else len(markdown)
                body = markdown[start:end].strip()
                if "son başvuru" in body.lower() or "deadline" in body.lower() or "kategori" in body.lower():
                    sections.append((match.group(1).strip(), body))
            if sections:
                return sections

        h1_match = re.search(r"(?m)^#\s+(.+)$", markdown)
        if h1_match:
            return [(h1_match.group(1).strip(), markdown[h1_match.end() :].strip())]

        first_line = next((ln.strip() for ln in markdown.splitlines() if ln.strip()), "")
        return [(first_line[:120], markdown)]

    @staticmethod
    def _extract_field(body: str, labels: tuple[str, ...]) -> str | None:
        for label in labels:
            pattern = rf"(?im)^(?:-\s*)?{re.escape(label)}\s*:\s*(.+)$"
            match = re.search(pattern, body)
            if match:
                return match.group(1).strip()
        return None

    def _parse_section(self, title: str, body: str, source_url: str) -> Opportunity | None:
        combined_lower = f"{title}\n{body}".lower()
        if not any(kw in combined_lower for kw in _CS_KEYWORDS):
            return None

        deadline_raw = self._extract_field(body, ("Son Başvuru", "Deadline", "Başvuru Tarihi"))
        event_date_raw = self._extract_field(body, ("Etkinlik Tarihi", "Event Date", "Tarih"))

        # Require an explicit future/application signal if no structured deadline field exists.
        if not deadline_raw:
            iso_dates = re.findall(r"\b(\d{4}-\d{2}-\d{2})\b", body)
            deadline_raw = iso_dates[0] if iso_dates else None
        if not deadline_raw and "başvuru" not in combined_lower and "registration" not in combined_lower:
            return None

        organizer = self._extract_field(body, ("Organizatör", "Organizer", "Kurum")) or "Topluluk Duyurusu"
        category_raw = self._extract_field(body, ("Kategori", "Category"))
        if not category_raw:
            if "hackathon" in combined_lower:
                category_raw = "hackathon"
            elif "bootcamp" in combined_lower or "kamp" in combined_lower:
                category_raw = "bootcamp_training"
            elif "atölye" in combined_lower or "workshop" in combined_lower:
                category_raw = "fellowship_workshop"
            elif "staj" in combined_lower or "internship" in combined_lower:
                category_raw = "internship_program"
            else:
                category_raw = "competition"

        location_raw = self._extract_field(body, ("Konum", "Location")) or ""
        city = None
        city_match = re.search(r"\(([^)]+)\)", location_raw)
        if city_match:
            city = city_match.group(1).strip()
        loc_lower = (location_raw or combined_lower).lower()
        if "hybrid" in loc_lower or "hibrit" in loc_lower:
            location_type = "hybrid"
        elif "onsite" in loc_lower or "yüz yüze" in loc_lower:
            location_type = "onsite"
        else:
            location_type = "online"

        prize = self._extract_field(body, ("Ödül", "Prize", "Fayda"))
        tags_raw = self._extract_field(body, ("Teknolojiler", "Etiketler", "Tech Tags"))
        if tags_raw:
            tech_tags = [t.strip() for t in tags_raw.split(",") if t.strip()]
        else:
            tech_tags = [
                tag
                for tag in _TECH_TAG_VOCAB
                if re.search(rf"\b{re.escape(tag.lower())}\b", combined_lower)
            ] or ["Software", "CS"]

        summary = self._extract_field(body, ("Özet", "Summary", "Açıklama"))
        if not summary:
            plain_lines = [
                ln.lstrip("- ").strip()
                for ln in body.splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            ]
            summary = " ".join(plain_lines)[:280]

        return Opportunity.validate_and_normalize(
            {
                "title": title,
                "organizer": organizer,
                "category": category_raw,
                "deadline": parse_iso_date_safe(deadline_raw),
                "event_date": parse_iso_date_safe(event_date_raw) or parse_iso_date_safe(deadline_raw),
                "location_type": location_type,
                "city": city,
                "tech_tags": tech_tags,
                "summary": summary,
                "prize_or_benefit": prize,
                "primary_url": source_url,
            },
            fallback_url=source_url,
        )


class OpportunityParser:
    """Unified Stage 2 parser selecting Gemini Structured Outputs or Rule-Based Fallback."""

    def __init__(self, gemini_api_key: str = "", gemini_model: str = "gemini-3.5-flash") -> None:
        self.gemini = (
            GeminiStructuredExtractor(api_key=gemini_api_key, model=gemini_model)
            if gemini_api_key
            else None
        )
        self.fallback = RuleBasedFallbackExtractor()

    def extract(self, markdown: str, source_url: str) -> ExtractionBatch:
        if self.gemini is not None:
            batch = self.gemini.extract(markdown, source_url)
            if batch.events:
                return batch
        return self.fallback.extract(markdown, source_url)

    def verify_same_event(self, event_a: Opportunity, event_b: Opportunity) -> bool | None:
        if self.gemini is not None:
            return self.gemini.verify_same_event(event_a, event_b)
        return None
