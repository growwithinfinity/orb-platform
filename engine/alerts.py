"""Alerts. Always logged in-app. Also sent to Telegram and/or ntfy if you set env vars:
   TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID   and/or   NTFY_TOPIC
(Delivery to those services is untested here - use /api/alerts/test to check yours.)"""
from __future__ import annotations

import json
import os
import re
import secrets
import urllib.request
from datetime import datetime

from engine import storage

TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def get_topic() -> str:
    return storage.load("alerts.json", {}).get("ntfy_topic") or os.getenv("NTFY_TOPIC", "")


def _tg() -> tuple[str, str]:
    s = storage.load("alerts.json", {})
    return (s.get("tg_token") or os.getenv("TELEGRAM_BOT_TOKEN", ""), str(s.get("tg_chat") or os.getenv("TELEGRAM_CHAT_ID", "")))


def telegram_connect(token: str) -> dict:
    """Find the chat that messaged the bot, save token + chat id, and send a hello. Token never leaves this PC except to Telegram."""
    token = token.strip()
    if not re.match(r"^\d{6,12}:[A-Za-z0-9_-]{30,50}$", token):
        raise ValueError("That does not look like a bot token (it looks like 123456789:AAH...). Copy it from BotFather.")
    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getUpdates", timeout=15) as r:
        res = json.loads(r.read())
    chat = None
    for u in reversed(res.get("result", [])):
        m = u.get("message") or u.get("channel_post") or {}
        if m.get("chat", {}).get("id"):
            chat = m["chat"]["id"]; break
    if chat is None:
        raise ValueError("No message found. Open your bot in Telegram, press START (or send 'hi'), then press Connect again.")
    s = storage.load("alerts.json", {}); s.update(tg_token=token, tg_chat=str(chat)); storage.save("alerts.json", s)
    return {"chat_id": str(chat)}


def set_topic(topic: str | None = None) -> str:
    """Save a phone-alert topic. No topic given = make a long random one (the topic name is the only 'password')."""
    topic = topic or ("orb-" + secrets.token_hex(8))
    if not TOPIC_RE.match(topic):
        raise ValueError("Topic must be 8-64 letters, numbers, - or _")
    s = storage.load("alerts.json", {}); s["ntfy_topic"] = topic; storage.save("alerts.json", s)
    return topic


class Notifier:
    def __init__(self):
        self.history: list[dict] = []

    def channels(self) -> list[str]:
        ch = []
        if all(_tg()):
            ch.append("telegram")
        if get_topic():
            ch.append("ntfy")
        return ch

    def send(self, text: str) -> dict:
        rec = {"at": datetime.now().isoformat(timespec="seconds"), "text": text, "sent_to": [], "errors": []}
        try:
            if "telegram" in self.channels():
                tok, chat = _tg()
                url = f"https://api.telegram.org/bot{tok}/sendMessage"
                data = json.dumps({"chat_id": chat, "text": text}).encode()
                urllib.request.urlopen(urllib.request.Request(url, data, {"Content-Type": "application/json"}), timeout=8)
                rec["sent_to"].append("telegram")
        except Exception as e:  # never let an alert failure break trading logic
            rec["errors"].append(f"telegram: {e}")
        try:
            if "ntfy" in self.channels():
                urllib.request.urlopen(urllib.request.Request(
                    "https://ntfy.sh/" + get_topic(), text.encode("utf-8"), {"Title": "ORB Platform", "Priority": "high", "Tags": "chart_with_upwards_trend"}), timeout=8)
                rec["sent_to"].append("ntfy")
        except Exception as e:
            rec["errors"].append(f"ntfy: {e}")
        self.history.append(rec)
        del self.history[:-100]
        return rec
