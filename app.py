"""Web server:  uvicorn app:app --reload   ->  http://127.0.0.1:8000"""
from __future__ import annotations

import re
import hashlib
import os
from pathlib import Path

import pandas as pd
from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles

from engine import data as D
from engine import analysis, autopilot, band, budget, daily, follow, guard, journal, keep, lab, login, monthly, option45, orderblock, orderflow, news, options_lab, orbscan, race, ready, scanner, setup_lab, stockbot, storage, store, tools, upstox, watchlist, world
from engine import alerts as alerts_mod
from engine.alerts import Notifier
from engine.backtest import run_backtest
from engine.paper import Session
from engine.pine import to_pine
from engine.risk import RiskConfig
from engine.stats import trade_stats
from engine.strategy import ORBConfig
from engine.timemachine import day_replay, trades_monte_carlo

keep.start()                 # free server only: bring saved files back before anything reads them
app = FastAPI(title="ORB Trading Platform")
STATIC = Path(__file__).parent / "static"


# ---------------- login (only on a hosted copy, or when ORB_PASSWORD is set) ----------------
@app.middleware("http")
async def _door(request: Request, call_next):
    path = request.url.path
    if login.needed() and path not in ("/login", "/healthz"):
        if not login.valid(request.cookies.get(login.COOKIE)):
            if path.startswith(("/api/", "/static/")):
                return JSONResponse({"detail": "Please log in again."}, 401)
            return RedirectResponse("/login", 303)
    r = await call_next(request)
    if path.startswith("/api/data/") and request.method == "POST":
        await run_in_threadpool(_keep_chart)
    if login.needed():
        r.headers.update({"X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin"})
        if not path.startswith("/static/"):
            r.headers["Cache-Control"] = "no-store"
    if path.startswith("/static/"):
        r.headers["Cache-Control"] = "no-cache"              # always ask the server if the file changed
    return r


def _login_page(msg: str = "", code: int = 200):
    html = (STATIC / "login.html").read_text(encoding="utf-8")
    return HTMLResponse(html.replace("<!--MSG-->", f'<p class="bad" role="alert">{msg}</p>' if msg else ""), code)


@app.on_event("shutdown")
def _save_all():
    keep.stop()


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/login")
def login_page(request: Request):
    if not login.needed() or login.valid(request.cookies.get(login.COOKIE)):
        return RedirectResponse("/", 303)
    if not login.ready():
        return _login_page(f"No password is set yet. In your hosting settings, set ORB_PASSWORD to {login.MIN_LEN} characters or more.", 503)
    return _login_page()


@app.post("/login")
def login_send(password: str = Form("", max_length=200)):
    if not login.needed():
        return RedirectResponse("/", 303)
    got = login.attempt(password)
    if got == "wait":
        return _login_page("Too many wrong tries. Wait 15 minutes, then try again.", 429)
    if got == "wrong":
        return _login_page("Wrong password. Try again.", 401)
    r = RedirectResponse("/", 303)
    r.set_cookie(login.COOKIE, login.make_cookie(), max_age=login.DAYS * 86400, httponly=True, samesite="strict", secure=login.hosted())
    return r


@app.post("/logout")
def logout():
    r = RedirectResponse("/login", 303)
    r.delete_cookie(login.COOKIE)
    return r


@app.get("/api/me")
def me():
    return {"login": login.needed(), "save_error": bool(keep.STATUS["error"])}


@app.on_event("startup")
def _auto_thread():
    """While the dashboard is open, check once after each market close (paper only)."""
    import threading, time as _t
    from datetime import datetime
    if os.getenv("ORB_NO_BG"):
        return

    def loop():
        while True:
            try:
                now = datetime.now(autopilot.IST)
                st = autopilot.load()
                done = str(st.get("last_run", ""))[:10] == str(now.date())
                if st["strategies"] and now.weekday() < 5 and (now.hour, now.minute) >= (15, 45) and not done:
                    autopilot.run(_fetch_daily)          # quiet update; alerts come from the cloud runner or "Check now"
                rc = race.load()
                if rc["racers"] and now.weekday() < 5 and (now.hour, now.minute) >= (15, 45) and str(rc.get("last_run", ""))[:10] != str(now.date()):
                    race.run(race.fetch)
            except Exception:
                pass
            _t.sleep(900)
    threading.Thread(target=loop, daemon=True).start()

    def flow():                                              # save GEX and the order book every 5 minutes, to test them later
        while True:
            now = datetime.now(autopilot.IST)
            if now.weekday() < 5 and (9, 20) <= (now.hour, now.minute) < (15, 30) and upstox.token():
                for m in orderflow.INDEX:
                    try:
                        orderflow.live(m)
                    except Exception:
                        pass
            _t.sleep(300)
    threading.Thread(target=flow, daemon=True).start()
