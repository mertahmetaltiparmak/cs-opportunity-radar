"""Pre-commit and CI secret & hygiene scanner for CS Opportunity Radar."""

from __future__ import annotations

import re
import sys
from pathlib import Path

SKIP_DIRS = {".git", "__pycache__", "data", ".venv", "venv", "node_modules"}
SKIP_FILES = {".env"}

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Google AI Studio Key", re.compile(r"AIza[0-9A-Za-z_-]{30,}")),
    ("Google Vertex Express Key", re.compile(r"AQ\.[0-9A-Za-z_-]{25,}")),
    ("Tavily API Key", re.compile(r"tvly-[0-9A-Za-z_-]{16,}")),
    ("OpenAI / Anthropic Key", re.compile(r"\bsk-(?:proj-|ant-)?[0-9A-Za-z_-]{20,}")),
    ("Telegram Bot Token", re.compile(r"\b\d{8,11}:[A-Za-z0-9_-]{34,}\b")),
    ("Supabase Service JWT", re.compile(r"SUPABASE_SERVICE_KEY=eyJ[0-9A-Za-z_-]{20,}")),
]


def scan_repository(root: Path) -> tuple[int, list[str]]:
    """Scan repository files for exposed API keys, untracked .db files, or missing .gitignore rules."""
    findings: list[str] = []

    gitignore = root / ".gitignore"
    if not gitignore.is_file():
        findings.append(".gitignore dosyası bulunamadı.")
    else:
        gi_lines = {ln.strip() for ln in gitignore.read_text(encoding="utf-8").splitlines()}
        if ".env" not in gi_lines:
            findings.append(".gitignore içinde '.env' kuralı eksik.")

    scanned = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = set(path.relative_to(root).parts[:-1])
        if rel_parts & SKIP_DIRS:
            continue
        if path.name in SKIP_FILES or path.name.startswith(".env.") and path.name != ".env.example":
            continue

        rel_str = str(path.relative_to(root)).replace("\\", "/")
        if path.suffix.lower() in {".db", ".sqlite", ".sqlite3"}:
            findings.append(f"Veritabanı dosyası repo dışında kalmalı: {rel_str}")
            continue

        scanned += 1
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue

        for label, pattern in SECRET_PATTERNS:
            if pattern.search(text):
                findings.append(f"Olası gizli anahtar ({label}) tespit edildi -> {rel_str}")

    return scanned, findings


def main(argv: list[str] | None = None) -> int:
    root = Path(argv[0]).resolve() if argv else Path(__file__).resolve().parent.parent
    scanned, findings = scan_repository(root)
    if findings:
        print("GÜVENLİK UYARISI: Aşağıdaki sorunlar giderilmeden GitHub'a push yapmayın:")
        for item in findings:
            print(f"  - {item}")
        return 1

    print(f"OK: Taranan {scanned} dosyada gizli anahtar sızıntısı bulunamadı.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
