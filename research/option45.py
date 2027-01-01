"""Real-price test of the "45 days" option-selling idea (run on GitHub, because NSE files cannot be read everywhere).

Rules and pass marks were fixed before the first run. Sells NIFTY monthly options 45 days before expiry, leaves at half the premium,
at double the premium, or 21 days before expiry. Prices: NSE's own daily closes. Output: cloud_state/option45.json
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import nse_fo, prices  # noqa: E402

START, MARGIN = "2011-01-01", .15
KINDS = {"straddle": 0., "strangle30": .52, "strangle16": 1., "protected": 0.}


def price(chain, typ, strike, tol):
    c = chain[chain["type"] == typ]
    if c.empty:
        return None
    r = c.loc[(c.strike - strike).abs().idxmin()]
    return (float(r.strike), float(r.close)) if abs(r.strike - strike) <= tol else None


def main():
    got = prices.grab(["^NSEI", "^INDIAVIX"], start="2009-06-01", auto_adjust=False)
    n, v = (got[k]["close"].copy() for k in ("^NSEI", "^INDIAVIX"))
    for s in (n, v):
        s.index = pd.DatetimeIndex(s.index).tz_localize(None).normalize()
    v = v.reindex(n.index).ffill()
    pct = v.rolling(252, min_periods=200).apply(lambda a: (a[-1] >= a).mean(), raw=True)
    td = n.index[n.index >= START]
    firsts = [td[i] for i in range(0, len(td), 15)]
    chains = nse_fo.days(firsts, log=None)
    exps = sorted({pd.Timestamp(e) for x in chains.values() for e in x.expiry.unique()})
    monthly = pd.Series(exps, exps).groupby(pd.DatetimeIndex(exps).to_period("M")).max()
    plan = []
    for e in monthly:
        d = td[(td >= e - pd.Timedelta(days=45)) & (td < e - pd.Timedelta(days=21))]
        x = td[td >= e - pd.Timedelta(days=21)]
        if len(d) > 5 and len(x) and e <= td[-1]:
            plan.append((e, list(d) + [x[0]]))
    need = sorted({d for _, ds in plan for d in ds})
    print(len(plan), "months,", len(need), "days of NSE files", flush=True)
    chains.update(nse_fo.days(need, log=print))
    rows = []
    for e, ds in plan:
        d0, ch = ds[0], chains.get(ds[0])
        if ch is None or d0 not in v.index:
            continue
        ch = ch[ch.expiry == e]
        S, sg, T = float(n[d0]), float(v[d0]) / 100, (e - d0).days / 365
        for kind, k in KINDS.items():
            up, dn = S * np.exp(k * sg * T ** .5), S * np.exp(-k * sg * T ** .5)
            c, p = price(ch, "CE", round(up / 100) * 100, 200), price(ch, "PE", round(dn / 100) * 100, 200)
            legs = [(-1, "CE", c), (-1, "PE", p)]
            if kind == "protected":
                legs += [(1, "CE", price(ch, "CE", S * 1.08, 300)), (1, "PE", price(ch, "PE", S * .92, 300))]
            if any(x[2] is None for x in legs):
                continue
            last = [x[2][1] for x in legs]
            start = -sum(a * b for (a, _, _), b in zip(legs, last))
            first, why, seen = list(last), "21 days", 0
            for d in ds[1:]:
                q = chains.get(d)
                if q is None:
                    continue
                q = q[q.expiry == e]
                now = [price(q, t, s[0], 0) for _, t, s in legs]
                seen += all(x is not None for x in now)
                last = [x[1] if x else y for x, y in zip(now, last)]
                cost_now = -sum(a * b for (a, _, _), b in zip(legs, last))
                if cost_now <= .5 * start:
                    why = "target"; break
                if cost_now >= 2 * start:
                    why = "stop"; break
            slip = sum(max(1, .01 * x) for x in first) + sum(max(1, .01 * x) for x in last) + .0015 * (sum(x[2][1] for x in legs[:2]) + sum(last[2:]))
            rows.append({"kind": kind, "day": str(d0.date()), "expiry": str(e.date()), "nifty": round(S), "sold": round(start, 1), "profit": round(start - cost_now - slip, 1),
                         "slip": round(slip, 1), "why": why, "pct": (start - cost_now - slip) / S * 100, "pct2": (start - cost_now - 2 * slip) / S * 100,
                         "vixp": None if pd.isna(pct[d0]) else round(float(pct[d0]), 2), "seen": round(seen / max(len(ds) - 1, 1), 2)})
    t, out = pd.DataFrame(rows), []
    for kind in KINDS:
        for name, f in (("all", -1), ("VIX above half of the year", .5), ("VIX above 75% of the year", .75)):
            x = t[(t.kind == kind) & (t.vixp.fillna(0) > f)].reset_index(drop=True)
            if len(x) < 10:
                continue
            h, y = len(x) // 2, x.groupby(x.day.str[:4]).pct.sum() / MARGIN
            r = {"kind": kind, "filter": name, "trades": len(x), "win": round(100 * (x.pct > 0).mean()), "avg": round(x.pct.mean(), 3), "worst": round(x.pct.min(), 2),
                 "t": round(x.pct.mean() / x.pct.std() * len(x) ** .5, 2), "older": round(x.pct[:h].mean(), 3), "newer": round(x.pct[h:].mean(), 3),
                 "newest20": round(x.pct[int(.8 * len(x)):].mean(), 3), "double_cost": round(x.pct2.mean(), 3), "year_on_margin": round(y.mean(), 1),
                 "worst_year": round(y.min(), 1), "years": y.round(0).to_dict(), "stops": int((x.why == "stop").sum())}
            r["pass"] = bool(r["trades"] >= 100 and r["t"] >= 3 and min(r["older"], r["newer"], r["newest20"], r["double_cost"]) > 0 and r["worst_year"] > -25)
            out.append(r); print(r, flush=True)
    Path("cloud_state").mkdir(exist_ok=True)
    Path("cloud_state/option45.json").write_text(json.dumps({"made": str(td[-1].date()), "results": out, "trades": rows}))


if __name__ == "__main__":
    main()