STATE: dict = {"df": None, "source": None, "paper": None, "last_bt": None, "replay_queue": []}
NOTIFIER = Notifier()


CHART = {"df": None}            # the chart that is already saved (hosted copy only)


def _keep_chart() -> None:
    """Free server: remember the loaded chart, so it is still there after a sleep."""
    df = STATE["df"]
    if not keep.STATUS["on"] or df is None or df is CHART["df"]:
        return
    p = storage.path("loaded_chart.csv")
    p.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(p, float_format="%.2f")
    storage.save("loaded_chart.json", {"source": STATE["source"]})
    CHART["df"] = df


def _bring_chart() -> None:
    p = storage.path("loaded_chart.csv")
    if not keep.STATUS["on"] or not p.exists():
        return
    try:
        df = pd.read_csv(p, index_col=0)
        df.index = pd.to_datetime(df.index, utc=True).tz_convert(D.TZ)
        STATE["df"], STATE["source"], CHART["df"] = df, storage.load("loaded_chart.json", {}).get("source") or "saved chart", df
    except Exception:
        pass                    # a broken chart file must never stop the site


_bring_chart()


def _need_data() -> pd.DataFrame:
    if STATE["df"] is None:
        raise HTTPException(400, "Load data first (synthetic, CSV upload or Yahoo).")
    return STATE["df"]


def _data_info() -> dict:
    df = STATE["df"]
    if df is None:
        return {"loaded": False}
    return {"loaded": True, "source": STATE["source"], "bars": len(df),
            "days": int(df.index.normalize().nunique()), "bar_minutes": D.bar_minutes(df),
            "from": df.index[0].isoformat(), "to": df.index[-1].isoformat(),
            "synthetic": STATE["source"].startswith("synthetic")}


def _version() -> str:
    """Changes when any page file changes, so a browser never mixes a new page with old saved code."""
    h = hashlib.sha256()
    for f in sorted(STATIC.glob("*.*")):
        if f.suffix in (".js", ".css", ".json"):
            h.update(f.read_bytes())
    return h.hexdigest()[:10]


@app.get("/")
def index():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    html = re.sub(r'(/static/[\w.-]+\.(?:js|css))"', rf'\1?v={_version()}"', html)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ---------------- data ----------------
@app.get("/api/data")
def data_info():
    return _data_info()


@app.post("/api/data/synthetic")
def data_synthetic(body: dict = Body(default={})):
    days = int(body.get("days", 250))
    if not 20 <= days <= 2000:
        raise HTTPException(400, "days must be 20-2000")
    STATE["df"], STATE["source"] = D.synthetic(days=days), f"synthetic ({days} days, NOT real data)"
    return _data_info()


@app.post("/api/data/upload")
async def data_upload(file: UploadFile = File(...)):
    try:
        STATE["df"] = D.load_csv(await file.read())
    except Exception as e:
        raise HTTPException(400, f"Bad CSV: {e}")
    STATE["source"] = f"csv: {file.filename}"
    return _data_info()


@app.post("/api/data/yahoo")
def data_yahoo(body: dict = Body(default={})):
    try:
        STATE["df"] = D.fetch_yahoo(body.get("symbol", "^NSEI"), body.get("interval", "15m"), int(body.get("days", 55)))
    except Exception as e:
        raise HTTPException(502, f"Yahoo fetch failed: {e}")
    STATE["source"] = f"yahoo: {body.get('symbol', '^NSEI')}"
    return _data_info()


@app.get("/api/upstox/status")
def upstox_status():
    return upstox.status()


@app.post("/api/upstox/token")
def upstox_token(body: dict = Body(default={})):
    t = str(body.get("token", "")).strip()
    if len(t) < 40 or " " in t:
        raise HTTPException(400, "That does not look like a token. Copy the whole token from Upstox.")
    upstox.save_token(t)
    return upstox.status()


@app.post("/api/data/upstox")
def data_upstox(body: dict = Body(default={})):
    sym, iv = body.get("symbol", "^NSEI"), body.get("interval", "15m")
    try:
        df = upstox.fetch_candles(sym, iv, int(body.get("days", 900)))
    except Exception as e:
        raise HTTPException(502, f"Upstox fetch failed: {e}")
    if iv != "1d":
        df = df.between_time("09:15", "15:29")
    STATE["df"] = df[["open", "high", "low", "close"]]
    STATE["source"] = f"upstox: {sym}"
    return _data_info()


