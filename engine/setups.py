"""Trading setups from the videos and books, written as exact rules.

Every rule is written for BUYING only. Selling uses the same code on an upside-down chart (prices times -1), so the
two sides can never drift apart. A signal uses finished candles only and is filled at the NEXT candle's open.
Numbers the videos did not give (ATR limits, stops, 2R targets) are our starting values, not proven ones.

A signal is (i, stop, target): i = candle whose close gave the signal; target = a price, ("R", x) or None.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


# ---------------- indicators (each value uses this candle and older ones only) ----------------
def ema(x: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(x).ewm(span=n, adjust=False).mean().to_numpy()


def _wilder(x: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(x).ewm(alpha=1 / n, adjust=False).mean().to_numpy()


def atr(h, l, c, n=14):
    p = np.roll(c, 1); p[0] = c[0]
    return _wilder(np.maximum(h - l, np.maximum(abs(h - p), abs(l - p))), n)


def rsi(c, n=14):
    d = np.diff(c, prepend=c[0])
    up, dn = _wilder(np.maximum(d, 0), n), _wilder(np.maximum(-d, 0), n)
    tot = up + dn
    return np.where(tot > 0, 100 * up / np.where(tot > 0, tot, 1), 50.0)


def adx(h, l, c, n=14):
    up, dn = np.diff(h, prepend=h[0]), -np.diff(l, prepend=l[0])
    pdm, ndm = np.where((up > dn) & (up > 0), up, 0.0), np.where((dn > up) & (dn > 0), dn, 0.0)
    a = np.maximum(atr(h, l, c, n), 1e-12)
    p, m = _wilder(pdm, n) / a, _wilder(ndm, n) / a
    return _wilder(100 * abs(p - m) / np.maximum(p + m, 1e-12), n)


def _roll(x, n, how):
    """Highest / lowest / mean / std of the n candles BEFORE each candle."""
    return getattr(pd.Series(x).rolling(n), how)().shift(1).to_numpy()


@dataclass
class Bars:
    o: np.ndarray
    h: np.ndarray
    l: np.ndarray
    c: np.ndarray
    ts: pd.DatetimeIndex
    intraday: bool
    day: np.ndarray = field(init=False)
    mins: np.ndarray = field(init=False)
    sign: int = 1

    def __post_init__(self):
        self.day = pd.factorize(self.ts.normalize())[0]
        self.mins = (self.ts.hour * 60 + self.ts.minute).to_numpy()
        self.atr, self.adx, self.rsi = atr(self.h, self.l, self.c), adx(self.h, self.l, self.c), rsi(self.c)

    @classmethod
    def of(cls, df: pd.DataFrame, intraday: bool = True) -> "Bars":
        return cls(*(df[k].to_numpy(float) for k in ("open", "high", "low", "close")), df.index, intraday)

    def flip(self) -> "Bars":
        return Bars(-self.o, -self.l, -self.h, -self.c, self.ts, self.intraday, sign=-self.sign)

    def __len__(self):
        return len(self.c)

    def green(self, i, body=0.6):
        rng = self.h[i] - self.l[i]
        return self.c[i] > self.o[i] and rng > 0 and (self.c[i] - self.o[i]) >= body * rng

    def days(self):
        """(first index, last index + 1) of every day."""
        cut = np.flatnonzero(np.diff(self.day)) + 1
        return list(zip(np.r_[0, cut], np.r_[cut, len(self)]))

    def swing_highs(self, k=3):
        """Tops higher than k candles on both sides. A top at p is only KNOWN at p + k."""
        h, n = self.h, len(self)
        ok = np.ones(n, bool); ok[:k] = ok[n - k:] = False
        for j in range(1, k + 1):
            ok &= (h > np.roll(h, j)) & (h > np.roll(h, -j))
        return np.flatnonzero(ok)


# ---------------- intraday setups ----------------
def first_hour_box(b: Bars, adx_max=20.0, body=0.6, r=2.0, room=True):
    """Video 8. Buy at the floor (lower wick) of the first hour, after a strong candle and a confirming candle."""
    out = []
    for a, z in b.days():
        f = a + int(np.searchsorted(b.mins[a:z], 615))              # first candle that opens at 10:15 or later
        if b.mins[a] != 555 or f == a or f >= z:
            continue
        hi, lo = b.h[a:f].max(), b.l[a:f].min()
        top, bot = max(b.o[a], b.c[f - 1]), min(b.o[a], b.c[f - 1])
        if hi <= lo:
            continue
        floor = lo if bot - lo > 0.5 * (hi - lo) else bot           # a very long wick becomes one line at its tip
        roof = hi if hi - top > 0.5 * (hi - lo) else top
        for i in range(f, z - 1):
            if b.c[i] < lo:                                         # closed outside: the box is dead for today
                break
            if b.l[i] <= floor and b.green(i, body) and b.c[i + 1] > b.h[i] and b.adx[i + 1] < adx_max:
                stop = lo - 0.2 * b.atr[i + 1]
                if not room or roof - b.c[i + 1] >= r * (b.c[i + 1] - stop):    # enough room before the roof
                    out.append((i + 1, stop, ("R", r)))
    return out


def order_block(b: Bars, rise=3.0, body=0.6, keep=225):
    """Video 6. Last red candle before a big rise; wait for the return and a strong green candle. Used once."""
    out, zones, last = [], [], -1
    for i in range(20, len(b)):
        live = []
        for z in zones:                                             # z = [low, top of body, old high, born]
            if b.c[i] < z[0] or i - z[3] > keep:
                continue
            if b.l[i] <= z[1]:
                if b.green(i, body):
                    stop = z[0] - 0.1 * b.atr[i]
                    if z[2] - b.c[i] >= 2 * (b.c[i] - stop):
                        out.append((i, stop, z[2]))
                    continue                                        # used once
            else:
                z[2] = max(z[2], b.h[i])
            live.append(z)
        zones = live
        w = i - 4 + int(b.l[i - 4:i + 1].argmin())
        if b.c[i] - b.l[w] >= rise * b.atr[i - 5]:
            k = next((j for j in range(w, max(w - 6, 0), -1) if b.c[j] < b.o[j]), None)
            if k is not None and k != last and b.c[i] > b.o[k]:
                zones.append([b.l[k], b.o[k], b.h[k:i + 1].max(), i]); last = k
    return out


def fib_pullback(b: Bars, near=0.70, far=0.79, min_atr=3.0, stop_at="zone", target="high", wait=30, bos=True, body=0.5):
    """Videos 4, 13 and the Fibonacci video: ONE tool. near/far = how much of the rise is given back (0.70 = 70%)."""
    out, tops = [], b.swing_highs()
    for x, p in enumerate(tops):
        q = max(0, p - 75); q += int(b.l[q:p + 1].argmin())
        H, L = b.h[p], b.l[q]
        size = H - L
        if q == p or H < b.h[q:p + 1].max() or size < min_atr * b.atr[p]:
            continue
        if bos and not any(b.h[t] < H for t in tops[max(0, x - 6):x] if t + 3 < p):
            continue                                                # needs an older top that this move broke
        hi, lo = H - near * size, H - far * size
        for i in range(p + 3, min(p + 3 + wait, len(b))):
            if b.h[i] > H or b.c[i] < L:
                break
            if b.l[i] <= hi and b.green(i, body) and b.c[i] >= lo:
                stop = (lo if stop_at == "zone" else L) - 0.1 * b.atr[i]
                out.append((i, stop, H if target == "high" else ("R", 2.0)))
                break
    return out


def fair_value_gap(b: Bars, min_gap=0.5, wait=40):
    """Video 5, type 1. Candle 3 closes inside candle 2's upper wick; buy when price returns to the middle of the gap."""
    out = []
    for i in range(20, len(b) - 1):
        bot, top = b.h[i - 2], b.l[i]
        if top - bot < min_gap * b.atr[i - 2] or not b.c[i - 1] <= b.c[i] <= b.h[i - 1]:
            continue
        for j in range(i + 1, min(i + 1 + wait, len(b))):
            if b.c[j] < bot:
                break
            if b.l[j] <= (bot + top) / 2 and b.c[j] > b.o[j]:
                out.append((j, bot - 0.2 * b.atr[j], ("R", 2.0)))
                break
    return out


