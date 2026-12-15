"""Export our ORB settings as a TradingView Pine Script v5 strategy (free TradingView accounts can run Pine).
Results will differ a little from our engine: TradingView fills on the next bar and has its own slippage model."""
from __future__ import annotations

from .strategy import ORBConfig


def _hhmm(t: str) -> str:
    return t.replace(":", "")


def to_pine(cfg: ORBConfig, capital: float = 1_000_000) -> str:
    c = cfg
    sl_mode = {"range": 0, "points": 1, "percent": 2}[c.sl_mode]
    return f'''//@version=5
// ORB strategy exported from the ORB Trading Platform. Use on an NSE chart (e.g. NSE:NIFTY, 15m).
// Not financial advice. Results differ slightly from the platform (TradingView fills on the next bar).
strategy("ORB (exported)", overlay=true, initial_capital={capital:.0f},
     default_qty_type=strategy.fixed, default_qty_value={c.qty},
     commission_type=strategy.commission.percent, commission_value={c.commission_pct},
     slippage={int(round(c.slippage_pts))})

tz        = "Asia/Kolkata"
orSess    = "{_hhmm(c.or_start)}-{_hhmm(c.or_end)}"
tradeSess = "{_hhmm(c.or_end)}-{_hhmm(c.exit_time)}"
minRange  = input.float({c.min_range}, "Skip day if range < (pts)")
maxRange  = input.float({c.max_range}, "Skip day if range > (pts, 0 = off)")
slMode    = input.int({sl_mode}, "SL mode: 0 range, 1 points, 2 percent")
slPoints  = input.float({c.sl_points}, "SL points")
slPercent = input.float({c.sl_percent}, "SL percent")
rr        = input.float({c.rr}, "Reward : Risk")
useTarget = input.bool({str(c.use_target).lower()}, "Use target")
emaLen    = input.int({c.ema_period}, "Trend filter EMA (0 = off)")
allowLong = input.bool({str(c.allow_long).lower()}, "Allow long")
allowShort= input.bool({str(c.allow_short).lower()}, "Allow short")
exitHHMM  = {int(c.exit_time.replace(":", ""))}

var float rh = na
var float rl = na
var bool traded = false

newDay  = dayofmonth != dayofmonth[1]
inRange = not na(time(timeframe.period, orSess, tz))
inTrade = not na(time(timeframe.period, tradeSess, tz))
ema     = emaLen > 0 ? ta.ema(close, emaLen) : na

if newDay
    rh := na
    rl := na
    traded := false
if inRange
    rh := na(rh) ? high : math.max(rh, high)
    rl := na(rl) ? low : math.min(rl, low)

width   = na(rh) ? 0.0 : rh - rl
rangeOk = width >= minRange and (maxRange == 0 or width <= maxRange)
canTrade = inTrade and not traded and not na(rh) and rangeOk and strategy.position_size == 0

goLong  = canTrade and allowLong and close > rh and (emaLen == 0 or close > ema)
goShort = canTrade and allowShort and close < rl and (emaLen == 0 or close < ema)

slDist(entry, isLong) =>
    slMode == 0 ? (isLong ? entry - rl : rh - entry) : slMode == 1 ? slPoints : entry * slPercent / 100

if goLong
    d = slDist(close, true)
    strategy.entry("Long", strategy.long)
    strategy.exit("Long exit", "Long", stop=close - d, limit=useTarget ? close + rr * d : na)
    traded := true
if goShort
    d = slDist(close, false)
    strategy.entry("Short", strategy.short)
    strategy.exit("Short exit", "Short", stop=close + d, limit=useTarget ? close - rr * d : na)
    traded := true

if hour * 100 + minute >= exitHHMM
    strategy.close_all(comment="time exit")

plot(rh, "Range high", color=color.new(color.green, 30), style=plot.style_linebr)
plot(rl, "Range low", color=color.new(color.red, 30), style=plot.style_linebr)
'''
