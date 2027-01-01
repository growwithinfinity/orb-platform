"""Protected Nifty: most of the money in a liquid fund, a small part in a 1-year Nifty call. Real NSE closing prices.
Rules were written before the result: see README (research log)."""
import io, json, sys, time, zipfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pandas as pd
from engine.nse_fo import _S, _parse, _url


def day(d):
    for k in range(3):
        try:
            r = _S.get(_url(d), timeout=40)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            raw = r.content
            t = pd.read_csv(zipfile.ZipFile(io.BytesIO(raw)).open(zipfile.ZipFile(io.BytesIO(raw)).namelist()[0]))
            o = _parse(raw, d, "NIFTY")
            return o, t
        except Exception as ex:
            err = ex
            time.sleep(3)
    print(d, "failed", err)
    return None


def first(y, m):
    d = date(y, m, 1)
    for _ in range(9):
        if d.weekday() < 5:
            x = day(d)
            if x and len(x[0]):
                return d, *x
        d += timedelta(days=1)
    return None


def main():
    px = pd.Series({pd.Timestamp(k): v for k, v in json.load(open("research/nifty_close.json")).items()})
    rows = []
    for y in range(2010, 2027):
        for m in range(1, 13):
            if date(y, m, 1) > date(2026, 10, 26):
                break
            g = first(y, m)
            if not g:
                continue
            d, o, _ = g
            s = float(px.asof(pd.Timestamp(d)))
            o = o[(o["type"] == "CE")]
            dd = (o["expiry"] - pd.Timestamp(d)).dt.days
            o = o[(dd >= 300) & (dd <= 400)]
            step = 1000 if y >= 2018 else 500
            o = o[o["strike"] % step == 0]
            if not len(o):
                continue
            e = o.groupby("expiry")["oi"].sum().idxmax()
            o = o[o["expiry"] == e]
            q = o.iloc[(o["strike"] - s).abs().argsort().values[0]]
            if abs(q["strike"] / s - 1) > .06:
                continue
            rows.append(dict(d=str(d), spot=s, strike=float(q["strike"]), call=float(q["close"]), vol=int(q["volume"]),
                             expiry=str(e.date()), end=float(px.asof(e)) if e <= px.index[-1] else None))
            print(rows[-1], flush=True)
    Path("cloud_state/protected_nifty.json").write_text(json.dumps(rows))


if __name__ == "__main__":
    main()
