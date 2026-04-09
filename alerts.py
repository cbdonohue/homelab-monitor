"""
alerts.py — Telegram alert delivery for homelab-monitor.

Sends a message to a Telegram chat via the Bot API when a service changes state.
Only fires on state *changes* (down→up or up→down) to avoid spam.
"""

import json
import logging
import urllib.request
import urllib.error
from typing import Optional

logger = logging.getLogger(__name__)


class TelegramAlerter:
    """Send Telegram messages via the Bot API (no third-party dependencies)."""

    API_BASE = "https://api.telegram.org/bot{token}/sendMessage"

    def __init__(self, token: str, chat_id: str, timeout: int = 10):
        self.token = token
        self.chat_id = str(chat_id)
        self.timeout = timeout
        self._url = self.API_BASE.format(token=token)

    def send(self, text: str, parse_mode: str = "HTML") -> bool:
        """Post a message. Returns True on success."""
        payload = json.dumps(
            {
                "chat_id": self.chat_id,
                "text": text,
                "parse_mode": parse_mode,
                "disable_web_page_preview": True,
            }
        ).encode()
        req = urllib.request.Request(
            self._url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read())
                if not body.get("ok"):
                    logger.error("Telegram API error: %s", body)
                    return False
                return True
        except urllib.error.URLError as exc:
            logger.error("Telegram send failed: %s", exc)
            return False
        except Exception as exc:
            logger.error("Telegram unexpected error: %s", exc)
            return False

    # ------------------------------------------------------------------
    # Convenience helpers
    # ------------------------------------------------------------------

    def alert_down(self, service_name: str, check_type: str, detail: str) -> bool:
        emoji = _emoji_for_type(check_type)
        text = (
            f"🔴 <b>DOWN</b> — {emoji} <b>{service_name}</b>\n"
            f"<code>{detail}</code>"
        )
        logger.info("Sending DOWN alert for %s", service_name)
        return self.send(text)

    def alert_up(self, service_name: str, check_type: str, detail: str) -> bool:
        emoji = _emoji_for_type(check_type)
        text = (
            f"✅ <b>RECOVERED</b> — {emoji} <b>{service_name}</b>\n"
            f"<code>{detail}</code>"
        )
        logger.info("Sending RECOVERY alert for %s", service_name)
        return self.send(text)

    def alert_warning(self, service_name: str, check_type: str, detail: str) -> bool:
        """SSL expiry and other soft warnings."""
        emoji = _emoji_for_type(check_type)
        text = (
            f"⚠️ <b>WARNING</b> — {emoji} <b>{service_name}</b>\n"
            f"<code>{detail}</code>"
        )
        logger.info("Sending WARNING alert for %s", service_name)
        return self.send(text)

    def send_summary(self, results: list[dict]) -> bool:
        """Send a brief status summary (useful for scheduled reports)."""
        total = len(results)
        ok_count = sum(1 for r in results if r.get("ok"))
        down_count = total - ok_count

        if down_count == 0:
            header = f"📊 <b>Status Report</b> — All {total} services OK ✅"
        else:
            header = f"📊 <b>Status Report</b> — {down_count}/{total} services DOWN 🔴"

        lines = [header, ""]
        for r in results:
            icon = "✅" if r.get("ok") else "🔴"
            lines.append(f"{icon} <b>{r['name']}</b> — {r['detail']}")

        return self.send("\n".join(lines))


def _emoji_for_type(check_type: str) -> str:
    return {
        "http": "🌐",
        "https": "🌐",
        "port": "🔌",
        "ssl": "🔒",
        "ping": "📡",
        "docker": "🐳",
    }.get(check_type.lower(), "🔧")


def build_alerter(config: dict) -> Optional[TelegramAlerter]:
    """Create a TelegramAlerter from the top-level config dict, or None if not configured."""
    tg = config.get("telegram", {})
    token = tg.get("token", "")
    chat_id = tg.get("chat_id", "")
    if not token or not chat_id:
        logger.warning("Telegram not configured — alerts disabled")
        return None
    return TelegramAlerter(token=token, chat_id=chat_id)