def breakout_retest(b: Bars, big=2.0, wait=20):
    """Video 7. Never buy the big breakout candle; buy when price comes back to the gap and holds the old level."""
    out, tops, x = [], b.swing_highs(), 0
    for i in range(20, len(b) - 1):
        while x < len(tops) and tops[x] + 3 < i:
            x += 1
        if not x:
            continue
        level = b.h[tops[x - 1]]
        if not (b.c[i - 1] <= level < b.c[i]) or b.h[i] - b.l[i] < big * b.atr[i - 1] or b.l[i + 1] <= b.h[i - 1]:
            continue
        for j in range(i + 2, min(i + 2 + wait, len(b))):
            if b.c[j] < level:
                break
            if b.l[j] <= b.l[i + 1] and b.c[j] > b.o[j]:
                out.append((j, min(level, b.h[i - 1]) - 0.2 * b.atr[j], ("R", 2.0)))
                break
    return out


def sweep(b: Bars, past=0.1, back=3, give=0.3):
    """Video 10. Price dips under a key low, closes back above it, turns up, pulls back a little: buy."""
    out, prev = [], None
    for a, z in b.days():
        f = a + int(np.searchsorted(b.mins[a:z], 615))
        levels = [(a, prev)] if prev is not None else []
        if f < z:
            levels.append((f, b.l[a:f].min() if f > a else np.nan))
        for start, level in levels:
            i = start
            while i < z:
                if not b.l[i] < level - past * b.atr[i]:
                    i += 1; continue
                r = next((j for j in range(i, min(i + back + 1, z)) if b.c[j] > level), None)
                if r is None:
                    break                                           # stayed outside: a real break, leave it alone
                tip, ref = b.l[i:r + 1].min(), b.h[max(a, i - 3):r + 1].max()
                q = next((j for j in range(r + 1, min(r + 11, z)) if b.c[j] > ref), None)
                if q is not None:
                    peak = b.h[q]
                    for j in range(q + 1, min(q + 11, z)):
                        if b.c[j] < level:
                            break
                        if b.l[j] <= peak - give * (peak - tip) and b.c[j] > b.o[j]:
                            out.append((j, tip - 0.1 * b.atr[j], ("R", 2.0)))
                            break
                        peak = max(peak, b.h[j])
                break                                               # one try per level per day
        prev = b.l[a:z].min()
    return out


def value_band(b: Bars, vol=None, wait=12, start=585, r=2.0):
    """Guide PDF, video 2. Band = average of the day's candle highs / lows so far. Break above it, come back, hold, buy."""
    out = []
    for a, z in b.days():
        k = np.arange(1, z - a + 1)
        top, bot = np.cumsum(b.h[a:z]) / k, np.cumsum(b.l[a:z]) / k
        i = a + 1
        while i < z:
            j = i - a
            if b.mins[i] < start or not (b.c[i] > top[j] and b.c[i - 1] <= top[j - 1]) or (vol is not None and vol[i] < 1.5 * vol[a:i].mean()):
                i += 1; continue
            q = i + 1
            while q < min(i + 1 + wait, z) and b.c[q] >= bot[q - a]:
                if b.l[q] <= top[q - a] < b.c[q] and b.c[q] > b.o[q]:
                    out.append((q, bot[q - a] - 0.1 * b.atr[q], ("R", r)))
                    break
                q += 1
            i = q + 1
    return out


def bollinger_rsi(b: Bars, n=20, k=2.0, low=30.0):
    """Guide PDF, video 3. RSI under 30 and the candle goes under the lower band: buy, target the upper band."""
    s = pd.Series(b.c).rolling(n); mid, sd = s.mean().to_numpy(), s.std(ddof=0).to_numpy()
    hit = (b.rsi < low) & (b.l < mid - k * sd)
    return [(i, b.l[i] - 0.1 * b.atr[i], mid[i] + k * sd[i]) for i in np.flatnonzero(hit & ~np.r_[False, hit[:-1]]) if i > 60]


def _day_mean(b: Bars):
    """The day's average price so far (typical price; an index has no volume) and its spread."""
    tp, mean, sd = (b.h + b.l + b.c) / 3, np.empty(len(b)), np.empty(len(b))
    for a, z in b.days():
        k = np.arange(1, z - a + 1); m = np.cumsum(tp[a:z]) / k
        mean[a:z], sd[a:z] = m, np.sqrt(np.maximum(np.cumsum((tp[a:z] - tp[a]) ** 2) / k - (m - tp[a]) ** 2, 0))
    return mean, sd


def amd(b: Bars, box=12, tight=4.0, second=False):
    """Videos 4 and 6. Quiet box, fake move under it, strong move out of the top. second=True waits for the come-back."""
    out, hi, lo = [], _roll(b.h, box, "max"), _roll(b.l, box, "min")
    i, n = box + 14, len(b)
    while i < n:
        a = b.atr[i - 1]
        if not (hi[i] - lo[i] < tight * a and b.l[i] < lo[i] - 0.1 * a and b.day[i] == b.day[i - box]):
            i += 1; continue
        top, bot, end = hi[i], lo[i], i + 1
        back = next((j for j in range(i, min(i + 7, n)) if b.c[j] > bot), None)
        if back is not None:
            go = next((j for j in range(back, min(back + 13, n)) if b.c[j] > top and b.green(j)), None)
            dip = b.l[i:(go or back) + 1].min(); end = (go or back) + 1
            if go is not None and not second:
                out.append((go, dip - 0.1 * a, ("R", 2.0)))
            elif go is not None:
                peak = b.h[go]
                for j in range(go + 1, min(go + 25, n)):
                    if b.c[j] < dip:
                        break
                    if b.l[j] <= (peak + dip) / 2 and b.c[j] > b.o[j]:
                        out.append((j, dip - 0.1 * a, peak)); end = j + 1; break
                    peak = max(peak, b.h[j])
        i = end
    return out


def divide_26(b: Bars, by=2.6, big=6.0, wait=75):
    """Video 5, upside down: a big rise from L to H marks a buy zone at L - (H - L) / 2.6."""
    out, tops = [], b.swing_highs()
    for p in tops:
        q = max(0, p - 40); q += int(b.l[q:p + 1].argmin())
        size = b.h[p] - b.l[q]
        if q == p or b.h[p] < b.h[q:p + 1].max() or size < big * b.atr[p]:
            continue
        zone = b.l[q] - size / by
        for i in range(p + 3, min(p + 3 + wait, len(b))):
            if b.h[i] > b.h[p] or b.c[i] < zone - 0.5 * b.atr[i]:
                break
            if b.l[i] <= zone < b.c[i] and b.c[i] > b.o[i]:
                out.append((i, zone - 0.5 * b.atr[i], ("R", 2.0))); break
    return out


