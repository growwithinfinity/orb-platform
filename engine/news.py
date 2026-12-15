"""News monitor: free RSS headlines per stock, tagged by what usually moves a price."""
from __future__ import annotations

import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

TAGS = {
    "results": ("result", "earnings", "profit", "q1", "q2", "q3", "q4", "revenue", "guidance"),
    "deal": ("acquire", "acquisition", "merger", "stake", "buyout", "takeover", "order win", "bags order", "contract"),
    "rating": ("upgrade", "downgrade", "target price", "brokerage", "buy rating", "sell rating"),
    "risk": ("sebi", "probe", "fraud", "raid", "penalty", "default", "banned", "investigation", "lawsuit"),
    "corporate": ("dividend", "bonus", "split", "buyback", "rights issue", "ipo", "fund raise"),
}
GOOD = ("surge", "jumps", "rallies", "beats", "record high", "upgrade", "wins", "gains")
BAD = ("falls", "slumps", "plunges", "misses", "downgrade", "probe", "fraud", "penalty", "cuts")


def tag(title: str) -> list[str]:
    t = title.lower()
    return [k for k, words in TAGS.items() if any(re.search(r"\b" + re.escape(w), t) for w in words)]


def tone(title: str) -> str:
    t = title.lower()
    g, b = sum(w in t for w in GOOD), sum(w in t for w in BAD)
    return "positive" if g > b else "negative" if b > g else "neutral"


def parse_rss(xml_text: str, now: datetime | None = None, hours: int = 24) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    items = []
    for it in ET.fromstring(xml_text).iter("item"):
        title = (it.findtext("title") or "").strip()
        try:
            when = parsedate_to_datetime(it.findtext("pubDate") or "")
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        if title and now - when <= timedelta(hours=hours):
            items.append({"title": title, "link": it.findtext("link") or "", "time": when.isoformat(),
                          "source": (it.findtext("source") or "").strip(), "tags": tag(title), "tone": tone(title)})
    return sorted(items, key=lambda x: x["time"], reverse=True)


# Search names for the scanner universe (the ticker alone gives off-topic results).
NAMES = {"RELIANCE": "Reliance Industries", "TCS": "Tata Consultancy", "HDFCBANK": "HDFC Bank", "ICICIBANK": "ICICI Bank",
         "INFY": "Infosys", "SBIN": "State Bank of India", "BHARTIARTL": "Bharti Airtel", "ITC": "ITC", "LT": "Larsen & Toubro",
         "KOTAKBANK": "Kotak Mahindra Bank", "AXISBANK": "Axis Bank", "HINDUNILVR": "Hindustan Unilever", "BAJFINANCE": "Bajaj Finance",
         "MARUTI": "Maruti Suzuki", "SUNPHARMA": "Sun Pharma", "TITAN": "Titan Company", "ASIANPAINT": "Asian Paints",
         "ULTRACEMCO": "UltraTech Cement", "NTPC": "NTPC", "POWERGRID": "Power Grid", "ONGC": "ONGC", "TATAMOTORS": "Tata Motors",
         "TATASTEEL": "Tata Steel", "JSWSTEEL": "JSW Steel", "ADANIENT": "Adani Enterprises", "ADANIPORTS": "Adani Ports",
         "COALINDIA": "Coal India", "WIPRO": "Wipro", "HCLTECH": "HCL Technologies", "TECHM": "Tech Mahindra", "M&M": "Mahindra & Mahindra",
         "BAJAJFINSV": "Bajaj Finserv", "NESTLEIND": "Nestle India", "DRREDDY": "Dr Reddy's", "CIPLA": "Cipla", "GRASIM": "Grasim",
         "HINDALCO": "Hindalco", "EICHERMOT": "Eicher Motors", "HEROMOTOCO": "Hero MotoCorp", "BPCL": "BPCL", "IOC": "Indian Oil",
         "DLF": "DLF", "PNB": "Punjab National Bank", "BANKBARODA": "Bank of Baroda", "CANBK": "Canara Bank", "HAL": "Hindustan Aeronautics",
         "BEL": "Bharat Electronics", "TRENT": "Trent", "INDUSINDBK": "IndusInd Bank", "VEDL": "Vedanta", "SAIL": "SAIL Steel Authority",
         "NMDC": "NMDC", "GAIL": "GAIL", "IRCTC": "IRCTC", "ZOMATO": "Zomato", "DIVISLAB": "Divi's Laboratories",
         "APOLLOHOSP": "Apollo Hospitals", "SBILIFE": "SBI Life Insurance"}


ALIASES = {"SBIN": ["sbi"], "TCS": ["tcs"], "RELIANCE": ["ril"], "TATAMOTORS": ["tata motors"], "LT": ["l&t"], "M&M": ["m&m"],
           "HINDUNILVR": ["hul"], "IOC": ["iocl"], "ZOMATO": ["eternal"]}
FOREIGN = ("tse:", "nasdaq", "nyse", "asx:", "lse:", "xspy", " etf", "okx", "(xnys", "stock price, news, quote")


def relevant(name: str, title: str) -> bool:
    t = title.lower()
    if any(f in t for f in FOREIGN):
        return False
    phrase = NAMES.get(name, name).lower()
    return phrase in t or any(re.search(r"\b" + re.escape(a) + r"\b", t) for a in ALIASES.get(name, [name.lower()]))


def fetch_symbol(sym: str, hours: int = 24) -> list[dict]:
    name = sym.replace(".NS", "")
    q = urllib.parse.quote(f'"{NAMES.get(name, name)}" India share when:{max(1, hours // 24)}d')
    url = f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; trading-platform)"})
    with urllib.request.urlopen(req, timeout=15) as r:
        items = parse_rss(r.read().decode("utf-8", "replace"), hours=hours)
    return [i for i in items if relevant(name, i["title"])]


def monitor(symbols: list[str], hours: int = 24, per_symbol: int = 6) -> dict:
    out, errors = {}, {}
    for s in symbols:
        try:
            out[s.replace(".NS", "")] = fetch_symbol(s, hours)[:per_symbol]
        except Exception as e:  # one bad feed must not break the rest
            errors[s] = str(e)
    return {"hours": hours, "news": out, "errors": errors,
            "note": "Headlines come from free Google News RSS. Tags and tone are simple keyword matches, not analysis."}
