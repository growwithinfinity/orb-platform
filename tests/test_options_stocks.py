import io
import zipfile

import numpy as np
import pandas as pd

from engine import lab, nse_fo, options_lab as O


def chain(expiry="2024-03-07"):
    rows = []
    for k in range(21000, 23050, 50):
        rows.append({"expiry": pd.Timestamp(expiry), "strike": float(k), "type": "CE", "close": max(22000 - k, 0) + 50.0})
        rows.append({"expiry": pd.Timestamp(expiry), "strike": float(k), "type": "PE", "close": max(k - 22000, 0) + 50.0})
    return pd.DataFrame(rows)


def no_costs(monkeypatch):
    for n in ("SLIP", "BROKERAGE", "STT_SELL", "STT_EXERCISE", "EXCH", "STAMP"):
        monkeypatch.setattr(O, n, 0.0)


def test_short_straddle_keeps_premium_when_market_does_not_move(monkeypatch):
    no_costs(monkeypatch)
    t = O.trade("short_straddle", chain(), 22000, 22000, 0, 0)
    assert t["strikes"] == [22000, 22000] and t["pnl_pts"] == 100.0
    t = O.trade("short_straddle", chain(), 22000, 22300, 0, 0)       # big move: lose 300 - 100
    assert t["pnl_pts"] == -200.0
    assert O.trade("long_straddle", chain(), 22000, 22300, 0, 0)["pnl_pts"] == 200.0


def test_iron_condor_loss_is_capped_and_capital_is_max_loss(monkeypatch):
    no_costs(monkeypatch)
    t = O.trade("iron_condor", chain(), 22000, 30000, 1.0, 1.0)       # crash through the call side
    width = t["strikes"][2] - t["strikes"][0]
    assert t["pnl_pts"] == -(width - t["credit"]) and abs(t["ret"] + 1) < 1e-9


def test_costs_always_reduce_profit():
    t = O.trade("short_straddle", chain(), 22000, 22000, 0, 0)
    assert t["pnl_pts"] < 100.0 and t["cost_pts"] > 0


def test_entry_days_and_no_overlap():
    td = pd.bdate_range("2024-03-01", "2024-03-31")
    exps = [pd.Timestamp("2024-03-07"), pd.Timestamp("2024-03-14")]
    assert O.needed_dates(td, exps, ks=(1,)) == [pd.Timestamp("2024-03-06"), pd.Timestamp("2024-03-13")]
    idx = pd.DataFrame({"close": 22000.0}, index=td)
    chains = {d: chain(e) for d, e in zip(O.needed_dates(td, exps, ks=(1,)), exps)}
    tr = O.all_trades("short_straddle", (1, 0, 0), idx, chains, exps)
    assert list(tr["expiry"]) == exps


def test_nse_parser_drops_untraded_rows_both_formats():
    old = ("INSTRUMENT,SYMBOL,EXPIRY_DT,STRIKE_PR,OPTION_TYP,OPEN,HIGH,LOW,CLOSE,SETTLE_PR,CONTRACTS,VAL_INLAKH,OPEN_INT,CHG_IN_OI,TIMESTAMP\n"
           "OPTIDX,NIFTY,07-Mar-2024,22000,CE,1,1,1,55,55,10,1,5,0,06-MAR-2024\n"
           "OPTIDX,NIFTY,07-Mar-2024,22050,CE,1,1,1,40,40,0,0,5,0,06-MAR-2024\n"
           "OPTIDX,BANKNIFTY,07-Mar-2024,47000,CE,1,1,1,90,90,10,1,5,0,06-MAR-2024\n")
    buf = io.BytesIO(); zipfile.ZipFile(buf, "w").writestr("x.csv", old)
    d = nse_fo._parse(buf.getvalue(), pd.Timestamp("2024-03-06").date(), "NIFTY")
    assert len(d) == 1 and d["close"].iloc[0] == 55
    assert "historical/DERIVATIVES/2024/MAR/fo06MAR2024" in nse_fo._url(pd.Timestamp("2024-03-06").date())
    assert "BhavCopy_NSE_FO_0_0_0_20241001" in nse_fo._url(pd.Timestamp("2024-10-01").date())


def test_stock_families_lab_needs_many_stocks_not_one_lucky_pass():
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2015-01-01", periods=1500)
    data = {}
    for i in range(6):
        c = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.015, len(idx))))
        data[f"S{i}"] = pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c}, index=idx)
    res = lab.stock_families_lab(data)
    assert res["stocks"] == 6 and res["tested"] == 6 * len(lab.GRIDS)
    assert res["passed"] == 0                         # random walks must not produce a "working" family