def orb_filters(b: Bars, minutes=15, market=None):
    """Video 9. First-15-minute breakout with the day's average price and the 9 EMA on its side."""
    out, (mean, _), e = [], _day_mean(b), ema(b.c, 9)
    for a, z in b.days():
        f = a + int(np.searchsorted(b.mins[a:z], 555 + minutes))
        if b.mins[a] != 555 or f == a:
            continue
        hi = b.h[a:f].max()
        i = next((j for j in range(f, z) if b.c[j] > hi), None)
        if i is not None and b.c[i] > mean[i] and e[i] > e[i - 1] and mean[i] > mean[i - 1] and (market is None or market[i]):
            out.append((i, b.l[i], None))
    return out


def good_retest(b: Bars, away=2.0, wait=30):
    """Video 10. Full close above the level, fast away, slow back, then a rejection candle at the level."""
    out, tops, x, busy = [], b.swing_highs(), 0, -1
    for i in range(20, len(b) - 1):
        while x < len(tops) and tops[x] + 3 < i:
            x += 1
        if not x or i <= busy:
            continue
        level = b.h[tops[x - 1]]
        if not (b.c[i - 1] <= level < b.c[i] and b.green(i, 0.5)):
            continue
        for j in range(i + 1, min(i + 1 + wait, len(b))):
            if b.c[j] < level:
                busy = j; break
            if b.l[j] <= level + 0.1 * b.atr[j]:
                busy = j
                pk = i + int(b.h[i:j].argmax()); up, dn = pk - i + 1, j - pk
                size = b.h - b.l
                if (up <= 6 and b.h[pk] - level >= away * b.atr[i - 1] and dn > up and size[pk + 1:j + 1].mean() < size[i:pk + 1].mean()
                        and min(b.o[j], b.c[j]) - b.l[j] >= abs(b.c[j] - b.o[j])):
                    out.append((j, b.l[j] - 0.1 * b.atr[j], ("R", 2.0)))
                break
    return out


def _value_area(b: Bars, a, z, share=0.70, bins=40):
    """Price zone where the day spent 70% of its time: (bottom, middle, top)."""
    lo, hi = b.l[a:z].min(), b.h[a:z].max()
    if hi <= lo:
        return None
    edge = np.linspace(lo, hi, bins + 1)
    use = np.array([((b.l[a:z] < edge[k + 1]) & (b.h[a:z] > edge[k])).sum() for k in range(bins)], float)
    i = j = int(np.flatnonzero(use == use.max()).mean().round()); mid = i
    while use[i:j + 1].sum() < share * use.sum():
        left, right = use[i - 1] if i else -1, use[j + 1] if j < bins - 1 else -1
        if left > right: i -= 1
        elif right > left: j += 1
        else: i, j = max(i - 1, 0), min(j + 1, bins - 1)
    return edge[i], (edge[mid] + edge[mid + 1]) / 2, edge[j + 1]


def value_area(b: Bars, kind="out", share=0.70):
    """Video 15, auction idea. out: price stays above yesterday's area. in: price falls under it and comes back."""
    out, days = [], b.days()
    for (pa, pz), (a, z) in zip(days, days[1:]):
        v = _value_area(b, pa, pz, share)
        if v is None:
            continue
        bot, mid, top = v
        f = a + int(np.searchsorted(b.mins[a:z], 570))
        for i in range(max(f, a + 1), z):
            if kind == "out" and b.c[i - 1] > top and b.c[i] > top:
                out.append((i, top - 0.5 * b.atr[i], ("R", 2.0))); break
            if kind == "in" and b.c[i - 1] < bot < b.c[i] < mid:
                out.append((i, b.l[a:i + 1].min() - 0.1 * b.atr[i], mid)); break
    return out


def mean_return(b: Bars, k=2.0):
    """Video 15, VWAP reversion: far under the day's average price, first green candle, target the average."""
    mean, sd = _day_mean(b)
    hit = (b.l < mean - k * sd) & (b.c > b.o) & (b.mins >= 585) & (b.c < mean)
    return [(i, b.l[i - 2:i + 1].min() - 0.1 * b.atr[i], mean[i]) for i in np.flatnonzero(hit & ~np.r_[False, hit[:-1]]) if i > 20]


def trend_line(b: Bars, wait=60):
    """Video 15. Line through the last two rising lows; price touches it a third time and closes green above it."""
    out, lows, x = [], b.flip().swing_highs(), 0
    done = -1
    for i in range(30, len(b)):
        while x < len(lows) and lows[x] + 3 < i:
            x += 1
        if x < 2 or x == done:
            continue
        p, q = lows[x - 2], lows[x - 1]
        if b.l[q] <= b.l[p] or i - q > wait:
            continue
        line = b.l[q] + (b.l[q] - b.l[p]) / (q - p) * (i - q)
        if b.c[i] < line:
            done = x
        elif b.l[i] <= line and b.c[i] > b.o[i]:
            out.append((i, line - 0.5 * b.atr[i], ("R", 2.0))); done = x
    return out


def _big_lows(b: Bars, step: int, k=3, early=0):
    """Turning lows on candles made of `step` small ones: (price, small candle from which it is known, big ATR there)."""
    size = int(np.median(np.diff(b.mins)[np.diff(b.mins) > 0])) if len(b) > 1 else 5
    key = b.day * 10000 + (b.mins - 555) // (size * step)
    end = np.flatnonzero(np.r_[np.diff(key) != 0, True]); start = np.r_[0, end[:-1] + 1]
    lo, hi = np.minimum.reduceat(b.l, start), np.maximum.reduceat(b.h, start)
    a, n, ok = atr(hi, lo, b.c[end]), len(end), np.ones(len(end), bool); ok[:k] = ok[n - k:] = False
    for j in range(1, k + 1):
        ok &= (lo < np.roll(lo, j)) & (lo < np.roll(lo, -j))
    return [(lo[p], end[p + k - early] + 1, a[p]) for p in np.flatnonzero(ok)]


def dominance(b: Bars, step=3, body=0.6, near=0.3, early=0):
    """Reel 3. Green candle with almost no lower wick at a support marked on a bigger candle. early > 0 is cheating, for tests only."""
    out, lows, x, last = [], _big_lows(b, step, early=early), 0, -99
    rng = b.h - b.l
    good = (b.c > b.o) & (rng > 0) & (b.c - b.o >= body * rng) & (b.o - b.l <= 0.1 * rng)
    for i in np.flatnonzero(good):
        while x < len(lows) and lows[x][1] <= i:
            x += 1
        for level, _, a in lows[max(0, x - 3):x][::-1]:
            if abs(b.l[i] - level) <= near * a and b.c[i] > level and i - last > step:
                out.append((int(i), level - 0.5 * a, ("R", 2.0))); last = i
                break
    return out


def trend_pullback(b: Bars, low=40.0, stop=0.25, target=0.40):
    """Reel 9, as shown on its screen. 50 EMA over 200 EMA, RSI comes back over 40, market is moving more than usual."""
    f, s = ema(b.c, 50), ema(b.c, 200)
    r = b.rsi if b.sign == 1 else rsi(b.c)
    busy = b.atr > pd.Series(b.atr).rolling(100).mean().to_numpy()
    ix = np.flatnonzero((f > s) & (r > low) & (np.r_[0, r[:-1]] <= low) & busy)
    return [(int(i), b.c[i] - abs(b.c[i]) * stop / 100, ("R", target / stop)) for i in ix if i > 200]


def opening_range(b: Bars, minutes=15):
    """Book: opening range breakout (Crabel). Stop on the other side, out at the end of the day. No volume check."""
    out = []
    for a, z in b.days():
        f = a + int(np.searchsorted(b.mins[a:z], 555 + minutes))
        if b.mins[a] != 555 or f == a:
            continue
        hi, lo = b.h[a:f].max(), b.l[a:f].min()
        i = next((j for j in range(f, z) if b.c[j] > hi), None)
        if i is not None:
            out.append((i, lo, None))
    return out


