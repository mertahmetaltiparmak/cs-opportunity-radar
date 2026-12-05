"""Stage 5 Notification Service: Telegram Bot alerts for new CS opportunities."""

from __future__ import annotations

import html
import json
from urllib.request import Request, urlopen

from radar.models import Opportunity

_CATEGORY_LABELS = {
    "hackathon": "Hackathon",
    "competition": "Yarışma",
    "bootcamp_training": "Bootcamp & Eğitim",
    "internship_program": "Staj Programı",
    "fellowship_workshop": "Atölye & Fellowship",
}


class TelegramNotifier:
    """Send rich HTML notifications to a Telegram chat when new opportunities arrive."""

    def __init__(self, bot_token: str = "", chat_id: str = "", timeout: int = 15) -> None:
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.timeout = timeout

    @property
    def enabled(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    @staticmethod
    def format_message(opp: Opportunity) -> str:
        cat_label = _CATEGORY_LABELS.get(opp.category, opp.category)
        deadline_str = opp.deadline or "Belirtilmedi"
        loc_str = opp.location_type.upper() + (f" ({opp.city})" if opp.city else "")
        tags_str = " ".join(f"#{tag.replace(' ', '_')}" for tag in opp.tech_tags[:5])

        lines = [
            f"🚀 <b>Yeni {html.escape(cat_label)} Fırsatı</b>",
            f"<b>{html.escape(opp.title)}</b>",
            f"🏛️ <b>Organizatör:</b> {html.escape(opp.organizer)}",
            f"⏳ <b>Son Başvuru:</b> {html.escape(deadline_str)}",
            f"📍 <b>Konum:</b> {html.escape(loc_str)}",
        ]
        if opp.prize_or_benefit:
            lines.append(f"🏆 <b>Ödül / Fayda:</b> {html.escape(opp.prize_or_benefit)}")
        lines.append(f"\n{html.escape(opp.summary)}")
        if tags_str:
            lines.append(f"\n<code>{html.escape(tags_str)}</code>")
        lines.append(f"\n🔗 <a href=\"{html.escape(opp.primary_url, quote=True)}\">Başvuru Sayfasına Git</a>")
        return "\n".join(lines)

    def send(self, opp: Opportunity) -> bool:
        if not self.enabled:
            return False

        endpoint = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": self.format_message(opp),
            "parse_mode": "HTML",
            "disable_web_page_preview": False,
        }
        req = Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(req, timeout=self.timeout) as resp:
                return 200 <= resp.status < 300
        except Exception:
            return False
