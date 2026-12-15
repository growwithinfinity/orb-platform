"""Alerts. Always logged in-app. Also sent to Telegram and/or ntfy if you set env vars:
   TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID   and/or   NTFY_TOPIC
(Delivery to those services is untested here - use /api/alerts/test to check yours.)"""
from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime


class Notifier:
    def __init__(self):
        self.history: list[dict] = []

    def channels(self) -> list[str]:
        ch = []
        if os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID"):
            ch.append("telegram")
        if os.getenv("NTFY_TOPIC"):
            ch.append("ntfy")
        return ch

    def send(self, text: str) -> dict:
        rec = {"at": datetime.now().isoformat(timespec="seconds"), "text": text, "sent_to": [], "errors": []}
        try:
            if "telegram" in self.channels():
                url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage"
                data = json.dumps({"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text}).encode()
                urllib.request.urlopen(urllib.request.Request(url, data, {"Content-Type": "application/json"}), timeout=8)
                rec["sent_to"].append("telegram")
        except Exception as e:  # never let an alert failure break trading logic
            rec["errors"].append(f"telegram: {e}")
        try:
            if "ntfy" in self.channels():
                urllib.request.urlopen(urllib.request.Request(
                    "https://ntfy.sh/" + os.environ["NTFY_TOPIC"], text.encode("utf-8")), timeout=8)
                rec["sent_to"].append("ntfy")
        except Exception as e:
            rec["errors"].append(f"ntfy: {e}")
        self.history.append(rec)
        del self.history[:-100]
        return rec