def ema_two_line(b: Bars, fast=8, slow=27, adx_min=25.0):
    """Video 1. 15-minute cross in the direction of the 1-hour lines (Nifty has too few full 4-hour candles)."""
    f, s = ema(b.c, fast), ema(b.c, slow)
    hour = b.day * 100 + (b.mins - 555) // 60
    end = np.flatnonzero(np.r_[np.diff(hour) != 0, True])           # last candle of each hour
    hf, hs = ema(b.c[end], fast), ema(b.c[end], slow)
    k = np.searchsorted(end, np.arange(len(b)), side="right") - 1   # newest FINISHED hour at each candle
    up = np.where(k >= 0, hf[np.maximum(k, 0)] > hs[np.maximum(k, 0)], False)
    return [(i, b.l[i - 9:i + 1].min(), ("R", 2.0)) for i in range(slow * 4, len(b))
            if f[i] > s[i] and f[i - 1] <= s[i - 1] and up[i] and b.adx[i] > adx_min]


def _candle(b: Bars, kind: str, wick=2.0, body=0.6):
    out = []
    for i in range(20, len(b) - 1):
        o, h, l, c = b.o[i], b.h[i], b.l[i], b.c[i]
        bd, s = abs(c - o), i
        if kind == "hammer":
            hit = bd > 0 and min(o, c) - l >= wick * bd and h - max(o, c) < bd
        elif kind == "soldiers":
            s = i - 2
            hit = all(b.green(j, body) for j in (s, s + 1, i)) and b.c[s] < b.c[s + 1] < c
        else:
            hit = b.green(i, 0.95 if body == 0.6 else body) and h - l > 1.5 * b.atr[i - 1]
        if hit and b.c[s - 1] < b.c[s - 6] and b.c[i + 1] > h:      # after a 5-candle fall; next candle agrees
            out.append((i + 1, b.l[s:i + 1].min() - 0.1 * b.atr[i], ("R", 2.0)))
    return out


def hammer(b, wick=2.0): return _candle(b, "hammer", wick)
def soldiers(b, body=0.6): return _candle(b, "soldiers", body=body)
def marubozu(b, body=0.95): return _candle(b, "marubozu", body=body)


# ---------------- daily setups from the books ----------------
def d_ema(b, fast=9, slow=21):
    f, s, m = ema(b.c, fast), ema(b.c, slow), ema(b.c, 50)
    return [(i, b.c[i] - 2 * b.atr[i], None) for i in range(60, len(b))
            if f[i] > s[i] and f[i - 1] <= s[i - 1] and b.c[i] > m[i] and b.adx[i] > 25]


def d_breakout(b, n=20):
    hi = _roll(b.h, n, "max")
    return [(i, b.c[i] - 2 * b.atr[i], None) for i in range(60, len(b)) if b.c[i] > hi[i] and b.c[i - 1] <= hi[i - 1]]


def d_pullback(b, n=21):
    e, m = ema(b.c, n), ema(b.c, 50)
    return [(i, b.l[i - 2:i + 1].min(), None) for i in range(60, len(b))
            if e[i] > e[i - 5] and e[i] > m[i] and b.l[i - 1] <= e[i - 1] + 0.25 * b.atr[i] and b.c[i] > b.h[i - 1] and b.c[i] > e[i]]


def d_box(b, n=15, tight=4.0):
    hi, lo = _roll(b.h, n, "max"), _roll(b.l, n, "min")
    return [(i, (hi[i] + lo[i]) / 2, None) for i in range(60, len(b)) if hi[i] - lo[i] < tight * b.atr[i - 1] and b.c[i] > hi[i]]


def d_support(b, n=20, low=35.0):
    lo, hi = _roll(b.l, n, "min"), _roll(b.h, n, "max")
    return [(i, lo[i] - 0.5 * b.atr[i], hi[i]) for i in range(60, len(b))
            if abs(b.l[i] - lo[i]) < 0.5 * b.atr[i] and b.c[i] > max(b.o[i], lo[i]) and b.rsi[i] < low and b.adx[i] < 20]


def d_band(b, n=20, k=2.0):
    s = pd.Series(b.c).rolling(n); mid, sd = s.mean().to_numpy(), s.std().to_numpy()
    return [(i, b.c[i] - 1.5 * b.atr[i], mid[i]) for i in range(60, len(b))
            if b.c[i - 1] < mid[i - 1] - k * sd[i - 1] and mid[i] - k * sd[i] < b.c[i] < mid[i] and b.adx[i] < 20]


def d_false_break(b, n=20):
    lo, hi = _roll(b.l, n, "min"), _roll(b.h, n, "max")
    return [(i, b.l[i] - 0.1 * b.atr[i], (lo[i] + hi[i]) / 2) for i in range(60, len(b)) if b.l[i] < lo[i] < b.c[i]]


def d_dip(b, low=10.0):
    r, m = rsi(b.c, 2), pd.Series(b.c).rolling(200).mean().to_numpy()
    return [(i, b.c[i] - 2 * b.atr[i], None) for i in range(200, len(b)) if b.c[i] > m[i] and r[i] < low]


def d_squeeze(b, n=20):
    s = pd.Series(b.c).rolling(n); mid, sd = s.mean().to_numpy(), s.std().to_numpy()
    low = pd.Series(sd).rolling(120).min().to_numpy()
    return [(i, mid[i], None) for i in range(145, len(b)) if (sd[i - 5:i] <= low[i - 5:i]).any() and b.c[i] > mid[i] + 2 * sd[i]]


def d_divergence(b, n=20):
    lo, out, last = _roll(b.l, n, "min"), [], None
    for i in range(60, len(b)):
        if b.l[i] < lo[i]:
            if last is not None and 5 <= i - last <= 40 and b.l[i] < b.l[last] and b.rsi[i] > b.rsi[last] + 2 and b.c[i] > b.o[i]:
                out.append((i, b.l[i] - 0.1 * b.atr[i], ("R", 2.0)))
            if last is None or i - last >= 5:
                last = i
    return out


# ---------------- early exits: True = leave at the next open ----------------
def x_ema(b, fast=9, slow=21): return ema(b.c, fast) < ema(b.c, slow)
def x_video1(b): return x_ema(b, 8, 27)
def x_low10(b): return b.c < np.nan_to_num(_roll(b.l, 10, "min"), nan=-1e18)
def x_ema21(b): return b.c < ema(b.c, 21)
def x_sma5(b): return b.c > np.nan_to_num(pd.Series(b.c).rolling(5).mean().to_numpy(), nan=1e18)
def x_mid(b): return b.c < np.nan_to_num(pd.Series(b.c).rolling(20).mean().to_numpy(), nan=-1e18)


# ---------------- PDF setups, added 1 January 2027 ----------------
def _use(b: Bars, a, z, bins=40):
    """Time spent at each price of one day (the index has no volume). Returns price edges and counts."""
    lo, hi = b.l[a:z].min(), b.h[a:z].max()
    if hi <= lo:
        return None
    edge = np.linspace(lo, hi, bins + 1)
    return edge, np.array([((b.l[a:z] < edge[k + 1]) & (b.h[a:z] > edge[k])).sum() for k in range(bins)], float)


def _turn_up(b: Bars, i):
    """Candle i is green and closes above the high of the candle before it."""
    return b.c[i] > b.o[i] and b.c[i] > b.h[i - 1]