@app.get("/api/upstox/depth/{symbol}")
def upstox_depth(symbol: str):
    try:
        q = upstox.quote_depth(upstox.instrument_key(symbol))
    except Exception as e:
        raise HTTPException(502, str(e))
    return {"symbol": symbol, "ohlc": q.get("ohlc"), "depth": q.get("depth"),
            "ltp": q.get("last_price"), "volume": q.get("volume"),
            "total_buy": q.get("total_buy_quantity"), "total_sell": q.get("total_sell_quantity")}


def _index_daily(sym: str) -> pd.DataFrame:
    return daily.index_daily(sym)


@app.post("/api/lab/run")
def lab_run(body: dict = Body(default={})):
    which = body.get("which", "index")
    try:
        if which == "index":
            res = lab.index_lab({"NIFTY": _index_daily("^NSEI"), "BANKNIFTY": _index_daily("^NSEBANK")})
        elif which == "options":
            def done(res):
                res["ran_at"] = pd.Timestamp.now(tz="Asia/Kolkata").isoformat(timespec="seconds")
                saved = storage.load("lab.json", {}); saved["options"] = res; storage.save("lab.json", saved)
            return {"kind": "progress", **options_lab.run_in_background(lambda: _index_daily("^NSEI"), done)}
        elif which == "stock_families":
            raw = scanner.fetch_daily(scanner.UNIVERSE, 3800)
            res = lab.stock_families_lab(raw)
        else:
            raw = scanner.fetch_daily(scanner.UNIVERSE, 3800)
            res = lab.stock_momentum(pd.DataFrame({k: v["close"] for k, v in raw.items()}), int(body.get("top_n", 10)))
    except Exception as e:
        raise HTTPException(502, f"Lab run failed: {e}")
    res["ran_at"] = pd.Timestamp.now(tz="Asia/Kolkata").isoformat(timespec="seconds")
    saved = storage.load("lab.json", {}); saved[which] = res; storage.save("lab.json", saved)
    return res


def _fetch_daily(sym: str) -> pd.DataFrame:
    return _index_daily(sym)


@app.get("/api/ob/snapshot")
def ob_snapshot():
    try:
        return orderblock.snapshot()
    except Exception as e:
        raise HTTPException(502, f"Order block data failed: {e}. Is the Upstox token saved (Data & Strategy page)?")


def _auto_run_and_alert() -> dict:
    st = autopilot.run(_fetch_daily)
    for msg in st.pop("alerts_to_send", []):
        NOTIFIER.send(msg)
    return st


@app.get("/api/auto/state")
def auto_state():
    return autopilot.load()


@app.post("/api/auto/enroll")
def auto_enroll(body: dict = Body(default={})):
    rows = (storage.load("lab.json", {}).get("index") or {}).get("rows", [])
    if not any(r["passed"] for r in rows):
        raise HTTPException(400, "Run the Strategy Lab first. No strategy has passed yet, so there is nothing to follow.")
    try:
        autopilot.enroll(rows, _fetch_daily, body.get("capital"))
        return _auto_run_and_alert()
    except Exception as e:
        raise HTTPException(502, f"Autopilot failed: {e}")


@app.post("/api/auto/run")
def auto_run():
    try:
        return _auto_run_and_alert()
    except Exception as e:
        raise HTTPException(502, f"Autopilot failed: {e}")


@app.post("/api/auto/reset")
def auto_reset():
    return autopilot.reset()


@app.get("/api/follow")
def follow_view():
    try:
        return follow.view()
    except Exception as e:
        raise HTTPException(502, f"Could not get the daily prices: {e}")


@app.get("/api/follow/stocks")
def follow_stocks():
    try:
        return follow.volume_view()
    except Exception as e:
        raise HTTPException(502, f"Could not get the stock prices: {e}")


CLOUD = {"at": 0.0, "race": None}


def _cloud_file(name: str) -> dict | None:
    """A result file written by the daily run on GitHub (public, no keys). Looked up at most every 10 minutes."""
    import time
    at, data = CLOUD.get(name, (0.0, None))
    if time.time() - at > 600:
        try:
            import httpx
            r = httpx.get(f"https://raw.githubusercontent.com/growwithinfinity/orb-platform/main/cloud_state/{name}", timeout=10)
            r.raise_for_status()
            data = r.json()
        except Exception:
            pass
        CLOUD[name] = (time.time(), data)
    return data


