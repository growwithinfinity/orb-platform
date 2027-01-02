# ORB Trading Platform

Opening Range Breakout (Nifty): backtest -> risk gate -> time machine -> paper (with approval) -> guarded live.

## Run (Windows)
Install Python (python.org, tick "Add python.exe to PATH"), extract the zip, double-click run.bat.
Browser opens http://127.0.0.1:8000. Keep the black window open.

## What is inside
- engine/strategy.py   ORB rules (+ optional EMA trend filter, max-range filter, no-target mode)
- engine/risk.py       Risk gate: max loss/trade, max daily loss, drawdown kill switch, lot-based sizing
- engine/executor.py   strategy + risk gate + accounting - ONE code path for backtest AND paper
- engine/backtest.py   metrics (PnL, drawdown, win rate, profit factor, avg R, costs)
- engine/timemachine.py  (A) Monte Carlo on your trades, (B) replay a planned trade across every past day
- engine/stats.py      by month / weekday / side / exit, Sharpe, t-stat (luck vs edge)
- engine/analysis.py   SL/target variant comparison, train/test (out-of-sample) split
- engine/paper.py      paper session, optional "I approve every entry" mode
- engine/journal.py    journal saved in data/journal.json
- engine/alerts.py     in-app log; Telegram / ntfy if env vars set
- engine/broker.py     PaperBroker + guarded KiteBroker (UNTESTED, OFF by default)
- tools/fetch_groww.py    download Nifty 15-minute candles from Groww's Trading API (docs-verified)
- tools/fetch_zerodha.py  same for Zerodha Kite Connect (untested)

## Real data
Upload CSV (datetime,open,high,low,close). Also accepted: unix-time column, or separate Date + Time columns.
Need at least ~1 year (200+ trading days) before trusting any result.

## Live trading
OFF. No live market-data feed is built, so the dashboard cannot send real orders. KiteBroker needs
ORB_ALLOW_LIVE=1, KITE_API_KEY, KITE_ACCESS_TOKEN and is untested. Paper trade for weeks first.

## Tests
    py -m pytest -q

## New dashboard (v6)
Left menu: Home, Data & Strategy, Market scanner, Time Machine, Paper & Risk, Journal, Alerts & Live.
Light/dark switch (sun icon, top right). Hero and market-flow animations are decorative; the heatmap, ticker and
breadth counts use real scan data only. "Export TradingView Pine Script" is on the Data & Strategy page.

## Real Upstox data (free, read-only)
1. Upstox -> account.upstox.com/developer/apps -> Analytics tab -> Generate Token (valid 1 year, cannot place orders).
2. Create a text file named `upstox_token.txt` in this folder. Paste ONLY the token in it. Never share it.
3. Run `run.bat`, open Data & Strategy, click "Fetch Upstox Nifty (2.5 yrs)".
Gives about 610 trading days of 15-minute Nifty candles, versus 55 days from Yahoo.