def box_dip(b: Bars, minutes=30, r=2.0):
    """Trade Inn 1. First close outside the opening box sets the side for the day. Buy after the first dip, stop under the box."""
    out, sizes = [], []
    for a, z in b.days():
        f = a + int(np.searchsorted(b.mins[a:z], 555 + minutes))
        if b.mins[a] != 555 or f == a or f >= z:
            continue
        hi, lo = b.h[a:f].max(), b.l[a:f].min()
        wide = len(sizes) >= 10 and hi - lo > 2 * np.mean(sizes[-10:])
        sizes.append(hi - lo)
        i = next((j for j in range(f, z) if b.c[j] > hi or b.c[j] < lo), None)
        if wide or i is None or b.c[i] < lo:
            continue
        dip = False
        for j in range(i + 1, z):
            if b.c[j] < lo:
                break
            if dip and b.c[j] > b.o[j]:
                out.append((j, lo, ("R", r))); break
            dip = dip or b.c[j] < b.o[j]
    return out


def ema_filters(b: Bars, fast=20, slow=50, adx_min=25.0, trend=200, stop=1.5):
    """Trade Inn 2. 20/50 EMA cross + strong trend (ADX) + bigger trend. 200 EMA on 15 minutes is close to the 50 EMA on 1 hour."""
    f, s, t = ema(b.c, fast), ema(b.c, slow), ema(b.c, trend)
    ix = np.flatnonzero((f > s) & (np.r_[0, f[:-1]] <= np.r_[0, s[:-1]]) & (b.adx >= adx_min) & (b.c > t))
    return [(int(i), b.c[i] - stop * b.atr[i], ("R", 2.0)) for i in ix if i > 2 * trend]


def shape_pb(b: Bars, thin=0.30):
    """Trade Inn 3. P day (busiest price in the top third): buy when price falls into the thin part below and comes back out.
    b day (busiest price in the bottom third): buy when price breaks up through the thin part above."""
    out, days = [], b.days()
    for (pa, pz), (a, z) in zip(days, days[1:]):
        u = _use(b, pa, pz)
        if u is None:
            continue
        edge, use = u; n = len(use); m = int(np.flatnonzero(use == use.max()).mean().round()); poc = (edge[m] + edge[m + 1]) / 2
        low = use < thin * use.max()
        if m >= 2 * n / 3:
            k = 0
            while k < m and low[k]: k += 1
            if not k:
                continue
            top = edge[k]
            i = next((j for j in range(a + 1, z) if b.c[j - 1] <= top < b.c[j]), None)
            if i is not None and b.l[a:i + 1].min() > edge[0] - b.atr[i]:
                out.append((i, min(edge[0], b.l[a:i + 1].min()) - 0.1 * b.atr[i], poc))
        elif m < n / 3:
            k = n
            while k > m + 1 and low[k - 1]: k -= 1
            if k == n:
                continue
            i = next((j for j in range(a + 1, z) if b.c[j - 1] <= edge[n] < b.c[j]), None)
            if i is not None:
                out.append((i, edge[k] - 0.1 * b.atr[i], ("R", 2.0)))
    return out


def poc_bias(b: Bars, r=4.0, hour=60):
    """Trade Inn 4. Price above yesterday's busiest price: buy only, when it comes back to the first hour's busiest price."""
    out, days = [], b.days()
    for (pa, pz), (a, z) in zip(days, days[1:]):
        v = _value_area(b, pa, pz)
        f = a + int(np.searchsorted(b.mins[a:z], 555 + hour))
        if v is None or f - a < 3 or f >= z:
            continue
        w = _value_area(b, a, f)
        if w is None:
            continue
        i = next((j for j in range(f, z) if b.c[j] > v[1] and b.l[j] <= w[1] < b.c[j]), None)
        if i is not None:
            out.append((i, w[0] - 0.1 * b.atr[i], ("R", r)))
    return out


def fib_yesterday(b: Bars, near=0.5, far=0.618, r=2.0):
    """Trade Inn 6. In a rising market, yesterday's range: buy when price dips into the 0.5 to 0.618 zone and closes back out."""
    out, days, t = [], b.days(), ema(b.c, 200)
    for (pa, pz), (a, z) in zip(days, days[1:]):
        hi, lo = b.h[pa:pz].max(), b.l[pa:pz].min()
        top, bot = hi - near * (hi - lo), hi - far * (hi - lo)
        if a < 400 or b.c[a - 1] <= t[a - 1]:
            continue
        i = next((j for j in range(a + 1, z) if b.l[a:j + 1].min() <= top and b.c[j] > top and b.c[j - 1] <= top), None)
        if i is not None:
            out.append((i, min(bot, b.l[a:i + 1].min()) - 0.1 * b.atr[i], ("R", r)))
    return out


def yday_trap(b: Bars, skip=0.2):
    """Stock Learners 1. Price goes under yesterday's low, a green candle forms, the next candle passes its high: buy."""
    out, prev = [], None
    for a, z in b.days():
        if prev is not None:
            for i in range(a + 2, z):
                g = i - 1
                if b.l[g] < prev and b.c[g] > b.o[g] and b.h[i] > b.h[g]:
                    goal = b.h[a:g].max()
                    if b.c[i] - b.l[g] <= skip / 100 * abs(b.c[i]) and b.l[g] <= b.l[a:g].min():
                        out.append((i, min(b.l[g], b.l[i]) - 0.02 * b.atr[i], goal))
        prev = b.l[a:z].min()
    return out


def second_turn(b: Bars, level=True, wait=40, k=3):
    """Stock Learners 2. Falling market reaches an old turning level. Ignore the first turn up, wait until its low breaks, buy the second."""
    H, L = [int(x) for x in b.swing_highs(k)], [int(x) for x in b.flip().swing_highs(k)]
    ev = sorted([(p + k, "H", p) for p in H] + [(p + k, "L", p) for p in L])
    hs, ls, out, st, n, e = [], [], [], None, len(b), 0
    for i in range(n):
        while e < len(ev) and ev[e][0] <= i:
            (hs if ev[e][1] == "H" else ls).append(ev[e][2]); e += 1
        if len(hs) < 3 or len(ls) < 3:
            continue
        up = b.l[ls[-1]] > b.l[ls[-2]] and b.c[i] > b.h[hs[-1]] and hs[-1] > ls[-2]
        if st is None:
            if not (up and b.h[hs[-1]] < b.h[hs[-2]] and b.l[ls[-2]] < b.l[ls[-3]]):
                continue
            x = b.l[ls[-2]]
            old = [q for q in ls[-200:-2] if abs(b.l[q] - x) <= 0.5 * b.atr[i] and b.h[q:q + 40].max() - b.l[q] >= 3 * b.atr[q]]
            if not level or old:
                st = {"low": b.l[ls[-1]], "at": i, "first": ls[-2], "trap": False}
        else:
            if i - st["at"] > wait:
                st = None
            elif not st["trap"]:
                st["trap"] = b.l[i] < min(st["low"], b.l[st["first"]])
            elif up and ls[-2] >= st["at"] - k:
                tip = b.l[st["first"]:i + 1].min(); stop = tip - 0.1 * b.atr[i]
                goals = [b.h[q] for q in hs[-30:] if b.h[q] >= b.c[i] + 2 * (b.c[i] - stop)]
                if goals:
                    out.append((i, stop, min(goals)))
                st = None
    return out


def big_candle(b: Bars, near=0.30, far=0.50, n=20):
    """Stock Learners 4. One candle before 10:00 covers the range of 20 candles. Buy the 30% to 50% dip when it turns up."""
    out = []
    top, bot = _roll(b.h, n, "max"), _roll(b.l, n, "min")
    for a, z in b.days():
        for i in range(a, z):
            if b.mins[i] >= 600:
                break
            size = b.h[i] - b.l[i]
            if i > n and b.c[i] > b.o[i] and size >= top[i] - bot[i]:
                for j in range(i + 1, min(i + 25, z)):
                    dip = (b.h[i:j + 1].max() - b.l[i + 1:j + 1].min()) / size
                    if dip > far + .1:
                        break
                    if dip >= near and _turn_up(b, j):
                        out.append((j, b.l[i + 1:j + 1].min() - 0.1 * b.atr[j], ("R", 3.0))); break
                break
    return out