@app.get("/api/bot")
def bot_state():
    """The one Stock Bot runs on GitHub every market day, so the website and both computers show the same trades."""
    if os.getenv("ORB_NO_CLOUD"):
        return stockbot.view({})
    v = stockbot.view(_cloud_file(stockbot.FILE) or {})
    return {**v, "mix": stockbot.mix(_cloud_file(stockbot.FILE) or {}, _cloud_file("race.json") or {})}


@app.get("/api/monthly")
def monthly_state():
    """Turn of the month, Top 10 and the three-part mix. They run on GitHub every market day."""
    off = os.getenv("ORB_NO_CLOUD")
    st = {} if off else _cloud_file(monthly.FILE) or {}
    return {**monthly.view(st), "strangle": option45.view({} if off else _cloud_file(option45.FILE) or {}), "mix": None if off else monthly.mix3(_cloud_file(stockbot.FILE) or {}, _cloud_file("race.json") or {}, st)}


@app.get("/api/band")
def band_state():
    """Trend Band: the fake-money result from the daily run."""
    return band.view({} if os.getenv("ORB_NO_CLOUD") else _cloud_file(band.FILE) or {})


@app.get("/api/band/now")
def band_now():
    """What the Trend Band rule says at the last finished 15-minute candle. Prices are asked from Yahoo at most every 2 minutes."""
    import time
    at, rows = CLOUD.get("band_now", (0.0, None))
    if time.time() - at > 120 or not rows:
        try:
            rows = band.now_state()
        except Exception as e:
            raise HTTPException(502, "No price came from Yahoo. Try again in a few minutes.") from e
        if not rows:
            raise HTTPException(502, "No price came from Yahoo. Try again in a few minutes.")
        CLOUD["band_now"] = (time.time(), rows)
    return {"rows": rows}


@app.get("/api/ready")
def ready_state():
    """Can we use real money yet? Reads the same daily result files."""
    if os.getenv("ORB_NO_CLOUD"):
        return ready.view({}, {}, {}, {})
    return ready.view(_cloud_file(stockbot.FILE) or {}, _cloud_file("race.json") or {}, _cloud_file(monthly.FILE) or {}, _cloud_file(band.FILE) or {})


def _cloud_race() -> dict | None:
    """The race that runs every market day on GitHub (public file, no keys). Looked up at most every 10 minutes."""
    import time
    if time.time() - CLOUD["at"] > 600:
        CLOUD["at"] = time.time()
        try:
            import httpx
            r = httpx.get("https://raw.githubusercontent.com/growwithinfinity/orb-platform/main/cloud_state/race.json", timeout=10)
            r.raise_for_status()
            CLOUD["race"] = race.view(r.json())
        except Exception:
            pass
    return CLOUD["race"]


@app.get("/api/race/state")
def race_state():
    mine = race.view(race.load())
    if not mine["racers"] and not os.getenv("ORB_NO_CLOUD"):
        c = _cloud_race()
        if c:
            return {**c, "cloud": True}
    return mine


@app.post("/api/race/start")
def race_start():
    try:
        return race.start(race.fetch)
    except Exception as e:
        raise HTTPException(502, f"Could not start the race: {e}")


@app.post("/api/race/run")
def race_run():
    try:
        return race.run(race.fetch)
    except Exception as e:
        raise HTTPException(502, f"Race check failed: {e}")


@app.get("/api/lab/options_progress")
def lab_options_progress():
    return {"kind": "progress", **options_lab.PROGRESS}


@app.get("/api/lab/last")
def lab_last():
    return storage.load("lab.json", {})


# ---------------- helpers ----------------
def _cfgs(body: dict):
    try:
        return ORBConfig.from_dict(body.get("config", {})), RiskConfig.from_dict(body.get("risk", {})), float(body.get("capital", 1_000_000))
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))


def _last_bt() -> dict:
    if STATE["last_bt"] is None:
        raise HTTPException(400, "Run a backtest first.")
    return STATE["last_bt"]


@app.post("/api/data/store/update")
def data_store_update(body: dict = Body(default={})):
    """Free: download latest ~55 days from Yahoo and MERGE into the saved history, then load it all."""
    try:
        new = D.fetch_yahoo(body.get("symbol", "^NSEI"), "15m", 55)
    except Exception as e:
        raise HTTPException(502, f"Yahoo fetch failed: {e}")
    before = store.load()
    both = store.merge(new)
    STATE["df"], STATE["source"] = both, "saved history (Yahoo, merged)"
    info = _data_info()
    info["added_bars"] = len(both) - (0 if before is None else len(before))
    return info


