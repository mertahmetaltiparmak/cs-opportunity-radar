"""RFC 5545 .ics calendar generator and one-click Google Calendar link builder."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from urllib.parse import urlencode

from radar.config import now_istanbul
from radar.models import url_hash


def _escape_ics_text(value: str) -> str:
    return (
        (value or "")
        .replace("\\", "\\\\")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace(";", "\\;")
        .replace(",", "\\,")
    )


def _fold_ics_line(line: str) -> str:
    """Fold long lines to 75 octets per RFC 5545 Section 3.1."""
    encoded = line.encode("utf-8")
    if len(encoded) <= 75:
        return line
    chunks: list[str] = []
    current = ""
    for ch in line:
        candidate = current + ch
        limit = 75 if not chunks else 74
        if len(candidate.encode("utf-8")) > limit:
            chunks.append(current if not chunks else f" {current}")
            current = ch
        else:
            current = candidate
    if current:
        chunks.append(current if not chunks else f" {current}")
    return "\r\n".join(chunks)


def _pick_target_date(opp: dict[str, Any]) -> date | None:
    raw = opp.get("deadline") or opp.get("event_date")
    if not raw:
        return None
    try:
        return date.fromisoformat(str(raw))
    except ValueError:
        return None


def generate_ics_for_opportunities(opportunities: list[dict[str, Any]]) -> str:
    """Generate a valid RFC 5545 VCALENDAR string for one or more opportunities."""
    dtstamp = now_istanbul().strftime("%Y%m%dT%H%M%SZ")
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//CS Opportunity Radar//TR//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:CS Fırsat Radarı",
    ]

    for opp in opportunities:
        target_date = _pick_target_date(opp)
        if not target_date:
            continue

        start_str = target_date.strftime("%Y%m%d")
        end_str = (target_date + timedelta(days=1)).strftime("%Y%m%d")
        prefix = "[Son Başvuru] " if opp.get("deadline") else "[Etkinlik] "
        summary = f"{prefix}{opp.get('title', 'Fırsat')}"

        desc_parts = [
            f"Organizatör: {opp.get('organizer', 'Belirtilmedi')}",
            f"Kategori: {opp.get('category', '')}",
            f"Konum: {opp.get('location_type', 'online')}"
            + (f" ({opp['city']})" if opp.get("city") else ""),
        ]
        if opp.get("prize_or_benefit"):
            desc_parts.append(f"Ödül / Fayda: {opp['prize_or_benefit']}")
        if opp.get("tech_tags"):
            desc_parts.append(f"Etiketler: {', '.join(opp['tech_tags'])}")
        desc_parts.append(f"Özet: {opp.get('summary', '')}")
        desc_parts.append(f"Başvuru Linki: {opp.get('primary_url', '')}")

        uid = f"{url_hash(str(opp.get('primary_url', summary)))[:24]}@cs-opportunity-radar"
        location = opp.get("city") or (
            "Online" if opp.get("location_type") == "online" else opp.get("location_type", "Online")
        )

        event_lines = [
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{dtstamp}",
            f"DTSTART;VALUE=DATE:{start_str}",
            f"DTEND;VALUE=DATE:{end_str}",
            f"SUMMARY:{_escape_ics_text(summary)}",
            f"DESCRIPTION:{_escape_ics_text(chr(10).join(desc_parts))}",
            f"LOCATION:{_escape_ics_text(location)}",
            f"URL:{opp.get('primary_url', '')}",
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            "DESCRIPTION:Son başvuru için son 24 saat!",
            "TRIGGER:-P1D",
            "END:VALARM",
            "END:VEVENT",
        ]
        lines.extend(_fold_ics_line(line) for line in event_lines)

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def build_google_calendar_url(opp: dict[str, Any]) -> str:
    """Build a direct Google Calendar template link for one-click scheduling."""
    target_date = _pick_target_date(opp)
    if not target_date:
        return ""
    start_str = target_date.strftime("%Y%m%d")
    end_str = (target_date + timedelta(days=1)).strftime("%Y%m%d")
    prefix = "[Son Başvuru] " if opp.get("deadline") else "[Etkinlik] "
    details = (
        f"Organizatör: {opp.get('organizer', '')}\n"
        f"Özet: {opp.get('summary', '')}\n"
        f"Başvuru: {opp.get('primary_url', '')}"
    )
    params = {
        "action": "TEMPLATE",
        "text": f"{prefix}{opp.get('title', '')}",
        "dates": f"{start_str}/{end_str}",
        "details": details,
        "location": opp.get("city") or opp.get("location_type", "Online"),
    }
    return f"https://calendar.google.com/calendar/render?{urlencode(params)}"