def gap_plan(b: Bars, small=0.15, big=0.60):
    """Stock Learners 5. Small gap up: the old high above is the target. Buy the first dip that turns up."""
    out, days = [], b.days()
    highs = [b.h[a:z].max() for a, z in days]
    for d in range(1, len(days)):
        a, z = days[d]
        gap = (b.o[a] - b.c[a - 1]) / abs(b.c[a - 1]) * 100
        roof = [x for x in highs[max(0, d - 10):d] if x > b.o[a]]
        if not small <= gap <= big or not roof:
            continue
        i = next((j for j in range(a + 2, z) if (b.c[a:j] < b.o[a:j]).any() and _turn_up(b, j)), None)
        if i is not None and b.c[i] < min(roof):
            out.append((i, b.l[a:i + 1].min() - 0.1 * b.atr[i], min(roof)))
    return out


def week_trap(b: Bars, n=20, r=2.0):
    """Stock Learners 6. Price goes under last week's low, then the biggest green candle in 20 candles, then its high breaks: buy."""
    week = np.asarray(b.ts.isocalendar().year * 100 + b.ts.isocalendar().week)
    cut = np.r_[0, np.flatnonzero(np.diff(week)) + 1, len(b)]
    out = []
    body = b.c - b.o; most = _roll(abs(body), n, "max")
    for w in range(1, len(cut) - 1):
        low, tries = b.l[cut[w - 1]:cut[w]].min(), 0
        a, z = cut[w], cut[w + 1]; seen = False
        for i in range(a + 1, z):
            seen = seen or b.l[i - 1] < low
            g = i - 1
            if seen and g > n and body[g] > 0 and body[g] >= most[g] and b.c[g] < low + 3 * b.atr[g] and b.h[i] > b.h[g] and b.day[i] == b.day[g]:
                out.append((i, b.l[a:i + 1].min() - 0.1 * b.atr[i], ("R", r))); tries += 1; seen = False
                if tries == 2:
                    break
    return out


# ---------------- reel setups, added 1 January 2027: liquidity sweep (Amit Das) and six Apollo reels ----------------
def _ranges(b: Bars, tol=0.5, look=80, tall=3.0, k=3):
    """A range: two confirmed lows at almost the same price with a clear top between them.
    Returns (candle from which it is known, first low, second low, floor, roof)."""
    out, lows = [], b.flip().swing_highs(k)
    for x in range(1, len(lows)):
        q = int(lows[x])
        for p in lows[max(0, x - 6):x][::-1]:
            p = int(p)
            if q - p > look:
                break
            a, floor = b.atr[q], min(b.l[p], b.l[q])
            roof = b.h[p:q + 1].max()
            if abs(b.l[p] - b.l[q]) <= tol * a and roof - floor >= tall * a and b.c[p:q + 1].min() >= floor and p > 60:
                out.append((q + k, p, q, floor, roof)); break
    return out


def _risen(b: Bars, p, floor, back=60, by=3.0):
    """Price climbed into the range: the low of the 60 candles before it is clearly under its floor."""
    return b.l[max(0, p - back):p].min() <= floor - by * b.atr[p]


def _room(b: Bars, i, stop, goal, need=2.0):
    return goal - b.c[i] >= need * (b.c[i] - stop) > 0


def sweep_shift(b: Bars, wait=30, k=3):
    """Amit Das. Wick under the last swing low, close back above it, close above the last swing high, then a higher low that turns up."""
    out, lows, highs, x, y, i, n = [], b.flip().swing_highs(k), b.swing_highs(k), 0, 0, 60, len(b)
    while i < n:
        while x < len(lows) and lows[x] + k <= i: x += 1
        while y < len(highs) and highs[y] + k <= i: y += 1
        if not x or not y or not b.l[i] < b.l[lows[x - 1]] < b.c[i]:
            i += 1; continue
        tip, top, broke, red, end = b.l[i], b.h[highs[y - 1]], False, False, i + 1
        for j in range(i + 1, min(i + 1 + wait, n)):
            end = j + 1
            if b.c[j] < tip:                                        # breakdown: no trade
                break
            if not broke:
                broke = b.c[j] > top
            elif red and _turn_up(b, j) and b.l[j - 1] > tip:
                out.append((j, tip - 0.1 * b.atr[j], ("R", 2.0))); break
            else:
                red = red or b.c[j] < b.o[j]
        i = end
    return out


def range_sweep(b: Bars, tol=0.5, wait=60, need=2.0):
    """Apollo, pick your entry. In a rising market, never buy the middle: buy when a wick goes under the floor and closes back inside."""
    out = []
    for at, p, q, floor, roof in _ranges(b, tol):
        if not _risen(b, p, floor):
            continue
        for i in range(at, min(at + wait, len(b))):
            if b.c[i] < floor or b.c[i] > roof:
                break
            if b.l[i] < floor:
                stop = b.l[i] - 0.1 * b.atr[i]
                if _room(b, i, stop, roof, need):
                    out.append((i, stop, roof))
                break
    return out


def _fall_and_back(b: Bars, at, floor, wait, back):
    """First close under the floor, then the first close back above it: (break, back, lowest price) or None."""
    n = len(b)
    f = next((i for i in range(at, min(at + wait, n)) if b.c[i] < floor), None)
    if f is None:
        return None
    r = next((i for i in range(f + 1, min(f + 1 + back, n)) if b.c[i] > floor), None)
    return None if r is None else (f, r, b.l[f:r + 1].min())


def failed_break(b: Bars, tol=0.5, back=10, need=2.0):
    """Apollo, long or short 1, upside down. Rising market, price closes under the floor and then closes back above it: buy at once."""
    out = []
    for at, p, q, floor, roof in _ranges(b, tol):
        t = _fall_and_back(b, at, floor, 60, back) if _risen(b, p, floor) else None
        if t and _room(b, t[1], t[2] - 0.1 * b.atr[t[1]], roof, need):
            out.append((t[1], t[2] - 0.1 * b.atr[t[1]], roof))
    return out


def bear_trap(b: Bars, tol=0.5, back=10, wait=20, need=2.0):
    """Apollo, bear trap. Close under the floor, close back above it, then a come-back to the floor that holds: buy."""
    out = []
    for at, p, q, floor, roof in _ranges(b, tol):
        t = _fall_and_back(b, at, floor, 60, back)
        if not t:
            continue
        for j in range(t[1] + 1, min(t[1] + 1 + wait, len(b))):
            if b.c[j] < floor or b.c[j] > roof:
                break
            if b.l[j] <= floor + 0.2 * b.atr[j] and b.c[j] > b.o[j]:
                stop = t[2] - 0.1 * b.atr[j]
                if _room(b, j, stop, roof, need):
                    out.append((j, stop, roof))
                break
    return out


def double_retest(b: Bars, tol=0.5, wait=40, need=2.0):
    """Apollo, long or short 2, upside down. Two equal lows, close above the top between them, come back to it, rejection: buy."""
    out, n = [], len(b)
    for at, p, q, floor, neck in _ranges(b, tol):
        go = None
        for i in range(q + 1, min(at + wait, n)):
            if b.c[i] < floor:
                break
            if b.c[i] > neck:
                go = i; break
        if go is None:
            continue
        for j in range(max(go + 1, at), min(go + 1 + wait, n)):
            if b.c[j] < neck:
                break
            if b.l[j] <= neck and b.c[j] > b.o[j]:
                stop, goal = b.l[j] - 0.1 * b.atr[j], b.h[go:j].max()
                if _room(b, j, stop, goal, need):
                    out.append((j, stop, goal))
                break
    return out


