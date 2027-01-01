"""Sell the at-the-money Nifty straddle 1 to 4 trading days before each weekly expiry, hold to settlement. Real NSE closing prices."""
import json, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1])); sys.path.insert(0, str(Path(__file__).resolve().parent))
import pandas as pd
from protected_nifty import day


def one(t):
    s, days = PX[t], PX.index
    x = day(t.date())
    if not x or not len(x[0]):
        return None
    o = x[0]; o = o[o["expiry"] > t]
    if not len(o):
        return None
    e = o["expiry"].min()
    k = int(((days > t) & (days <= e)).sum())
    if k > 4 or e > days[-1]:
        return None
    o = o[o["expiry"] == e]; C = o[o["type"] == "CE"].set_index("strike")["close"]; P = o[o["type"] == "PE"].set_index("strike")["close"]
    b = sorted(set(C.index) & set(P.index))
    if not b:
        return None
    a = min(b, key=lambda z: abs(z - s))
    up, dn = min(C.index, key=lambda z: abs(z - a - .02 * s)), min(P.index, key=lambda z: abs(z - a + .02 * s))
    return dict(d=str(t.date()), e=str(e.date()), k=k, spot=s, end=float(PX.asof(e)), strike=a, c=float(C[a]), p=float(P[a]), up=up, cu=float(C[up]), dn=dn, pd=float(P[dn]))


PX = pd.Series({pd.Timestamp(k): v for k, v in json.load(open("research/nifty_close.json")).items()}).sort_index()
if __name__ == "__main__":
    with ThreadPoolExecutor(4) as ex:
        rows = [r for r in ex.map(one, [t for t in PX.index if t >= pd.Timestamp("2019-02-11")]) if r]
    print(len(rows))
    Path("cloud_state/expiry_straddle.json").write_text(json.dumps(rows))