## Strategy Lab (new)
Page "Strategy Lab": automatic research. Every idea is judged only on data it never saw (walk-forward).
An idea passes only if it is profitable in >=3 of 4 unseen blocks and beats buy & hold on Sharpe by 0.1+.
Most ideas fail; that is the point. Stock momentum shows a survivorship-bias warning (today's stocks only).

## Paper Autopilot (new)
Page "Autopilot": follows ONLY strategies that passed the Strategy Lab, with fake money and real prices.
Starts flat on the day you press Start, so results are real forward proof. It cannot place real orders.
Checks automatically after 15:45 IST while the dashboard is open; if the PC was off it catches up the missed days
the next time you press "Check now". Kill switch pauses it at 15% paper drawdown.
Keep the same folder (the `data` folder holds its history) - do not extract a new copy over it.

## Put it on the internet for free, with a login (new)
`render.yaml` uses the free server of render.com. That server sleeps after 15 minutes without visits and wipes its disk, so
`engine/keep.py` copies the data files, Upstox token included, to a private free Postgres database (for example neon.com) and brings
them back on every start.
1. Make a free project on neon.com and copy its connection string.
2. Open https://render.com/deploy?repo=https://github.com/growwithinfinity/orb-platform
3. Fill in `DATABASE_URL` (the connection string) and `ORB_PASSWORD` (12 characters or more, your choice). Never put them in this repo.
Everyone who logs in shares the same data and Guard limits. The login lasts 30 days; a new `ORB_PASSWORD` logs everyone out. The loaded
chart comes back after a sleep; an open paper session does not. While the page is open somewhere, the site stays awake. The once-a-day fake-money race needs the site to
be opened after 15:45 IST. The copy on your own PC does not change, and the two copies do not share data.

## 20-day breakout, buy only: fake-money test (new)
`engine/follow.py`, on the Autopilot page and in the daily GitHub job. Rules frozen on 29 Dec 2026, only later signals count. The two-sided
version was tested once on older prices (Nifty 1995 to 2018, Bank Nifty 2005 to 2018, 301 trades): +0.22R a trade after costs, but it did
not clearly beat random entries and its worst fall was 15.3%, so it FAILED. Buys made money and sells lost, seen only afterwards, which
is why buy-only needs new prices. Judge it after 30 finished trades, about 3 years. Never real orders.

## Volume breakout on big stocks: fake-money test (new)
Same file and page. Old-price tests, buy only, after 0.15% a side: 45 big companies 2000 to 2023, +1.71% a trade over 1,698 trades against
+0.81% for random buys (5.9% chance of luck, the limit was 1.7%). Newer prices, 24 companies, July 2023 to June 2026: +1.07% over 123 trades
against +0.23% (18% chance of luck), and about zero in 2025-26. Not passed. The companies are today's winners, so both numbers are too good.
"Leaders" (own last year's strongest stocks) lost to an equal mix on the newer prices, so it was dropped. The 25-day dip failed.

## The "All 3 Guides" PDF (new)
- Day range (`tools.day_range`): last close x India VIX / 1600. Checked Aug 2021 to Jun 2026, 1,205 days: closed inside 85.0%, touched a line 27%.
- Value band and Bollinger + RSI (5 minutes, `setups.py`): both FAILED on Nifty 2017-2026, Bank Nifty 2021-2026 and 24 stocks 2021-2026.
  After costs, value band lost 0.46R, 0.34R and 0.30R a trade; Bollinger + RSI lost 0.95R, 0.73R and 0.74R.

## Order Flow page and guide videos 4 to 17 (new)
- Setup Tester has 9 more setups (35 in all). None passed on Nifty 2017-26, Bank Nifty 2021-26 or 24 stocks 2021-26: AMD (2 versions), 2.6 formula,
  15-minute range with filters, 3-sign retest, auction area (2 versions), back to the day's average, trend line. Before costs almost all were near zero.
- `engine/orderflow.py`: footprint and delta from a trades file, delta levels, possible iceberg rule, empty book, slippage, GEX from the Upstox option chain.
  The live part was tested with fixed examples only, not yet against live Upstox. GEX and book are saved every 5 minutes in data/flow_DATE.json
  while the software is awake. Iceberg and live footprint need a feed with every order or trade, which is not connected.
- Guard: no new trades around big news (15 minutes each side to start). Union Budget 2027 is marked expected, not announced.
- Tools: luck line, Hurst, price with volume.

## Nine reels of 31 Dec 2026 (new)
- Setup Tester has 37 setups. Dominance candle (reel 3) and trend pullback (reel 9) FAILED: Nifty 1 minute 2017-25 -0.93R and -0.31R a trade after
  costs, also on 5 minutes, Bank Nifty and 24 stocks. Reel 3 smooths prices with a centred filter, which can use future candles. Knowing the levels
  too early raised our win rate from 32% to 37%, so it helps a cheat, but does not by itself explain the reel's 87%.
- Tools: can a quick trade pay, risk report, how much to risk (half Kelly, 2% at most). Footprint: bought/sold table and absorption hints.
- Not added: the AI screenshot tool (reel 7) and the real-money bot (reel 9). This software never places real orders.

## 31 Dec 2026: every setup again, and the split with a trend rule
- All 37 setups, longest prices we have (Nifty daily 1995-2025, 5 minutes 2017-2026; Bank Nifty 2005-2025 and 2021-2026): 0 passed.
  Best with enough trades: 20-day breakout +0.23R over 413 trades, but luck chance 15 to 17% and Nifty's worst fall 15.3%. Every 5-minute setup lost.
- Nifty + gold + US split, each part held only above its 10-month average, else cash at 5.5%: 1996-2025 10.4% a year, worst fall 12.6% (plain split 11.4%, 22.8%).
  1974-1995 gold + US, cash at 8%: 12.3%, 17.1% (plain 13.2%, 23.7%). Return for its risk was a hair lower in the old years, so it missed one of its rules.
  A close cousin, "Safer split", is already in the race.
- `engine/prices.py`: safe Yahoo downloads. Parallel downloads blocked each other on GitHub and the race skipped a day.

## Guard, Setup Tester, Tools & Learn (new)
- **Guard** (`engine/guard.py`): daily loss, trades per day, risk per trade, break after a loss, last entry time, close-by time and
  weekly loss. Stricter limits start now, looser ones on the next trading day. It gates paper trading and answers for trades you place
  yourself. It has no broker connection: it cannot see, block or close trades in your broker app.
- **Setup Tester** (`engine/setups.py`, `engine/setup_lab.py`): video and book setups as exact rules on 5-minute, 15-minute and daily
  candles. Pass needs 100+ trades, profit after costs, profit on the newest 20%, worst fall under 15% at 1% risk, profit with double
  costs and after small number changes, and a luck check divided by the number of setups tested. Then a small AI filter (logistic
  regression) tries to learn which trades to skip and gets one exam on unseen data. Results are saved in data/setup_lab.json.
  Nothing here feeds the autopilot or the race.
- **Tools & Learn** (`engine/tools.py`): chart reading, morning check, trade size, Fibonacci levels, option chooser, big reasons list.

## Fake-money race (new)

Page "Autopilot": four ideas start on the same day with fake money: a Nifty + gold + US split (calmer funds get more, changed monthly), a safer split (the same, but money leaves a fund while it is falling; it failed our profit test and is here as an experiment in smaller falls), the autopilot rule, and simply holding Nifty. Decided at the close, traded at the next close, 0.15% cost. Never back-filled. It says "too early to judge" for the first 120 market days. Past tests of the split looked good, but gold and US shares both rose a lot in those years, so this race is the real check. It cannot place real orders.

Prices come from Yahoo and are double-checked with official NSE data (free library jugaad-data). If they disagree by more than 1 percentage point, the race waits. If NSE cannot be reached, it carries on and says so.

## Order Block Terminal (new)
Page "Order Blocks": ~58 NSE stocks as live tiles from real Upstox data (needs the token). Refreshes every 20 s.
REAL: price, VWAP, volume, pending buy/sell orders, 5-level depth, volume-at-price (built from 5-min candles).
ESTIMATE (marked ~): buy/sell split of traded volume (Upstox free feed has no aggressor flag) and order-block zones.
Information only - it never places orders.

## Auto-update
`run.bat` runs `update.py` on every start: it downloads the latest code from GitHub and copies it over this folder.
It never touches `data/`, `upstox_token.txt` or `run.bat`. If you are offline it just starts the version you have.

## Phone alerts (new)
Alerts & Live page -> "Make my private topic", subscribe to that topic in the free ntfy phone app, press "Send test alert".
The autopilot then messages you when its decision changes (paper money only) and if its kill switch pauses it.
Telegram (better on iPhone): create a bot with @BotFather, press START on it, paste the token on the Alerts page and press Connect.
The token is saved only in data/alerts.json on your PC.

## Cloud autopilot (GitHub Actions, no PC needed)
`.github/workflows/autopilot.yml` runs `cloud_run.py` every weekday at 15:55 IST. It follows only Lab-passed strategies with
PAPER money, sends Telegram alerts, and saves its history in `cloud_state/`. Secrets (set in GitHub -> Settings -> Secrets ->
Actions): UPSTOX_TOKEN, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID. Never place real orders.

## Options Lab (new)
Button "Test Nifty option strategies" on the Strategy Lab page. Uses REAL end-of-day NIFTY option prices from NSE's
free public archive (the daily F&O bhavcopy), 2019 onwards, cached in data/nse_fo. The first run downloads about
1,500 days (a few minutes to half an hour); later runs only fetch new days.
Tests weekly short straddle, short strangle, iron condor, iron fly and long straddle: enter at the close 1, 2 or 4 trading
days before expiry, hold to expiry, settle at the NIFTY close. All charges included (STT, exchange fee, GST, stamp,
brokerage, 1 point slippage per leg). Same walk-forward rules; luck check is a t-stat of at least 2.5.
Limits: end-of-day only (no intraday stop-losses), naked-short margin is an approximation (12% of NIFTY).

## Every idea on every stock (new)
Button "Test every idea on every stock": all 9 Lab ideas on ~56 big NSE stocks with delivery costs.
With ~500 tests about 25 pass by luck, so an idea only counts if it works on clearly more stocks than luck explains.

## 1 January 2027: six PDFs tested
- 10 new setups (Trade Inn, Stock Learners) on Nifty 5 minutes 2017-26 and Bank Nifty 2021-26: 0 passed. 47 setups in all.
- Gold (XAUUSD, 2020-26, clock corrected): 10 versions, 0 passed.
- BNF bounce, all NSE companies with dead ones, weak market only: +1.2% a trade, but as 10 stocks 6.7% a year with a 45% fall. Not built.
- 60/260 EMA on 3 time frames as a filter: made the average trade worse on Nifty.
- World light (engine/world.py): works as a danger sign. Next-day range 1.26x after a 2x shock, 1.45x after 3x, both halves.
- Half Stock Bot, half Nifty+gold+US (real fund NAVs, Apr 2011-Oct 2026): 17.6% a year, worst fall 19%, before tax.

## 1 January 2027: liquidity sweep, six Apollo reels, quantity rule
- 7 new setups, 54 in all. Prices: Nifty Apr 2017-Dec 2026 and Bank Nifty Jan 2015-Apr 2026, 1-minute candles from public GitHub files. 0 passed.
- On 15 minutes, after costs, R a trade (Nifty / Bank Nifty): sweep + new high + higher low -0.10 / -0.09 (832 / 1,033 trades); floor sweep -0.83 / -0.50;
  failed breakout -0.31 / -0.23; bear trap -0.53 / -0.46; double top, hammer at the floor and gap sweep had 2 to 30 trades. 5 minutes was worse.
- Failed breakout on 60 minutes, held overnight: +0.23R over 108 trades, but t = 0.9, first half -0.02R, and without the best 3 trades about zero. Not proof.
- 20-day breakout, buys and sells, on these prices: Nifty +0.08R (80 trades, newest part -0.45R), Bank Nifty +0.30R (87 trades, newest part -0.02R).
- Size matters more than the signal: the same 80 Nifty trades ended at 1.05x with 1% risk (worst fall 18%) and 0.46x with 10% risk (worst fall 88%).
- Tools: "How many should I buy?" (`tools.quantity`): 2% risk at most, position limit, loss on a 10% jump.

## 1 January 2027: 19 algo reels and the Medallion fund
- `engine/edges.py`, shown under the Setup Tester results: small time patterns (luck limit 1% divided by the number of patterns, both halves must pay
  after costs), costs as a part of the risk, best conditions (chosen on old trades, checked on new ones), and gaps next to a line equally far away.
- 3 new setups, 57 in all, 0 passed on Nifty Apr 2017-Dec 2026 and Bank Nifty Jan 2015-Apr 2026. After costs, R a trade (Nifty / Bank Nifty):
  5 EMA -0.43 / -0.25; opening range retest -0.54 / -0.45 (won 43% / 42%, the reel says 70%); yesterday's high pullback -0.45 / -0.36 (before costs +0.12 / 0.00).
- Costs decide: over 100,329 trades of all intraday setups, the result before costs was about zero at every stop size. With costs under 10% of the risk
  the loss was 0.00 to -0.05R; at 20 to 40% it was about -0.27R; over 80% about -1.1R. "How many should I buy?" now warns above 20%.
- Weekend pattern (buy Friday close in an up-trend, sell Monday open): real on index and futures prices (Nifty futures 2008, 2011, 2020-26: +0.17% before costs,
  +0.09% after, newer half +0.02%). Too small alone.
- Many-signal stock model, top 200 NSE stocks with dead companies, weights learned only from earlier years, 2011-Oct 2026, long and short:
  19.6% a year (Sharpe 1.66) before costs, -14.4% after 0.06% a side. Trading slower: +2.9%, and -1.1% since 2020. Not built.
- Pairs (top 200, 2008-26): +0.63% a pair trade after costs, t = 1.4. Tested for cointegration: +0.15%, t = 0.4. Not proof.
- Stock Bot changes (order, 5 to 30 stocks, volatility size, delivery filter): none beat picking the same list in random order (15.3 to 19.5% a year). Rules unchanged.
- Half Stock Bot, half gold (GOLDBEES), 2011-26: fall 18% instead of 32%, Sharpe 1.36 instead of 1.13. Mixing unrelated things was the only change that helped.

## 1 January 2027 (night): YouTube sweep, 75 searches, 998 videos listed, about 40 transcripts read
Rules were written before each test. Stocks: all NSE companies with dead ones, 2006-Oct 2026, 0.25% a side. Results: `static/monthly.json`.
- Top 10 momentum (monthly, top 250, EMA 50>100>200, cash under the 100-day market average): 21.0% a year, fall 41%, halves 21.2/20.8, alpha t 3.1, 17.5% after 20% tax,
  other change days 15.7-19.0%, 0 of 90 random pickers as good (best 14.6%). Fake money in `engine/monthly.py`.
- Turn of the month on Nifty 1996-2026: 14.6 bp a day inside, 0.4 bp outside, t 4.2 by day; all 5-year blocks up; about zero in 2024-26. Fake money too.
- Mix, Apr 2011-Oct 2026: bot + funds 17.6% / fall 19%; + turn of the month 15.5% / 14%; + Top 10 16.5% / 14%. Calmer, not richer.
- 45-day short strangle on real NSE closes 2011-26 (GitHub job `research.yml`): day 45 +0.34% a trade, t 3.6, but days 55, 52, 49, 43, 40, 37, 35 gave t 1.7, 0.8, 1.1, 2.0, 1.2, 1.1, -0.6. Failed.
- Failed or not better: Stage 2 (fall 71%), 52-week high with trailing stop, Qullamaggie breakout, gap-up buying (-11.6%), RSI-2, four Connors dips, ETF shop, ETF dip,
  weekly Supertrend on sectors, ETF rotation, 20-day breakout on four assets, waiting for dips instead of a SIP.

## 2 January 2027: YouTube round 2, 32 more searches, about 25 more transcripts
Rules were written before each test.
- Idle money in a fund at 5.5% a year: Stock Bot 18.0 to 20.3% (after 20% tax 14.7 to 16.9), Top 10 21.0 to 23.5% (out of the market 37% of the time), turn of the month 9.5 to 13.5%.
  Mixes, Apr 2011-Oct 2026: half and half 18.6% / fall 19%, three parts 16.1% / 14%, all four 17.6% / 14%. Direct and regular fund NAVs: arbitrage 7.4, 4.7, 6.9% and liquid 8.0, 4.7, 6.8% a year (2013-18, 2019-22, 2023-26).
- Tender buybacks 2024-Oct 2026, 51 deals with published small-holder acceptance, bought the day before the record date: +1.57% a deal, t 1.7, halves -0.4 / +3.5%, and -0.1% with 30% less acceptance. Not a pass.
  The shares not taken fell 4.1% against Nifty in 16 days (t -3.6), and 3.2% in 50 older deals of 2021-23 (t -2.9). Tools: "Buyback check".
- Overnight Nifty: 13.4 bp a night at the printed open in 2019-23, 8.5 bp at the 9:20 price, 2.8 bp in 2024-26. Costs are about 7 bp since futures STT went to 0.05%. Failed.
- Protected Nifty (`research/protected_nifty.py`, real NSE closes, 69 monthly starts 2010-25): 9.3% a year, worst -5.7%, fixed 6.5%, Nifty with dividends 12.5%, t 0.7. Not a pass.
- IPO high 11.6% a year, Supertrend + pivot -5.1%, smooth momentum 20.6%, volatility target worse everywhere, pre-holiday t 0.8. None added.

## 2 January 2027: round 3, and "Can we use real money yet?"
- `engine/ready.py`, `/api/ready`, on the Home page: 120 market days, enough finished trades, profit after costs, not worse than the market, fall inside the old worst fall. Marks fixed before any result.
- Weekly expiry straddle (`research/expiry_straddle.py`, real NSE closes, Feb 2019-Oct 2026): sold 1 day before expiry, 402 weeks, +0.039% of Nifty after costs, t 1.2, worst week -6.6%;
  with options bought 2% away: -0.001%, t -0.1, won 56%. 2, 3 and 4 days before: -0.005%, -0.037%, -0.038%. Failed.
- Top 250, monthly: 20 calmest 8.8%, 10 closest to the one-year high 10.2%, momentum + calm 13.5%, Top 10 21.0%. Keep while in the top 15/20/25/30, five change days, after tax and with parked money:
  18.3/17.7/16.8/16.2% against 17.6%. Not better by the rule written before. Live bots unchanged.

## 2 January 2027: KalmanFinance (32 reels) and the book-reel PDF
Six of the nine PDFs were the same files as on 1 January, and the algo and Apollo reels were already in. New here:
- US fear gauge, VIX above VIX3M (`research/fear_gauge.py`, Yahoo, 2008-Jan 2027): next Nifty range 1.63x usual on 437 days against 1.07x on calm days; halves 1.41 / 1.94. Added to World light as AMBER. Direction not useful.
- 20-day breakout with a trailing stop, top 200 NSE stocks with dead ones, 2006-Oct 2026, after costs, 11,412 trades: +0.096R, t by month 0.5. With weekly trend and volume +0.136R, t 1.2. Adding to winners (3 parts) +0.158R, t 1.2, won 23%. All lost since 2024 (-0.10 to -0.16R). Not added as a strategy.
- Tools: "What time does to an option", "Add to a winning trade, safely", "Is the share cheap?" (PEG, magic formula, not tested), and "Luck or skill?" now counts versions tried.

## 2 January 2027 (evening): YouTube round 3, 51 searches, about 125 transcripts (the lines with rules and numbers)
Rules written first (ten tests), then the two leads attacked.
- **Small 20** (Top 10 rule on ranks 251-500 by traded value, 20 stocks, 0.5% a side): 22.8% a year, fall 34%, halves 26.1/19.6; 1% a side 18.0%, 1.5% a side 13.4%; after 20% tax 19.1%; change days 1/5/10/15: 22.8/19.3/18.7/17.3%;
  after tax averaged over five change days 17.1% against 15.3% for Top 10; random up-trend small stocks mean 12.0, best of 25 16.2; t against random 4.55; falls on other days up to 44%. Moves with Top 10, so it is not a separate bet. Early years' picks traded only about Rs 0.5 crore a day. Fake money from 2 January 2027.
- Delivery 20 (highest 20-day delivery share in an up-trend): 15.8%, fall 21%, t 2.67, change on day 15 10.9%. Not kept. Delivery did not improve Top 10 or Small 20.
- Failed: same-month seasonality 3.3%, one-year low -13.4%, breadth filter 16-17% (100-day rule is better), delivery jump 9.6%, Turnaround Tuesday +0.04% before 0.06% cost, VIX jump no edge (27 cases), sector top 3 6.8% against 7.7% for all, breadth swing t 0.3.
- Noise-area intraday momentum (Zarattini and others), 5-minute prices, 0.07% a round trip: Nifty +9.8% a year before, -8.4% after costs (2,344 trades); Bank Nifty +0.9% / -17.3%. Failed.

## 2 January 2027 (night): reading the video screen, and Trend Band
Videos can be paused and the picture read, so rules that are only on the chart are no longer lost.
- **Trend Band** (`engine/band.py`): 15-minute candles, Bollinger 200 / 1 deviation, buy above the upper line, leave under the average, trade at the close of the next candle, half Nifty half Bank Nifty, 0.1% a round trip.
  2012-Jun 2026: 10.1% a year, fall 13%; with idle money at 5.5% 13.1%, fall 12%; holding Nifty 11.8% (no dividends), fall 38%. 2024-26 3.8%. About 45 trades a year, 48% of the time in the market.
  First test 2017-26 Nifty t 3.5, Bank Nifty t 2.0. Two of the marks written before failed: 98.0% and 90.0% of random time shifts beaten (mark 99%), and the same idea on daily candles 1996-2016 was no better than chance.
  Decider on unused years, rule written first: Nifty 2012-Mar 2017 11.4% a year, t 2.74, beats 96.4%; Bank Nifty 2012-Jan 2021 13.1%, t 2.69, beats 95.0%. Near-month futures: 6.7% and 10.7% (before interest on the money). Nifty futures 2008-11 -0.5%. A narrow pass, so fake money only.
- 8/9/20/21 EMA + RSI 60 + Bollinger stop, 15 minutes: 7.4% at 0.07%, -3.2% at 0.15%, Nifty futures 2012-17 -0.8%. Failed.
- Top 10 variants after tax: strength divided by volatility better on 20 of 20 change days (+1.3% a year, monthly t 1.0, worse since 2022), live rule unchanged; four change days 19.4% / fall 38%, 3-6-12 month mix, 5 or 15 stocks and a 20% stop not better.