@app.post("/api/data/store/load")
def data_store_load():
    df = store.load()
    if df is None:
        raise HTTPException(400, "No saved history yet. Click 'Update saved history' first.")
    STATE["df"], STATE["source"] = df, "saved history (Yahoo, merged)"
    return _data_info()


# ---------------- backtest ----------------
@app.post("/api/backtest")
def backtest(body: dict = Body(default={})):
    df = _need_data()
    cfg, risk, capital = _cfgs(body)
    res = run_backtest(df, cfg, capital, risk)
    res["data"] = _data_info()
    res["stats"] = trade_stats(res["trades"])
    STATE["last_bt"] = {"trades": res["trades"], "capital": capital}
    return res


@app.post("/api/compare")
def compare(body: dict = Body(default={})):
    df = _need_data()
    cfg, risk, capital = _cfgs(body)
    return {"rows": analysis.compare(df, cfg, risk, capital),
            "warning": "Trying many variants on the same data makes the best one look better than it is. "
                       "Confirm any winner with the out-of-sample test."}


@app.post("/api/outofsample")
def outofsample(body: dict = Body(default={})):
    df = _need_data()
    cfg, risk, capital = _cfgs(body)
    try:
        return analysis.out_of_sample(df, cfg, risk, capital, float(body.get("train_frac", 0.7)))
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------------- time machine ----------------
@app.post("/api/timemachine/trades")
def tm_trades(body: dict = Body(default={})):
    bt = _last_bt()
    try:
        return trades_monte_carlo(bt["trades"], bt["capital"], int(body.get("n_sims", 10000)),
                                  body.get("horizon"), float(body.get("ruin_pct", 10)))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/timemachine/day")
def tm_day(body: dict = Body(default={})):
    df = _need_data()
    try:
        tp = body.get("tp")
        return day_replay(df, body.get("side", "long"), float(body["entry"]), float(body["sl"]),
                          None if tp in (None, "") else float(tp), body.get("entry_time", "10:00"),
                          body.get("exit_time", "14:30"))
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e))


# ---------------- journal ----------------
@app.get("/api/journal")
def journal_list():
    return {"entries": journal.list_entries()}


@app.post("/api/journal/import")
def journal_import(body: dict = Body(default={})):
    src = body.get("source", "backtest")
    if src == "paper":
        s = STATE["paper"]
        if s is None:
            raise HTTPException(400, "No paper session")
        trades = [{**t, "cost": 0, "gross": t["pnl"], "r": 0, "risk": 0} for t in s.broker.closed]
    else:
        trades = _last_bt()["trades"]
    return {"added": journal.import_trades(trades, src)}


@app.post("/api/journal/note")
def journal_note(body: dict = Body(...)):
    try:
        return journal.set_note(int(body["id"]), str(body.get("note", "")))
    except KeyError as e:
        raise HTTPException(404, str(e))


# ---------------- paper trading ----------------
@app.post("/api/paper/reset")
def paper_reset(body: dict = Body(default={})):
    df = _need_data()
    cfg, risk, capital = _cfgs(body)
    STATE["replay_queue"] = []
    STATE["paper"] = Session(cfg, D.bar_minutes(df), capital=capital, risk=risk,
                             require_approval=bool(body.get("require_approval", False)), notifier=NOTIFIER,
                             guard=guard.Guard(guard.load()[0].s, None, guard.load()[1]["news"]) if body.get("use_guard") else None)
    return STATE["paper"].state()


def _paper() -> Session:
    if STATE["paper"] is None:
        raise HTTPException(400, "Start a paper session first")
    return STATE["paper"]


@app.post("/api/paper/bar")
def paper_bar(body: dict = Body(...)):
    s = _paper()
    ts = pd.Timestamp(body["ts"])
    ts = ts.tz_localize(D.TZ) if ts.tzinfo is None else ts.tz_convert(D.TZ)
    s.feed(ts.to_pydatetime(), *(float(body[k]) for k in ("open", "high", "low", "close")))
    return s.state()


