"""Runs the PAPER autopilot once, in the cloud (GitHub Actions) or anywhere else. Never places orders.

Secrets come from environment variables: UPSTOX_TOKEN, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID.
State (paper history) is kept in the folder  cloud_state/  and committed back by the workflow.
"""
import os
import sys
from datetime import datetime, timedelta

os.environ.setdefault("ORB_DATA_DIR", "cloud_state")

from engine import alerts, autopilot, band, daily, follow, lab, monthly, option45, prices, race, stockbot, storage   # noqa: E402


def main() -> int:
    notifier = alerts.Notifier()
    if not notifier.channels():
        print("WARNING: no Telegram/ntfy secrets set, alerts will only be printed.")
    out = []
    lab_state = storage.load("lab.json", {})
    st = autopilot.load()
    ran = lab_state.get("index", {}).get("ran_at")
    stale = (not ran) or lab_state["index"].get("version") != lab.LAB_VERSION or \
        datetime.fromisoformat(ran).replace(tzinfo=None) < datetime.now() - timedelta(days=30)
    if not st["strategies"] or stale:                       # first run, then re-check the research monthly
        res = lab.index_lab({"NIFTY": daily.index_daily("^NSEI"), "BANKNIFTY": daily.index_daily("^NSEBANK")})
        res["ran_at"] = datetime.now().isoformat(timespec="seconds")
        lab_state["index"] = res; storage.save("lab.json", lab_state)
        passed = {(r["market"], r["strategy"]) for r in res["rows"] if r["passed"]}
        for s in st["strategies"]:
            if (s["market"], s["strategy"]) not in passed:
                out.append(f"Strategy Lab re-check: {s['market']} {s['strategy']} does NOT pass the stricter luck test "
                           f"(it may just be luck). It stays on PAPER trading as a live experiment only. Do not use real money on it.")
        autopilot.enroll(res["rows"], daily.index_daily)
        print(f"Lab: {res['passed']} of {res['tested']} passed.")
    st = autopilot.run(daily.index_daily)
    out += st.pop("alerts_to_send", [])
    today = datetime.now(autopilot.IST)
    try:                                                    # a race problem must never stop the autopilot
        race.start(race.fetch); rv = race.run(race.fetch)
        print(race.summary(rv), rv.get("note", ""))
        print("Price check:", rv["price_check"]["text"], rv["price_check"]["errors"] or "")
        if rv.get("note"):
            out.append("Fake-money race: " + rv["note"])
        if today.weekday() == 4 and st.get("last_summary") != str(today.date()):
            out.append(race.summary(rv))
    except Exception as e:
        print("Race skipped today:", e)
    try:                                                    # 20-day breakout, buy only, fake money
        fv = follow.view(); out += follow.news(fv)
        print("20-day breakout test:", fv["say"])
    except Exception as e:
        print("20-day breakout test skipped today:", e)
    try:                                                    # volume breakout on stocks, fake money: one line on Fridays only
        vv = follow.volume_view()
        print("Volume breakout test:", vv["stocks"], "stocks.", vv["say"])
        if today.weekday() == 4 and st.get("last_summary") != str(today.date()):
            out.append(f"FAKE-MONEY volume breakout test: {vv['say']} Running now: {vv['running']}. Profit so far Rs {vv['profit']:,.0f}.")
    except Exception as e:
        print("Volume breakout test skipped today:", e)
    try:                                                    # Stock Bot: strong stocks at a one-year high, fake money
        bv, msgs = stockbot.run(); out += msgs
        line = f"Stock Bot: fake money {bv['pct']:+.2f}% after {bv['days']} days, {len(bv['open'])} stocks held, next buys: {', '.join(bv['queue']) or 'none'}."
        print(line, bv["stocks"], "stocks read.", bv["note"])
        if today.weekday() == 4 and st.get("last_summary") != str(today.date()):
            out.append("FAKE-MONEY " + line)
    except Exception as e:
        print("Stock Bot skipped today:", e)
    try:                                                    # Turn of the month and Top 10, fake money
        mv, msgs = monthly.run(stockbot.SHARED["p"], stockbot.SHARED["s"]); out += msgs
        print(f"Turn of the month: {mv['turn']['pct']:+.2f}% after {mv['turn']['days']} days, holding: {mv['turn']['holding']}. Top 10: {mv['top']['pct']:+.2f}%, holds {len(mv['top']['open'])}. {mv['dates']}")
    except Exception as e:
        print("Monthly ideas skipped today:", e)
    try:                                                    # Trend Band on 15-minute candles, fake money
        nv, msgs = band.run(); out += msgs
        print("Trend Band:", {k: nv.get(k) for k in ("start", "last", "days", "pct", "finished", "open")})
    except Exception as e:
        print("Trend Band skipped today:", e)
    try:                                                    # 45-day Nifty strangle on NSE closing prices, fake money
        got = prices.grab(["^NSEI", "^INDIAVIX"], period="6mo", auto_adjust=False)
        for d in got.values():
            d.index = d.index.tz_localize(None).normalize()
        ov, msgs = option45.run(*(autopilot.completed(got[k])["close"] for k in ("^NSEI", "^INDIAVIX"))); out += msgs
        print("45-day strangle: read up to", ov["last"], "open:", bool(ov["open"]), "finished:", ov["finished"], "rupees:", ov["rs"])
    except Exception as e:
        print("45-day strangle skipped today:", e)
    if today.weekday() == 4 and st.get("last_summary") != str(today.date()):         # Friday heartbeat so you know it is alive
        for s in st["strategies"]:
            out.append(f"Weekly paper summary: {s['market']} {s['strategy']} {s.get('return_pct', 0)}% vs just holding "
                       f"{s.get('bh_return_pct', 0)}% over {s.get('days_followed', 0)} days. Decision now: {s['view']['action']}.")
        st["last_summary"] = str(today.date()); storage.save(autopilot.FILE, {k: v for k, v in st.items() if k != "alerts_to_send"})
    for msg in out:
        print("ALERT:", msg)
        notifier.send(msg)
    print("Done.", len(st["strategies"]), "strategy(ies) followed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
