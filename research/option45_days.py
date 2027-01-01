"""Attack on the strangle: does it still work when the selling day moves? Entry 35 to 55 days before expiry, and with worse stops."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import nse_fo, option45 as O, prices  # noqa: E402

got = prices.grab(["^NSEI", "^INDIAVIX"], start="2009-06-01", auto_adjust=False)
n, v = (got[k]["close"].copy() for k in ("^NSEI", "^INDIAVIX"))
for s in (n, v):
    s.index = pd.DatetimeIndex(s.index).tz_localize(None).normalize()
v = v.reindex(n.index).ffill()
td = n.index[n.index >= "2011-01-01"]
ch = nse_fo.days(list(td), log=print)
exps = sorted({e for x in list(ch.values())[::15] for e in O.monthly_expiries(x)})
exps = list(pd.Series(exps, pd.DatetimeIndex(exps)).groupby(pd.DatetimeIndex(exps).to_period("M")).max())
res, book = [], {}
for enter in (55, 52, 49, 47, 45, 43, 40, 37, 35):
    for away in (.52, .8):
        rows = []
        for e in exps:
            E = pd.Timestamp(e)
            d = td[(td >= E - pd.Timedelta(days=enter)) & (td < E - pd.Timedelta(days=25))]
            hold = td[(td > d[0]) & (td <= E)] if len(d) else []
            if len(hold) < 5 or E > td[-1] or d[0] not in ch:
                continue
            q = ch[d[0]]; x = O.legs(q[q.expiry == E], float(n[d[0]]), float(v[d[0]]), (E - d[0]).days, away)
            if not x:
                continue
            k, first = [x[0][0], x[1][0]], [x[0][1], x[1][1]]
            last, worst, why = list(first), 0., ""
            for t in hold:
                if t not in ch:
                    continue
                q = ch[t]; q = q[q.expiry == E]
                for i, typ in enumerate(("CE", "PE")):
                    p = O.price(q, typ, k[i], 0)
                    last[i] = p[1] if p else last[i]
                worst = min(worst, sum(first) - sum(last))
                why = O.reason(sum(last), sum(first), (E - t).days)
                if why:
                    break
            pts = sum(first) - sum(last) - O.cost(first, last)
            rows.append((str(d[0].date()), pts / float(n[d[0]]) * 100, worst / float(n[d[0]]) * 100, why))
        r = pd.DataFrame(rows, columns=["day", "pct", "worst", "why"]); h = len(r) // 2
        y = r.groupby(r.day.str[:4]).pct.sum() / O.MARGIN
        o = {"enter": enter, "away": away, "trades": len(r), "win": round(100 * (r.pct > 0).mean()), "avg": round(r.pct.mean(), 3), "t": round(r.pct.mean() / r.pct.std() * len(r) ** .5, 2),
             "older": round(r.pct[:h].mean(), 3), "newer": round(r.pct[h:].mean(), 3), "worst_trade": round(r.pct.min(), 2), "worst_open_loss": round(r.worst.min(), 2), "year_on_margin": round(y.mean(), 1), "worst_year": round(y.min(), 1)}
        res.append(o); print({a: (float(b) if isinstance(b, np.floating) else b) for a, b in o.items()}, r.nsmallest(3, "pct").values.tolist(), flush=True)
        if away == .52:
            book[enter] = [[a, round(b, 3)] for a, b in zip(r.day, r.pct)]
Path("cloud_state/option45_days.json").write_text(json.dumps({"results": res, "book": book}, default=float))