def hammer_floor(b: Bars, tol=0.5, wick=2.0, wait=60, need=2.0):
    """Apollo, same hammer. A hammer counts only when it sweeps the floor of a range and the next candle closes above its high."""
    out, n = [], len(b)
    for at, p, q, floor, roof in _ranges(b, tol):
        for i in range(at, min(at + wait, n - 1)):
            if b.c[i] < floor or b.c[i] > roof:
                break
            if b.l[i] < floor:
                body, stop = abs(b.c[i] - b.o[i]), b.l[i] - 0.1 * b.atr[i]
                shape = body > 0 and min(b.o[i], b.c[i]) - b.l[i] >= wick * body and b.h[i] - max(b.o[i], b.c[i]) < body
                if shape and b.c[i + 1] > b.h[i] and _room(b, i + 1, stop, roof, need):
                    out.append((i + 1, stop, roof))
                break
    return out


def gap_sweep(b: Bars, tol=0.5, min_gap=0.5, wait=60, need=2.0):
    """Apollo, where would you short this, upside down. Roof broken with a price gap, two equal lows inside the gap,
    then one candle sweeps both lows down to the old roof and closes back above them: buy."""
    out, f, n = [], b.flip(), len(b)
    lows = f.swing_highs(3)
    for at, p, q, fl, _ in _ranges(f, tol):                         # the same range finder on the upside-down chart
        roof = -fl
        g = next((i for i in range(at, min(at + wait, n)) if b.c[i] > roof), None)
        if g is None or g + 1 >= n or not b.l[g + 1] - b.h[g - 1] >= min_gap * b.atr[g]:
            continue
        top, inside = b.l[g + 1], []
        for i in range(g + 2, min(g + 2 + wait, n)):
            if b.c[i] < roof:
                break
            inside = [int(x) for x in lows[(lows > g + 1) & (lows + 3 <= i)] if roof - 0.2 * b.atr[i] <= b.l[x] <= top]
            if len(inside) < 2 or abs(b.l[inside[-1]] - b.l[inside[-2]]) > tol * b.atr[i]:
                continue
            both = min(b.l[inside[-1]], b.l[inside[-2]])
            if b.l[i] < both < b.c[i] and b.l[i] <= roof + 0.3 * b.atr[i]:
                stop, goal = b.l[i] - 0.1 * b.atr[i], b.h[g:i].max()
                if _room(b, i, stop, goal, need):
                    out.append((i, stop, goal))
                break
    return out


def ema5_alert(b: Bars, n=5, r=2.5):
    """Reel: 5 EMA. A candle fully below the 5 EMA is the alert. Buy when the next candle closes above its high."""
    e, out = ema(b.c, n), []
    for i in range(20, len(b)):
        if b.h[i - 1] < e[i - 1] and b.day[i] == b.day[i - 1] and b.c[i] > b.h[i - 1]:
            out.append((i, min(b.l[i - 1], b.l[i]), ("R", r)))
    return out


def orb_retest(b: Bars, wait=120, tol=0.02, r=1.2, first=15):
    """Reel: 15-minute range. Close above it, come back to its top (tol, in %) within `wait` minutes, next candle closes higher."""
    out = []
    for a, z in b.days():
        f = a + int(np.searchsorted(b.mins[a:z], 555 + first))
        if b.mins[a] != 555 or f == a or f >= z:
            continue
        hi, lo = b.h[a:f].max(), b.l[a:f].min()
        near, brk = abs(hi) * tol / 100, None
        for i in range(f, z - 1):
            if brk is None:
                if b.c[i] > hi:
                    brk = i
                elif b.c[i] < lo:
                    break
                continue
            if b.mins[i] - b.mins[brk] > wait or b.c[i] < hi - near:
                break
            if b.l[i] <= hi + near and b.c[i + 1] > max(hi, b.c[i]):
                out.append((i + 1, min(b.l[max(brk + 1, i - 2):i + 2].min(), hi) - 0.05 * b.atr[i + 1], ("R", r)))
                break
    return out


def yday_pullback(b: Bars, r=2.0, near=0.25):
    """Reel: break of yesterday's high, pullback to the 9 EMA above the day's average price, green candle.
    The index has no volume, so the plain average of the day's prices stands in for VWAP."""
    e, out, ds, tp = ema(b.c, 9), [], b.days(), (b.h + b.l + b.c) / 3
    for (pa, pz), (a, z) in zip(ds, ds[1:]):
        ph, avg, brk = b.h[pa:pz].max(), np.cumsum(tp[a:z]) / np.arange(1, z - a + 1), None
        for i in range(a, z):
            if brk is None:
                if b.c[i] > ph:
                    brk = i
                continue
            if b.c[i] < ph - b.atr[i]:
                brk = None
                continue
            if b.l[i] <= e[i] + near * b.atr[i] and b.c[i] > max(e[i], avg[i - a], b.o[i], ph):
                out.append((i, min(b.l[i], b.l[i - 1]) - 0.1 * b.atr[i], ("R", r)))
                break
    return out