@app.post("/api/paper/replay")
def paper_replay(body: dict = Body(default={})):
    """Replay the last N loaded days bar-by-bar through the paper session (a dry run of live mode).
    In approval mode it PAUSES at each new entry so you can approve/reject, then resume with {"resume": true}."""
    df, s = _need_data(), _paper()
    if body.get("resume"):
        if any(p["status"] == "pending" for p in s.pending.values()):
            raise HTTPException(400, "Approve or reject the waiting order first.")
        queue = STATE["replay_queue"]
    else:
        last_days = sorted(df.index.normalize().unique())[-int(body.get("days", 5)):]
        part = df[df.index.normalize().isin(last_days)]
        queue = list(zip(part.index, part["open"], part["high"], part["low"], part["close"]))
        queue.reverse()                       # pop() from the end = oldest first
        STATE["replay_queue"] = queue
    while queue:
        ts, o, h, l, c = queue.pop()
        s.feed(ts.to_pydatetime(), o, h, l, c)
        if s.require_approval and any(p["status"] == "pending" for p in s.pending.values()):
            break
    return {**s.state(), "replay_remaining": len(queue)}


@app.post("/api/paper/approve/{pid}")
def paper_approve(pid: int):
    try:
        _paper().approve(pid)
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))
    return _paper().state()


@app.post("/api/paper/reject/{pid}")
def paper_reject(pid: int):
    try:
        _paper().reject(pid)
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))
    return _paper().state()


@app.get("/api/paper/state")
def paper_state():
    s = STATE["paper"]
    return s.state() if s else {"session": None}


# ---------------- alerts / live ----------------
@app.post("/api/alerts/test")
def alerts_test():
    return NOTIFIER.send("ORB platform test alert")


@app.get("/api/alerts")
def alerts_info():
    return {"channels": NOTIFIER.channels(), "history": NOTIFIER.history[-15:], "topic": alerts_mod.get_topic(), "tg_chat": alerts_mod._tg()[1]}


@app.post("/api/alerts/telegram")
def alerts_telegram(body: dict = Body(default={})):
    try:
        r = alerts_mod.telegram_connect(str(body.get("token", "")))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(502, f"Could not reach Telegram: {e}")
    rec = NOTIFIER.send("Connected. You will get ORB Platform alerts here (paper money only, no orders).")
    return {"chat_id": r["chat_id"], "sent_to": rec["sent_to"], "errors": rec["errors"]}


@app.post("/api/alerts/topic")
def alerts_topic(body: dict = Body(default={})):
    try:
        t = alerts_mod.set_topic(body.get("topic") or None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"topic": t, "channels": NOTIFIER.channels()}


@app.get("/api/live/status")
def live_status():
    return {"live_enabled": os.getenv("ORB_ALLOW_LIVE") == "1",
            "note": "Live order placement is OFF by default. See engine/broker.py before enabling."}


# ---------------- watchlist / budget / scanner ----------------
@app.get("/api/watchlist")
def wl_get():
    return {"symbols": watchlist.get()}


@app.post("/api/watchlist/add")
def wl_add(body: dict = Body(default={})):
    try:
        return {"symbols": watchlist.add(str(body.get("symbol", "")))}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/watchlist/remove")
def wl_remove(body: dict = Body(default={})):
    try:
        return {"symbols": watchlist.remove(str(body.get("symbol", "")))}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/budget")
def budget_get():
    return budget.status()


@app.post("/api/budget")
def budget_set(body: dict = Body(default={})):
    try:
        budget.set_settings(body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return budget.status()


@app.post("/api/scanner/run")
def scanner_run(body: dict = Body(default={})):
    symbols = body.get("symbols") or (watchlist.get() if body.get("watchlist") else scanner.UNIVERSE)
    try:
        data = scanner.fetch_daily([s.replace(".NS", "") for s in symbols])
    except Exception as e:  # network / yfinance problems
        raise HTTPException(502, f"Could not download prices: {e}")
    if not data:
        raise HTTPException(502, "No price data came back (internet or Yahoo problem).")
    return scanner.scan(data, int(body.get("top", 20)))


def _symbols(body: dict) -> list[str]:
    syms = body.get("symbols") or (watchlist.get() if body.get("watchlist") else scanner.UNIVERSE)
    return [s.replace(".NS", "") for s in syms]


@app.post("/api/scanner/orb")
def scanner_orb(body: dict = Body(default={})):
    try:
        data = orbscan.fetch_intraday(_symbols(body))
    except Exception as e:
        raise HTTPException(502, f"Could not download prices: {e}")
    if not data:
        raise HTTPException(502, "No intraday data came back (internet, Yahoo, or market closed for days).")
    return orbscan.scan(data, int(body.get("or_minutes", 30)))


@app.post("/api/news")
def news_run(body: dict = Body(default={})):
    syms = body.get("symbols") or (watchlist.get() if body.get("watchlist") else scanner.UNIVERSE[:10])
    return news.monitor(syms, int(body.get("hours", 24)))


@app.post("/api/pine")
def pine_export(body: dict = Body(default={})):
    cfg_in = {k: v for k, v in (body.get("config") or {}).items() if k in ORBConfig.__dataclass_fields__}
    try:
        return {"code": to_pine(ORBConfig(**cfg_in), float(body.get("capital", 1_000_000)))}
    except (TypeError, ValueError) as e:
        raise HTTPException(400, str(e))


# ---------------- the Guard ----------------
def _bad(fn, *a, **k):
    """Run a helper and turn a wrong input into a plain message."""
    try:
        return fn(*a, **k)
    except (ValueError, TypeError, KeyError) as e:
        raise HTTPException(400, str(e) or "Please check the numbers.")


@app.get("/api/guard")
def guard_get():
    return guard.view()


@app.get("/api/world")
def world_light():
    try:
        return world.view(guard.view()["news"])
    except Exception as e:
        raise HTTPException(502, f"Could not get the prices for the light: {e}")


@app.post("/api/tools/company")
def company(body: dict = Body(default={})):
    return _bad(tools.company_score, body)


@app.post("/api/guard/settings")
def guard_settings(body: dict = Body(default={})):
    return _bad(guard.change, body)


@app.post("/api/guard/ask")
def guard_ask(body: dict = Body(default={})):
    """Checks a trade you want to place yourself. take=true also counts it. It never places an order."""
    def work():
        num = lambda k: float(body[k]) if body.get(k) not in (None, "") else None
        entry, stop, qty = num("entry"), num("stop"), num("qty")
        if entry is None or qty is None or entry <= 0 or qty <= 0:
            raise ValueError("Write the entry price and the quantity.")
        return guard.ask(None if stop is None else abs(entry - stop) * qty, take=bool(body.get("take")))
    return _bad(work)


@app.post("/api/guard/news")
def guard_news(body: dict = Body(default={})):
    return _bad(lambda: guard.add_news(body.get("name", ""), body.get("at", "")))


@app.post("/api/guard/news/remove")
def guard_news_remove(body: dict = Body(default={})):
    return _bad(lambda: guard.remove_news(str(body.get("id"))))


@app.post("/api/guard/close")
def guard_close(body: dict = Body(default={})):
    return _bad(lambda: guard.close_trade(float(body["pnl"])) if body.get("pnl") not in (None, "") else _raise("Write the profit or loss first."))


def _raise(msg: str):
    raise ValueError(msg)


# ---------------- setup tester ----------------
def _setup_data(market: str):
    """5-minute candles (Upstox about 2.5 years, or Yahoo about 55 days) and daily candles."""
    if market == "loaded":
        df = _need_data()
        if D.bar_minutes(df) > 15:
            raise ValueError("The loaded data has big candles. Load 5-minute or 15-minute candles.")
        return df, setup_lab.to_daily(df), STATE["source"], "Daily setups used only the days in your loaded data."
    sym = {"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK"}.get(market)
    if not sym:
        raise ValueError("Choose Nifty, Bank Nifty or the loaded data.")
    note = ""
    try:
        intra = upstox.fetch_candles(sym, "5m", 900).between_time("09:15", "15:29")
    except Exception:
        note = "Upstox did not answer (is the token saved?), so this used Yahoo: only about 55 days of small candles."
        intra = D.fetch_yahoo(sym, "5m", 55)
    return intra[["open", "high", "low", "close"]], _index_daily(sym), market, note


@app.post("/api/setups/run")
def setups_run(body: dict = Body(default={})):
    market = str(body.get("market", "NIFTY"))
    if market == "loaded":
        _need_data()

    def done(res):
        res["ran_at"] = pd.Timestamp.now(tz="Asia/Kolkata").isoformat(timespec="seconds")
        res["synthetic"] = market == "loaded" and str(STATE["source"]).startswith("synthetic")
        storage.save(setup_lab.FILE, res)
    return setup_lab.run_in_background(lambda: _setup_data(market), done)


@app.get("/api/setups/last")
def setups_last():
    return {"progress": setup_lab.PROGRESS, "result": setup_lab.last()}


# ---------------- tools ----------------
@app.get("/api/tools/read")
def tools_read():
    return _bad(tools.read_chart, _need_data())


@app.post("/api/tools/fibonacci")
def tools_fib(body: dict = Body(default={})):
    return _bad(lambda: tools.fibonacci(body["low"], body["high"], body.get("after", "rise")))


@app.post("/api/tools/size")
def tools_size(body: dict = Body(default={})):
    return _bad(lambda: tools.trade_size(body["risk"], body["entry"], body["stop"], body["lot"], body.get("max_lots") or 5))


@app.post("/api/tools/quantity")
def tools_quantity(body: dict = Body(default={})):
    return _bad(lambda: tools.quantity(body["capital"], body["risk_pct"], body["entry"], body["stop"], body.get("lot") or 1, body.get("times") or 1))


@app.post("/api/tools/luck")
def tools_luck(body: dict = Body(default={})):
    return _bad(lambda: tools.luck_line(body["reward"], body["trades"], body["won"], body.get("versions") or 1))


@app.post("/api/tools/bet")
def tools_bet(body: dict = Body(default={})):
    return _bad(lambda: tools.kelly(body["win"], body["reward"], body["capital"], body["trades"]))


@app.get("/api/tools/pay")
def tools_pay():
    return _bad(tools.can_it_pay, _need_data())


@app.get("/api/tools/risk")
def tools_risk():
    return _bad(tools.risk_report, _need_data())


# ---------------- order flow ----------------
@app.get("/api/flow/live")
def flow_live(market: str = "NIFTY", qty: float = 0):
    if not upstox.token():
        raise HTTPException(400, "Save your Upstox token on the Data page first.")
    try:
        return orderflow.live(market, max(0.0, qty))
    except Exception as e:
        raise HTTPException(502, f"Could not get the live data: {e}")


@app.post("/api/flow/footprint")
async def flow_footprint(file: UploadFile = File(...), zone: float = 0):
    raw = await file.read()

    def work():
        rows = orderflow.load_trades(raw)
        p = [r["price"] for r in rows]
        z = zone if zone > 0 else (max(p) - min(p)) / 40 if len(set(p)) > 60 else 0
        fp = orderflow.footprint(rows, z)
        return {**fp, **orderflow.delta_levels(fp), "hints": orderflow.hints(fp, rows), "trades": len(rows), "zone": round(z, 2), "bid_ask": "bid" in rows[0] and "ask" in rows[0]}
    return await run_in_threadpool(_bad, work)


@app.get("/api/tools/last")
def tools_last():
    try:
        return tools.last_close_and_vix()
    except Exception as e:
        raise HTTPException(502, str(e))


@app.post("/api/tools/add_plan")
def tools_add_plan(body: dict = Body(default={})):
    return _bad(lambda: tools.add_plan(body.get("capital"), body.get("risk_pct"), body.get("entry"), body.get("stop"), body.get("lot") or 1, body.get("parts") or 3))


@app.post("/api/tools/option_time")
def tools_option_time(body: dict = Body(default={})):
    return _bad(lambda: tools.option_time(body.get("kind"), body.get("spot"), body.get("strike"), body.get("premium"), body.get("days"), body.get("qty") or 1))


@app.post("/api/tools/peg")
def tools_peg(body: dict = Body(default={})):
    return _bad(lambda: tools.cheap_growth(body.get("pe"), body.get("growth")))


@app.post("/api/tools/magic")
def tools_magic(body: dict = Body(default={})):
    return _bad(lambda: tools.magic_rank(body.get("text")))


@app.post("/api/tools/range")
def tools_range(body: dict = Body(default={})):
    return _bad(lambda: tools.day_range(body.get("close"), body.get("vix"), body.get("open")))


@app.get("/api/tools/options")
def tools_options():
    return {k: {"name": v[0], "legs": v[1], "bad": v[2]} for k, v in tools.VIEWS.items()}


@app.post("/api/tools/option")
def tools_option(body: dict = Body(default={})):
    return _bad(lambda: tools.option_plan(body["view"], body["legs"], body["qty"]))


@app.get("/api/tools/us")
def tools_us():
    try:
        return tools.us_and_vix()
    except Exception as e:
        raise HTTPException(502, str(e))


@app.post("/api/tools/mood")
def tools_mood(body: dict = Body(default={})):
    return _bad(lambda: tools.mood(body.get("us") or [], body.get("gift"), body.get("up"), body.get("down"), body.get("vix")))


@app.get("/api/reasons")
def reasons_get():
    return tools.reasons()


@app.post("/api/reasons")
def reasons_add(body: dict = Body(default={})):
    return _bad(tools.add_reason, body)


@app.post("/api/reasons/remove")
def reasons_remove(body: dict = Body(default={})):
    return _bad(lambda: tools.remove_reason(int(body["id"])))