# key: (name, where it came from, candle size, function, early exit, two small changes for the "is it fragile?" test)
SETUPS = {
    "box": ("First-hour box, as in the video", "Video 8", "5m",
            lambda b, body=0.6, r=2.0: first_hour_box(b, 101, body, r, False), None, ({"body": 0.5}, {"body": 0.7})),
    "box2": ("First-hour box, only sideways days with room", "Video 8 + our rules", "5m", first_hour_box, None, ({"body": 0.5}, {"adx_max": 25})),
    "ob": ("Order block", "Video 6", "5m", order_block, None, ({"rise": 2.5}, {"rise": 3.5})),
    "sweep": ("Sweep entry (false breakout)", "Video 10", "5m", sweep, None, ({"past": 0.2}, {"give": 0.4})),
    "fib70": ("Fibonacci zone 0.70 to 0.79", "Video 4", "5m", fib_pullback, None, ({"near": 0.65, "far": 0.75}, {"near": 0.72, "far": 0.82})),
    "fib786": ("Fibonacci 0.786", "Fibonacci video", "5m",
               lambda b, m=0.786: fib_pullback(b, m - .02, m + .02, 6, "swing", "2R", 75, False), None, ({"m": 0.75}, {"m": 0.82})),
    "fib146": ("The 0.146 formula (0.854 pullback)", "Video 13", "5m",
               lambda b, m=0.854: fib_pullback(b, m, m + .06, 6, "swing", "2R", 75, False), None, ({"m": 0.83}, {"m": 0.88})),
    "fvg": ("Fair value gap, type 1", "Video 5", "5m", fair_value_gap, None, ({"min_gap": 0.4}, {"min_gap": 0.7})),
    "retest": ("Breakout, then wait for the pullback", "Video 7", "5m", breakout_retest, None, ({"big": 1.8}, {"big": 2.2})),
    "orb": ("Opening range, first 15 minutes", "Books", "5m", opening_range, None, ({"minutes": 30}, {"minutes": 20})),
    "vband": ("Value band, break and come back", "Guide video 2", "5m", value_band, None, ({"wait": 8}, {"wait": 18})),
    "bbrsi": ("Bollinger Bands + RSI", "Guide video 3", "5m", bollinger_rsi, None, ({"k": 1.8}, {"k": 2.2})),
    "amd": ("AMD: quiet box, fake move, real move", "Guide videos 4 and 6", "5m", amd, None, ({"box": 10}, {"box": 15})),
    "amd2": ("AMD, second chance", "Guide video 4", "5m", lambda b, box=12: amd(b, box, 4.0, True), None, ({"box": 10}, {"box": 15})),
    "div26": ("The 2.6 formula", "Guide video 5", "15m", divide_26, None, ({"by": 2.4}, {"by": 2.8})),
    "orb9": ("15-minute range with average price and 9 EMA", "Guide video 9", "5m", orb_filters, None, ({"minutes": 10}, {"minutes": 20})),
    "retest3": ("Retest with 3 good signs", "Guide video 10", "5m", good_retest, None, ({"away": 1.7}, {"away": 2.3})),
    "va_out": ("Auction: stays outside yesterday's area", "Guide video 15", "5m", value_area, None, ({"share": 0.68}, {"share": 0.75})),
    "va_in": ("Auction: comes back into yesterday's area", "Guide video 15", "5m",
              lambda b, share=0.70: value_area(b, "in", share), None, ({"share": 0.68}, {"share": 0.75})),
    "vwapr": ("Back to the day's average price", "Guide video 15", "5m", mean_return, None, ({"k": 1.8}, {"k": 2.2})),
    "tline": ("Trend line, third touch", "Guide video 15", "15m", trend_line, None, ({"wait": 45}, {"wait": 80})),
    "dom": ("Dominance candle at support or resistance", "Reel 3", "5m", dominance, None, ({"body": 0.5}, {"near": 0.4})),
    "tpull": ("Trend pullback (50/200 EMA and RSI)", "Reel 9", "5m", trend_pullback, None, ({"low": 38}, {"low": 42})),
    "ema827": ("8 EMA and 27 EMA cross", "Video 1", "15m", ema_two_line, x_video1, ({"fast": 9, "slow": 21}, {"slow": 30})),
    "hammer": ("Hammer / shooting star", "Video 3", "15m", hammer, None, ({"wick": 1.8}, {"wick": 2.5})),
    "soldiers": ("3 white soldiers / 3 black crows", "Video 3", "15m", soldiers, None, ({"body": 0.5}, {"body": 0.7})),
    "marubozu": ("Marubozu (full body candle)", "Video 3", "15m", marubozu, None, ({"body": 0.9}, {"body": 0.97})),
    "boxdip": ("Opening box, buy the first dip", "Trade Inn 1", "15m", box_dip, None, ({"minutes": 15}, {"r": 2.5})),
    "ema3": ("20/50 EMA cross with 3 filters", "Trade Inn 2", "15m", ema_filters, lambda b: x_ema(b, 20, 50), ({"adx_min": 20}, {"slow": 60})),
    "pbshape": ("P and b day shapes", "Trade Inn 3", "15m", shape_pb, None, ({"thin": 0.25}, {"thin": 0.35})),
    "pocbias": ("Yesterday's busiest price sets the side", "Trade Inn 4", "5m", poc_bias, None, ({"r": 3.0}, {"hour": 45})),
    "fibday": ("Fib zone of yesterday, 0.5 to 0.618", "Trade Inn 6", "15m", fib_yesterday, None, ({"near": 0.45}, {"r": 2.5})),
    "ydtrap": ("Yesterday's high and low trap", "Stock Learners 1", "5m", yday_trap, None, ({"skip": 0.15}, {"skip": 0.25})),
    "turn2": ("Trap: trade the second turn", "Stock Learners 2", "15m", second_turn, None, ({"wait": 30}, {"wait": 50})),
    "bigc": ("Very big morning candle", "Stock Learners 4", "5m", big_candle, None, ({"near": 0.25}, {"n": 15})),
    "gapplan": ("Small gap plan", "Stock Learners 5", "15m", gap_plan, None, ({"small": 0.10}, {"big": 0.8})),
    "wktrap": ("Trap at last week's high or low", "Stock Learners 6", "15m", week_trap, None, ({"n": 15}, {"r": 2.5})),
    "swshift": ("Liquidity sweep, then a new high and a higher low", "Reel: Amit Das", "15m", sweep_shift, None, ({"wait": 20}, {"wait": 40})),
    "rsweep": ("Range floor sweep in a rising market", "Apollo reel 2", "15m", range_sweep, None, ({"tol": 0.4}, {"tol": 0.7})),
    "failbrk": ("Failed breakout, trade back into the range", "Apollo reel 1", "15m", failed_break, None, ({"tol": 0.4}, {"tol": 0.7})),
    "btrap": ("Bear trap: break, back, retest", "Apollo reel 3", "15m", bear_trap, None, ({"tol": 0.4}, {"tol": 0.7})),
    "dtop": ("Double top or bottom, neckline retest", "Apollo reel 4", "15m", double_retest, None, ({"tol": 0.4}, {"tol": 0.7})),
    "hamfloor": ("Hammer that sweeps the range floor", "Apollo reel 5", "15m", hammer_floor, None, ({"tol": 0.4}, {"tol": 0.7})),
    "gapsweep": ("Gap, two equal lows, sweep into the old level", "Apollo reel 6", "15m", gap_sweep, None, ({"tol": 0.4}, {"tol": 0.7})),
    "ema5": ("5 EMA alert candle", "Reel: 5 EMA", "15m", ema5_alert, None, ({"n": 4}, {"n": 6})),
    "orbre": ("Opening range, wait for the retest", "Reel: 70% ORB", "15m", orb_retest, None, ({"wait": 90}, {"tol": 0.03})),
    "ydpull": ("Yesterday's high breaks, pullback to the 9 EMA", "Reel: PB strategy", "15m", yday_pullback, None, ({"r": 2.4}, {"near": 0.4})),
    "d_ema": ("9 and 21 EMA cross", "Books", "1d", d_ema, x_ema, ({"slow": 19}, {"slow": 23})),
    "d_break": ("20-day breakout", "Books", "1d", d_breakout, x_low10, ({"n": 15}, {"n": 25})),
    "d_pull": ("Pullback in a trend", "Books", "1d", d_pullback, x_ema21, ({"n": 18}, {"n": 25})),
    "d_box": ("Box breakout", "Books", "1d", d_box, None, ({"n": 12}, {"n": 20})),
    "d_sup": ("Support bounce", "Books", "1d", d_support, None, ({"n": 15}, {"n": 25})),
    "d_band": ("Bollinger band return", "Books", "1d", d_band, None, ({"n": 18}, {"n": 25})),
    "d_false": ("False breakout", "Books", "1d", d_false_break, None, ({"n": 15}, {"n": 25})),
    "d_dip": ("Dip in an uptrend", "Books", "1d", d_dip, x_sma5, ({"low": 8}, {"low": 15})),
    "d_sqz": ("Squeeze breakout", "Books", "1d", d_squeeze, x_mid, ({"n": 18}, {"n": 25})),
    "d_div": ("RSI divergence", "Books", "1d", d_divergence, None, ({"n": 15}, {"n": 25})),
}
NOT_TESTED = [
    ("Volume breakout", "Nifty index candles have no volume."),
    ("Aggressive buyers, delta levels, iceberg orders, fair value zone", "They need every trade and order. Old candles do not have that."),
    ("GEX (option hedging)", "Old option chains are not free. The Order Flow page shows it live and saves it from now on."),
    ("Earnings trend, leading sector, mega trend", "They need company facts. Use the Big reasons list on the Tools page."),
    ("25-day average dip (Kotegawa, BNF)", "It is for single stocks. We tested it on all NSE companies 2006 to 2026: about 6% a year with a 45% fall. Failed."),
    ("Index and option disagree, absorption, order walls", "They need saved option prices and order books. The Order Flow page saves them from now on."),
    ("End of a long trend, purple line", "The videos do not give exact rules."),
]
