/* Guard, Setup Tester, Tools & Learn. Uses $, api, post, fmt, cls, tbl, err from app.js and toast from fx.js. */
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const rs = n => (n < 0 ? "-" : "") + "₹" + fmt(Math.abs(n));
const val = id => $(id).value;
const box = (kind, html) => `<div class="banner ${kind}">${html}</div>`;
const metric = (k, v, c) => `<div class="metric"><small>${k}</small><b class="${c || ""}">${v}</b></div>`;
const PLUS = {};
/* like tbl, but the headings marked with * line up with left-aligned text */
const tblL = (head, rows) => tbl(head, rows).replace(/<th>\*/g, '<th class="l">');

/* ---------- Guard ---------- */
const GF = [["max_trades","Most trades a day","number"],["daily_loss","Most loss in a day (₹)","number"],["risk_per_trade","Most risk on one trade (₹)","number"],
  ["cooldown_min","Break after a loss (minutes)","number"],["last_entry","No new trade after","time"],["close_by","Close everything by","time"],
  ["weekly_loss","Most loss in a week (₹)","number"],["cost_per_trade","Costs of one trade (₹)","number"],
  ["news_before","No new trade before news (minutes)","number"],["news_after","No new trade after news (minutes)","number"]];
const GN = Object.fromEntries(GF.map(([k, n]) => [k, n]));
$("gGrid").innerHTML = GF.map(([k, n, t]) => `<div><label for="g_${k}">${n}</label><input id="g_${k}" type="${t}" min="0" step="any"></div>`).join("");
function gShow(s, form = true) {
  const kind = {NORMAL: "ok2", WARNING: "warn", DONE: "warn", LOCKED: "err"}[s.state];
  const word = {NORMAL: "Trades allowed", WARNING: "Careful: most of today's limit is used", DONE: "Trades finished for today", LOCKED: "Locked for today"}[s.state];
  $("gState").innerHTML = (s.first_time ? box("warn", "These are only starting limits. Set your own below and press Save limits.") : "") +
    `<div class="banner ${kind}"><div class="gbig"><b>${word}</b><div class="gbar"><i class="${s.used_pct >= 100 ? "x" : s.used_pct >= 70 ? "w" : ""}" style="width:${s.used_pct}%"></i></div><span>${s.used_pct}% of today's loss limit used</span></div>
     ${s.why ? `<div>Reason: ${esc(s.why)}</div>` : ""}${s.message ? `<div style="margin-top:6px">${esc(s.message)}</div>` : ""}</div>
     <div class="grid" style="margin-top:12px">${metric("You can still lose today", rs(s.left))}${metric("Trades today", s.trades + " of " + s.settings.max_trades)}
     ${metric("Today", rs(s.pnl), cls(s.pnl))}${metric("This week", rs(s.week_pnl), cls(s.week_pnl))}${metric("Open trade", s.open ? "Yes" : "No")}</div>`;
  if (form) GF.forEach(([k]) => $("g_" + k).value = s.settings[k]);
  $("gNewsOut").innerHTML = (s.news_now ? box("err", `<b>News time now: ${esc(s.news_now.name)}.</b> No new trades. Think about closing or making open trades smaller.`) : "") +
    (s.news.length ? tblL(["When", "*News", ""], s.news.map(n => `<tr><td>${esc(n.at.replace("T", " "))}</td><td class="l">${esc(n.name)}</td><td>${n.fixed ? "" : `<button class="alt" onclick="gNewsDel('${esc(n.id)}')" aria-label="Remove ${esc(n.name)}">Remove</button>`}</td></tr>`)) : "");
  const p = Object.entries(s.pending);
  $("gPend").innerHTML = p.length ? box("warn", "Waiting: " + p.map(([k, v]) => `${GN[k]} becomes <b>${esc(v.value)}</b> on ${v.from}`).join(", ") + ".") : "";
  $("gLog").innerHTML = s.log.length ? tblL(["Time", "*What", "₹"], s.log.map(x => `<tr><td>${esc(x.ts.slice(0, 16).replace("T", " "))}</td><td class="l">${esc(x.what)}</td><td class="${cls(x.rs)}">${x.rs == null ? "-" : fmt(x.rs)}</td></tr>`)) : '<p class="hint">Nothing yet.</p>';
}
PLUS.guard = async () => { try { gShow(await api("/api/guard")); } catch (e) { err(e); } };
async function gSave() {
  try { const b = {}; GF.forEach(([k]) => b[k] = val("g_" + k)); const s = await post("/api/guard/settings", b); gShow(s);
    toast(Object.keys(s.pending).length ? "Saved. Looser limits start on the next trading day." : "Limits saved.", "ok"); } catch (e) { err(e); }
}
async function gAsk(take) {
  try { const s = await post("/api/guard/ask", {entry: val("gEntry"), stop: val("gStop"), qty: val("gQty"), take}); gShow(s, false);
    $("gAnswer").innerHTML = s.allowed ? box("ok2", take ? "<b>Counted.</b> Place the stop loss at your broker now. Save the result here when you close it." : "<b>Yes.</b> This trade is inside your limits. That does not mean it will win.")
      : box("err", "<b>No.</b> " + s.reasons.map(esc).join(". ") + "."); } catch (e) { err(e); }
}
async function gClose() { try { gShow(await post("/api/guard/close", {pnl: val("gPnl")}), false); $("gPnl").value = ""; $("gAnswer").innerHTML = ""; toast("Result saved.", "ok"); } catch (e) { err(e); } }
async function gNews() { try { gShow(await post("/api/guard/news", {name: val("nName"), at: val("nAt")}), false); $("nName").value = ""; toast("News added.", "ok"); } catch (e) { err(e); } }
async function gNewsDel(id) { try { gShow(await post("/api/guard/news/remove", {id}), false); } catch (e) { err(e); } }
PLUS.paperGuard = s => {
  if (!s.guard) return "";
  const b = s.blocked.filter(x => x.reasons.some(r => r.startsWith("Guard:")));
  return box({NORMAL: "ok2", LOCKED: "err"}[s.guard.state] || "warn", `<b>Guard on.</b> Last day: ${s.guard.state.toLowerCase()}, ${s.guard.trades} trade(s), ${rs(s.guard.pnl)}.` +
    (b.length ? ` It blocked ${b.length} trade(s). Latest reason: ${esc(b[b.length - 1].reasons.map(r => r.replace("Guard: ", "")).join("; "))}. Change your limits on the Guard page, then start a new session.` : ""));
};

/* ---------- Setup Tester ---------- */
let S_TIMER = null;
const VD = {PASS: ["up", "PASS"], FAIL: ["dn", "FAIL"], FEW: ["fail", "TOO FEW TRADES"]}, TFN = {"5m": "5 min", "15m": "15 min", "1d": "1 day"};
const r2 = x => x == null ? "-" : (x > 0 ? "+" : "") + x.toFixed(2) + "R";
function mini(a) { if (!a || a.length < 2) return ""; const lo = Math.min(0, ...a), sp = (Math.max(0, ...a) - lo) || 1;
  return `<svg class="mini" viewBox="0 0 120 30" preserveAspectRatio="none" aria-hidden="true"><path d="${a.map((v, i) => (i ? "L" : "M") + (i * 120 / (a.length - 1)).toFixed(1) + " " + (28 - (v - lo) * 26 / sp).toFixed(1)).join(" ")}" fill="none" stroke="${a[a.length - 1] >= 0 ? "#19E58C" : "#FF3B5C"}" stroke-width="1.6" vector-effect="non-scaling-stroke"/></svg>`; }
function sShow(r) {
  if (!r.rows) { $("sOut").innerHTML = box("warn", "No test yet. Press Test all setups. For a useful answer, first save your Upstox token on the Data page: it gives about 2.5 years of 5-minute candles."); return; }
  const a = r.ai, sp = Object.entries(r.span).map(([k, v]) => `${TFN[k]}: ${v[2]} days (${v[0]} to ${v[1]})`).join(" · ");
  $("sOut").innerHTML = (r.synthetic ? box("err", "This is made-up data. These results mean nothing for real trading.") : "") + r.notes.map(n => box("warn", esc(n))).join("") +
    box(r.passed ? "ok2" : "warn", `<b>${r.passed} of ${r.tested} setups passed</b> on ${esc(r.market)}. ${r.passed ? "Try them with fake money first." : "None is ready, not even for fake money. That is a useful answer: it saves you real money."}`) +
    `<p class="hint" style="margin-top:10px">${sp}. R means the money you risk on one trade. +0.10R means you earn ₹10 for every ₹100 risked, on average. Tested ${esc((r.ran_at || "").slice(0, 16).replace("T", " "))}.</p>
    <div class="scroll" style="max-height:620px">` + tblL(["*Setup", "Result", "*Why", "Trades", "Won", "Before costs", "Costs", "After costs", "Newest 20%", "Luck trades", "Worst fall", "Path"], r.rows.map(x =>
      `<tr><td class="l"><b>${esc(x.name)}</b><br><small style="color:var(--mute)">${esc(x.source)} · ${TFN[x.tf]}</small></td><td><span class="badge ${VD[x.verdict][0]}">${VD[x.verdict][1]}</span></td><td class="l">${esc(x.why)}</td>
       <td>${x.trades}</td><td>${x.win_pct == null ? "-" : x.win_pct + "%"}</td><td>${r2(x.before_costs)}</td><td>${x.cost_r == null ? "-" : x.cost_r.toFixed(2) + "R"}</td><td class="${cls(x.avg_r)}">${r2(x.avg_r)}</td><td class="${cls(x.new_avg)}">${r2(x.new_avg)}</td>
       <td>${r2(x.random_avg)}</td><td>${x.worst_fall == null ? "-" : x.worst_fall + "%"}</td><td>${mini(x.curve)}</td></tr>`)) + `</div>
    <p class="hint" style="margin-top:8px">"Luck trades" shows what random entries with the same stop and target would earn. "Worst fall" uses 1% risk on every trade. Costs are 0.03% of the price and 2 points on each side.</p>
    <h3>AI filter</h3><p class="hint">The AI looks at 8 facts about each small-candle trade and learns which ones to skip. It learns on old trades and gets one exam on the newest 20%.</p>` +
    box({PASS: "ok2", FAIL: "err"}[a.verdict] || "warn", `<b>${VD[a.verdict][1]}</b>: ${esc(a.why)}.`) +
    (a.exam ? `<div class="grid" style="margin-top:10px">${metric("Exam trades", a.exam)}${metric("AI took", a.took)}${metric("All trades earned", r2(a.all_avg), cls(a.all_avg))}${metric("AI's trades earned", r2(a.ai_avg), cls(a.ai_avg))}${metric("Skipped trades earned", r2(a.skipped_avg), cls(a.skipped_avg))}</div>
      <p class="hint" style="margin-top:8px">It looked most at: ${a.weights.slice(0, 3).map(w => esc(w[0])).join(", ")}.</p>` : "") +
    sEdges(r.edges) + `<h3>Not tested, and why</h3>` + tblL(["*Idea", "*Why"], r.not_tested.map(x => `<tr><td class="l">${esc(x[0])}</td><td class="l">${esc(x[1])}</td></tr>`));
}
const EV = {KEEP: ["up", "Real, still pays"], COSTS: ["fail", "Real, but costs or time ate it"], LUCK: ["dn", "Could be luck"], FEW: ["fail", "Too few"]};
const pc2 = x => x == null ? "-" : (x > 0 ? "+" : "") + x.toFixed(2) + "%";
function sEdges(e) {
  if (!e) return "";
  return `<h3>Small patterns, Medallion style</h3><p class="hint">Each pattern must be very unlikely to be luck, and must still pay after costs in the old half and the new half. Costs used: ${e.cost_pct.toFixed(2)}% for a buy and a sell.</p>` +
    `<div class="scroll">` + tblL(["*Pattern", "Result", "Trades", "Won", "Before costs", "After costs", "Old half", "New half"], e.patterns.map(x => `<tr><td class="l">${esc(x.name)}${x.night ? " *" : ""}</td><td><span class="badge ${EV[x.verdict][0]}">${EV[x.verdict][1]}</span></td><td>${x.n}</td><td>${x.win == null ? "-" : x.win + "%"}</td><td>${pc2(x.before)}</td><td class="${cls(x.after)}">${pc2(x.after)}</td><td class="${cls(x.old)}">${pc2(x.old)}</td><td class="${cls(x.new)}">${pc2(x.new)}</td></tr>`)) + `</div>` +
    `<p class="hint" style="margin-top:8px">* Held over a night. Index prices make these look better than they are, because nobody can trade the index itself at 9:15. On real Nifty futures (2008, 2011 and 2020 to 2026) the weekend pattern made 0.09% a trade after costs, but only about 0.02% in the newer half.</p>` +
    (e.costs.length ? `<h3>How costs decide the result</h3><p class="hint">All small-candle trades above, grouped by how much of the risk goes to costs. A wider stop makes this number smaller.</p>` + tblL(["*Costs, part of the risk", "Trades", "Before costs", "After costs"], e.costs.map(x => `<tr><td class="l">${x.cost}</td><td>${x.n}</td><td>${r2(x.before)}</td><td class="${cls(x.after)}">${r2(x.after)}</td></tr>`)) : "") +
    (e.conditions.length ? `<h3>When do the setups work best?</h3><p class="hint">The older 60% of trades choose the best condition. The newer 40% check it.</p>` + tblL(["*Condition", "*Best part", "Old trades", "New trades", "Other new trades", "*Answer"], e.conditions.map(x => `<tr><td class="l">${esc(x.name)}</td><td class="l">${esc(x.best)}</td><td>${r2(x.old)}</td><td class="${cls(x.later)}">${r2(x.later)}</td><td class="${cls(x.rest)}">${r2(x.rest)}</td><td class="l">${x.pays ? "Pays in the new part" : x.helps ? "Loses less, still loses" : "Did not hold"}</td></tr>`)) : "") +
    (e.gaps.length ? `<h3>Do gaps get filled?</h3><p class="hint">"Other side" is a line just as far away, in the opposite direction. If both numbers are close, the gap has no special pull.</p>` + tblL(["*Gap", "Days", "Filled the same day", "Other side reached"], e.gaps.map(x => `<tr><td class="l">${x.gap}</td><td>${x.n}</td><td>${x.fill}%</td><td>${x.other}%</td></tr>`)) : "");
}
async function sPoll() {
  clearTimeout(S_TIMER);
  try { const j = await api("/api/setups/last"), p = j.progress; $("sRun").disabled = p.running;
    $("sMsg").textContent = p.running ? `Working: ${p.msg} (${p.done} of ${p.total})` : "";
    if (p.running) { S_TIMER = setTimeout(sPoll, 1200); return; }
    sShow(j.result); if (p.error) $("sOut").insertAdjacentHTML("afterbegin", box("err", "The test stopped: " + esc(p.error)));
  } catch (e) { $("sRun").disabled = false; err(e); }
}
PLUS.setups = sPoll;
async function sGo() { try { $("sRun").disabled = true; await post("/api/setups/run", {market: val("sMarket")}); sPoll(); } catch (e) { $("sRun").disabled = false; err(e); } }

/* ---------- Tools ---------- */
async function tRead() {
  try { const r = await api("/api/tools/read"), lv = x => x ? `${fmt(x.price)} <small>(${x.turns} turns)</small>` : "none found";
    $("tReadOut").innerHTML = `<div class="grid" style="margin-top:12px">${metric("Price", fmt(r.price))}${metric("Market type", r.day_type)}${metric("Fast line against slow line", r.ema_say === "up" ? "Up" : "Down", r.ema_say === "up" ? "pos" : "neg")}${metric("RSI", r.rsi)}${metric("Support", lv(r.support))}${metric("Resistance", lv(r.resistance))}</div>` +
      box("warn", `At ${esc(r.time.slice(0, 16).replace("T", " "))}. RSI is ${esc(r.rsi_say)}. Trend line: ${esc(r.trend_line)}.${r.yesterday ? ` The day before: high ${fmt(r.yesterday[0])}, low ${fmt(r.yesterday[1])}.` : ""} For this market type: ${esc(r.use)}.${r.price_volume ? ` Last 10 candles: ${esc(r.price_volume)}.` : ""}${r.hurst ? ` Hurst ${r.hurst.h}: ${esc(r.hurst.say)} (luck alone gives ${r.hurst.low} to ${r.hurst.high}).` : ""}`); } catch (e) { err(e); }
}
async function tUs() { try { const r = await api("/api/tools/us"); if (r.nasdaq) $("mNas").value = r.nasdaq.pct; if (r.dow) $("mDow").value = r.dow.pct; if (r.vix) $("mVix").value = r.vix.last;
  toast("Filled. US prices are from " + ((r.nasdaq || r.dow || r.vix).day) + ".", "ok"); } catch (e) { err(e); } }
async function tMood() { try { const r = await post("/api/tools/mood", {us: [val("mNas"), val("mDow")], gift: val("mGift"), up: val("mUp"), down: val("mDn"), vix: val("mVix")});
  $("tMoodOut").innerHTML = box(r.total >= 2 ? "ok2" : r.total <= -2 ? "err" : "warn", `<b>${esc(r.say)}</b> Score ${r.total > 0 ? "+" : ""}${r.total} (${r.rows.map(x => esc(x[0]) + " " + (x[1] > 0 ? "+1" : x[1])).join(", ")}). ${esc(r.vix_say || "")} The mood never starts a trade by itself.`); } catch (e) { err(e); } }
async function tLast() { try { const r = await api("/api/tools/last"); $("dClose").value = r.close; $("dVix").value = r.vix; toast("Filled. Prices are from " + r.day + ".", "ok"); } catch (e) { err(e); } }
async function tRange() { try { const r = await post("/api/tools/range", {close: val("dClose"), vix: val("dVix"), open: val("dOpen")});
  $("tRangeOut").innerHTML = `<div class="grid" style="margin-top:12px">${metric("Points", fmt(r.points))}${r.upper ? metric("Upper line", fmt(r.upper)) + metric("Lower line", fmt(r.lower)) : ""}</div>` +
    `<p class="hint" style="margin-top:8px">${r.upper ? "On about 27 of 100 days price touches a line. After a touch, it closed back inside a bit less than half the time." : "Type today's open after 9:15 to see the two lines."}</p>`; } catch (e) { err(e); } }
async function tSize() { try { const r = await post("/api/tools/size", {risk: val("zRisk"), entry: val("zEntry"), stop: val("zStop"), lot: val("zLot")});
  $("tSizeOut").innerHTML = box(r.lots ? "ok2" : "err", `<b>${esc(r.say)}</b>` + (r.lots ? ` Quantity ${r.qty}. Loss at the stop: ${rs(r.loss_at_stop)} before costs. Targets: 1R ${fmt(r.targets["1R"])}, 2R ${fmt(r.targets["2R"])}, 3R ${fmt(r.targets["3R"])}.` : "")); } catch (e) { err(e); } }
async function tQty() { try { const r = await post("/api/tools/quantity", {capital: val("qCap"), risk_pct: val("qPct"), entry: val("qEntry"), stop: val("qStop"), lot: val("qLot"), times: val("qTimes")});
  $("tQtyOut").innerHTML = box(r.qty ? "ok2" : "err", `<b>${esc(r.say)}</b>${r.limited && r.qty ? " Your position limit made it smaller." : ""}`) + (r.tight ? box("warn", `<b>The stop is too close.</b> Costs alone take about ${r.cost_share}% of what you risk (index futures, 0.04% a side). In our test, trades with costs over 20% of the risk lost money.`) : "") + (r.qty ? `<div class="grid" style="margin-top:12px">${metric("Loss at the stop", rs(r.loss), "neg")}${metric("Money used", rs(r.used))}${metric("Times your money", r.times + "x")}${metric("If price jumps 10% against you", rs(r.jump10), "neg")}${metric("After 10 losses in a row", "-" + r.after10 + "%", "neg")}</div><p class="hint" style="margin-top:8px">Before costs. A price jump can go past your stop, so the real loss can be bigger.</p>` : ""); } catch (e) { err(e); } }
async function tPay() { try { const r = await api("/api/tools/pay");
  $("tPayOut").innerHTML = `<div class="scroll" style="margin-top:12px">` + tblL(["*Time in trade", "Normal move (points)", "Cost (points)", "Must be right"], r.rows.map(x => `<tr><td class="l">${x[0]}</td><td>${fmt(x[1])}</td><td>${fmt(r.cost)}</td><td class="${x[2] == null ? "neg" : ""}">${x[2] == null ? "Not possible" : x[2] + "%"}</td></tr>`)) + `</div><p class="hint" style="margin-top:8px">A coin is right 50% of the time. "Not possible" means the cost is bigger than the normal move.</p>`; } catch (e) { err(e); } }
async function tRisk() { try { const r = await api("/api/tools/risk");
  $("tRiskOut").innerHTML = `<div class="grid" style="margin-top:12px">${metric("Return per year", r.per_year + "%", cls(r.per_year))}${metric("Worst fall", r.worst_fall + "%", "neg")}${metric("Swings per year", r.swings + "%")}${metric("Average very bad day", r.bad_day + "%", "neg")}</div><p class="hint" style="margin-top:8px">${r.days} days of loaded data, if you only held it.</p>`; } catch (e) { err(e); } }
async function tBet() { try { const r = await post("/api/tools/bet", {win: val("bWin"), reward: val("bRew"), trades: val("bN"), capital: val("bCap")});
  $("tBetOut").innerHTML = box(r.risk_pct ? "ok2" : "err", `<b>${esc(r.say)}</b>` + (r.risk_pct ? ` ${rs(r.risk_rs)}, which is ${r.risk_pct}% of your money.` : "")); } catch (e) { err(e); } }
async function tLuck() { try { const r = await post("/api/tools/luck", {reward: val("kRew"), trades: val("kN"), won: val("kWon"), versions: val("kVer")});
  $("tLuckOut").innerHTML = box(r.say.startsWith("Better") ? "ok2" : r.say.startsWith("Below") ? "err" : "warn", `<b>${esc(r.say)}</b> You won ${r.mine}%. Break-even is ${r.break_even}%. Luck alone can reach about ${r.line}%.`); } catch (e) { err(e); } }
async function tFib() { try { const r = await post("/api/tools/fibonacci", {low: val("fLow"), high: val("fHigh"), after: val("fAfter")});
  $("tFibOut").innerHTML = tbl(["Level", "Price"], r.levels.map(x => `<tr><td>${x[0]}</td><td>${fmt(x[1])}</td></tr>`)) + `<p class="hint" style="margin-top:8px">Move size ${fmt(r.size)}. 0.70 to 0.79 is the Video 4 ${esc(r.side)}. 0.854 is the 0.146 level of Video 13. Wait for a proof candle.</p>`; } catch (e) { err(e); } }
let OV = null;
async function oLegs() { try { OV = OV || await api("/api/tools/options"); const v = OV[val("oView")];
  $("oForm").innerHTML = `<p style="margin:12px 0 0"><b>${esc(v.name)}</b> works badly when ${esc(v.bad)}.</p>` + v.legs.map((l, i) => `<div class="row legs"><div><label for="ok${i}">${esc(l)}: strike</label><input id="ok${i}" type="number" step="any" style="width:200px"></div><div><label for="op${i}">Premium</label><input id="op${i}" type="number" step="any" style="width:120px"></div></div>`).join("");
  $("tOptOut").innerHTML = ""; } catch (e) { err(e); } }
async function tOpt() { try { const n = OV[val("oView")].legs.length, r = await post("/api/tools/option", {view: val("oView"), qty: val("oQty"), legs: [...Array(n).keys()].map(i => [val("ok" + i), val("op" + i)])});
  $("tOptOut").innerHTML = `<div class="grid" style="margin-top:12px">${metric("Biggest loss", rs(r.biggest_loss), "neg")}${metric("Biggest profit", r.biggest_profit == null ? "No fixed limit" : rs(r.biggest_profit), "pos")}${metric("No profit, no loss at", r.break_even.map(fmt).join(" and ") || "-")}${metric(r.pay_or_get >= 0 ? "You pay" : "You receive", rs(Math.abs(r.pay_or_get)))}</div><p class="hint" style="margin-top:8px">At expiry, before charges, if you hold every part to the end.</p>`; } catch (e) { err(e); } }
let RK = null;
function rChecks() { $("rTicks").innerHTML = RK[val("rKind")].checks.map((c, i) => `<label><input type="checkbox" id="rc${i}">${esc(c)}</label>`).join(""); }
function rShow(j) { RK = j.kinds;
  if (!$("rKind").options.length) { $("rKind").innerHTML = Object.entries(RK).map(([k, v]) => `<option value="${k}">${esc(v.name)}</option>`).join(""); rChecks(); }
  $("rOut").innerHTML = j.rows.length ? tblL(["*Name", "Type", "Result", "*Note", "Added", ""], j.rows.map(x => `<tr><td class="l"><b>${esc(x.name)}</b></td><td>${esc(RK[x.kind].name)}</td><td><span class="badge ${x.say === "FOCUS" ? (x.bad ? "dn" : "up") : "fail"}">${x.say}${x.bad ? ", BAD NEWS" : ""}</span></td><td class="l">${esc(x.note)}</td><td>${x.day}</td><td><button class="alt" onclick="rDel(${x.id})" aria-label="Remove ${esc(x.name)}">Remove</button></td></tr>`)) : '<p class="hint">Nothing added yet.</p>'; }
async function rAdd() { try { rShow(await post("/api/reasons", {kind: val("rKind"), name: val("rName"), bad: !!val("rBad"), note: val("rNote"), checks: [0, 1, 2].map(i => $("rc" + i).checked)})); $("rName").value = $("rNote").value = ""; rChecks(); } catch (e) { err(e); } }
async function rDel(id) { try { rShow(await post("/api/reasons/remove", {id})); } catch (e) { err(e); } }
let TOOLS_READY = false;
PLUS.tools = async () => { if (TOOLS_READY) return; TOOLS_READY = true; oLegs();
  try { rShow(await api("/api/reasons")); const l = await api("/static/learn.json");
    $("learn").innerHTML = `<details class="lrn" open><summary>Your ${l.videos.length} videos</summary>${tblL(["*Video", "*What it teaches", "*Where it is in the software"], l.videos.map(v => `<tr><td>${esc(v[0])}</td><td class="l">${esc(v[1])}</td><td class="l">${esc(v[2])}</td></tr>`))}</details>` +
      l.books.map(g => `<details class="lrn"><summary>${esc(g[0])} (${g[1].length} books)</summary>${tblL(["*Book", "*Main idea"], g[1].map(b => `<tr><td class="l"><b>${esc(b[0])}</b><br><small style="color:var(--mute)">${esc(b[1])}</small></td><td class="l">${esc(b[2])}</td></tr>`))}</details>`).join("");
  } catch (e) { TOOLS_READY = false; err(e); } };

/* ---------- Order Flow ---------- */
const bars2 = (rows, lab) => { const m = Math.max(...rows.map(r => Math.abs(r[1]))) || 1;
  return `<div class="scroll" style="max-height:420px">` + rows.map(r => `<div class="gx"><span>${fmt(r[0])}</span><div class="gn"><i style="width:${r[1] < 0 ? 100 * -r[1] / m : 0}%"></i></div><div class="gp"><i style="width:${r[1] > 0 ? 100 * r[1] / m : 0}%"></i></div><span>${lab(r[1])}</span></div>`).join("") + "</div>"; };
async function oLive() {
  $("oLiveOut").innerHTML = '<div class="loading">Getting the option chain...</div>';
  try { const r = await api(`/api/flow/live?market=${val("oMarket")}&qty=${+val("oWant") || 0}`), g = r.gex, b = r.book, n = b.buy_now;
    $("oLiveOut").innerHTML = box(g.net_cr > 0 ? "ok2" : "warn", `<b>${esc(g.say)}</b> ${g.warn.map(esc).join(" ")}`) +
      `<div class="grid" style="margin-top:12px">${metric("Price", fmt(g.spot))}${metric("Net GEX (₹ crore)", fmt(g.net_cr), cls(g.net_cr))}${metric("Big plus level", g.plus ? fmt(g.plus) : "-")}${metric("Big minus level", g.minus ? fmt(g.minus) : "-")}${metric("Expiry", r.expiry)}</div>
      <h3>GEX by strike</h3>${bars2([...g.rows].reverse(), v => fmt(v))}
      <h3>Order book, nearest call option</h3>` + (b.warn.length ? box("err", "<b>Empty book. Do not use a market order.</b> " + b.warn.map(esc).join(". ") + ".") : box(b.compared ? "ok2" : "warn", b.compared ? "Normal number of waiting orders." : "Not compared yet. It needs about 20 minutes of saved data.")) +
      `<div class="grid" style="margin-top:12px">${metric("Best buyer", fmt(b.bid))}${metric("Best seller", fmt(b.ask))}${metric("Gap", b.spread == null ? "-" : fmt(b.spread))}${n ? metric("Your average price", n.average ? fmt(n.average) : "-") + metric("Extra you pay", n.extra == null ? "-" : rs(n.extra)) : ""}</div>` +
      (n && n.missing > 0 ? box("warn", `Only ${fmt(n.filled)} are waiting in the 5 levels we can see. Your order is bigger, so the real price can be worse.`) : "") +
      `<p class="hint" style="margin-top:8px">Saved today: ${r.saved} times. Days saved: ${r.days}.</p>`; } catch (e) { $("oLiveOut").innerHTML = ""; err(e); }
}
async function oFoot() {
  const f = $("fpFile").files[0]; if (!f) return err(new Error("Choose a file first."));
  try { const d = new FormData(); d.append("file", f); const q = await fetch("/api/flow/footprint?zone=" + (+val("fpZone") || 0), {method: "POST", body: d}), r = await q.json(); if (!q.ok) throw new Error(r.detail || "Could not read the file.");
    $("oFootOut").innerHTML = (r.bid_ask ? "" : box("warn", "The file has no bid and ask, so the side of each trade is a guess from the price before it.")) +
      `<div class="grid" style="margin-top:12px">${metric("Bought in a hurry", fmt(r.buy))}${metric("Sold in a hurry", fmt(r.sell))}${metric("Delta", fmt(r.delta), cls(r.delta))}${metric("Seller level", r.seller_level == null ? "-" : fmt(r.seller_level))}${metric("Buyer level", r.buyer_level == null ? "-" : fmt(r.buyer_level))}</div>
      ${r.hints.map(h => box("warn", esc(h))).join("")}<h3>Delta at each price</h3>${bars2(r.rows.map(x => [x.price, x.delta]), v => fmt(v))}
      <h3>Footprint</h3><div class="scroll" style="max-height:420px">${tbl(["Price", "Sold", "Bought", "In a hurry"], r.rows.map(x => `<tr><td>${fmt(x.price)}</td><td class="neg">${fmt(x.sell)}</td><td class="pos">${fmt(x.buy)}</td><td>${x.buy >= 2 * x.sell ? "Buyers" : x.sell >= 2 * x.buy ? "Sellers" : "-"}</td></tr>`))}</div>
      <p class="hint" style="margin-top:8px">${fmt(r.trades)} trades.${r.zone ? ` Zone size ${r.zone} points.` : ""}${r.unknown ? ` Side not known for ${fmt(r.unknown)}.` : ""} Watch what price does when it comes back to a level.</p>`; } catch (e) { err(e); }
}

/* ---------- 20-day breakout, fake money ---------- */
async function fGo() {
  $("folOut").innerHTML = '<div class="loading">Checking daily prices...</div>';
  try { const v = await api("/api/follow");
    $("folOut").innerHTML = box("warn", esc(v.say)) + `<div class="grid" style="margin-top:12px">${metric("Fake money now", rs(v.money), cls(v.money - v.capital))}${metric("Started with", rs(v.capital))}${metric("Finished trades", v.finished + " of " + v.need)}${metric("Won", v.finished ? v.won : "-")}</div>` +
      tblL(["*Market", "Last day", "Price", "Buy above", "*Now"], v.markets.map(m => `<tr><td class="l"><b>${esc(m.name)}</b></td><td>${m.day}</td><td>${fmt(m.price)}</td><td>${fmt(m.level)}</td><td class="l">${esc(m.state)}</td></tr>`)) +
      (v.trades.length ? "<h3>Fake trades</h3>" + tblL(["*Market", "Bought", "At", "Stop", "Sold", "At", "Result"], v.trades.map(t => `<tr><td class="l">${esc(t.market)}</td><td>${t.bought}</td><td>${fmt(t.entry)}</td><td>${fmt(t.stop)}</td><td>${t.sold || "still open"}</td><td>${fmt(t.exit)}</td><td class="${cls(t.r)}">${r2(t.r)}</td></tr>`)) : "") +
      '<p class="hint" style="margin-top:8px">Each trade risks 1% of the starting fake money. 1R is that 1%.</p>';
  } catch (e) { $("folOut").innerHTML = ""; err(e); }
}
async function vGo() {
  $("volOut").innerHTML = '<div class="loading">Checking about 55 stocks. This can take a minute...</div>';
  try { const v = await api("/api/follow/stocks");
    $("volOut").innerHTML = box("warn", esc(v.say)) + `<div class="grid" style="margin-top:12px">${metric("Profit so far", rs(v.profit), cls(v.profit))}${metric("Fake money in each trade", rs(v.size))}${metric("Finished trades", v.finished + " of " + v.need)}${metric("Won", v.finished ? v.won : "-")}${metric("Running now", v.running)}</div>
      <p class="hint" style="margin-top:8px">${v.stocks} stocks checked, prices up to ${v.day}. Costs are 0.15% on each side.</p>` +
      (v.trades.length ? `<div class="scroll">` + tblL(["*Stock", "Bought", "At", "Stop", "Sold", "At", "Result"], v.trades.map(t => `<tr><td class="l"><b>${esc(t.market)}</b></td><td>${t.bought}</td><td>${fmt(t.entry)}</td><td>${fmt(t.stop)}</td><td>${t.sold || "still open"}</td><td>${fmt(t.exit)}</td><td class="${cls(t.pct)}">${t.pct > 0 ? "+" : ""}${t.pct}%</td></tr>`)) + "</div>" : "");
  } catch (e) { $("volOut").innerHTML = ""; err(e); }
}
PLUS.auto = fGo;

async function wGo() {
  $("wOut").innerHTML = '<div class="loading">Checking...</div>';
  try { const w = await api("/api/world"), k = {GREEN: "ok2", RED: "err"}[w.colour] || "warn";
    $("wOut").innerHTML = box(k, `<b>${w.colour}.</b> ${esc(w.say)}`) + "<div class=\"scroll\">" + tblL(["*What", "Jump", "Last day", "Price", "*Used for the colour"], w.rows.map(r => `<tr><td class="l"><b>${esc(r.name)}</b></td><td>${r.times == null ? "-" : r.times + "x"}</td><td>${r.pct == null ? "-" : r.pct + "%"}</td><td>${r.last == null ? "-" : fmt(r.last)}</td><td class="l">${r.counts ? "Yes" : "No, only to show"}</td></tr>`)) + "</div>" + (w.fear ? `<p class="hint" style="margin-top:8px">US fear on ${w.fear.day}: 1 month ${w.fear.one}, 3 months ${w.fear.three}. ${w.fear.panic ? "Panic: 1 month is higher." : "Normal: 1 month is lower."}</p>` : '<p class="hint" style="margin-top:8px">US fear prices did not come this time.</p>');
  } catch (e) { $("wOut").innerHTML = ""; err(e); }
}
async function cGo() { try { const b = {}; ["results", "management", "government", "trend", "safety"].forEach(k => b[k] = +val("cs_" + k)); const r = await post("/api/tools/company", b); $("cOut").innerHTML = box(r.score > 0 ? "ok2" : "warn", `<b>${r.total > 0 ? "+" : ""}${r.total} of 5.</b> ${esc(r.say)}`); } catch (e) { err(e); } }

const oldSetups = PLUS.setups;
PLUS.setups = async () => { if (oldSetups) oldSetups();
  if ($("gTest").innerHTML) return;
  try { const t = await api("/static/tested.json"); $("gTest").innerHTML = tblL(["*Idea", "Average", "Won", "Trades", "*From"], t.gold.map(x => `<tr><td class="l"><b>${esc(x[0])}</b></td><td class="neg">${r2(x[5])}</td><td>${esc(x[4])}</td><td>${fmt(x[3])}</td><td class="l">${esc(x[1])}</td></tr>`)); } catch (e) { err(e); } };

/* ---------- Stock Bot, fake money ---------- */
const pc = x => x == null ? "-" : (x > 0 ? "+" : "") + x + "%";
async function botGo() {
  $("botOut").innerHTML = '<div class="loading">Loading...</div>';
  try { const v = await api("/api/bot");
    if (!v.started) $("botOut").innerHTML = box("warn", "It starts after the next daily run, in the evening of a market day.");
    else $("botOut").innerHTML = box("warn", v.days < v.need ? `Too early to judge: ${v.days} of at least ${v.need} market days.` : `${v.days} market days done.`) + (v.note ? box("err", esc(v.note)) : "") +
      `<div class="grid" style="margin-top:12px">${metric("Fake money now", rs(v.money), cls(v.pct))}${metric("Result", pc(v.pct), cls(v.pct))}${metric("Average stock", pc(v.market_pct), cls(v.market_pct || 0))}${metric("Worst fall", v.fall + "%")}${metric("Finished trades", v.finished)}${metric("Won", v.finished ? v.won : "-")}</div>` +
      (v.mix ? `<p class="hint" style="margin-top:10px"><b>Half bot, half Nifty + gold + US:</b> ${pc(v.mix.pct)} so far (${v.mix.days} ${v.mix.days === 1 ? "day" : "days"}).</p>` : "") +
      `<h3>Buys at the next open</h3>` + (v.queue.length ? `<p><b>${v.queue.map(esc).join(", ")}</b></p>` : `<p class="hint">${!v.good ? "None. The market is below its 200-day average, so the bot waits in cash." : v.room ? "None. No stock passed every rule." : "None. All 10 places are full."}</p>`) +
      (v.open.length ? "<h3>Holding now</h3><div class=\"scroll\">" + tblL(["*Stock", "Bought", "At", "Now", "Result", "Stop", "Target"], v.open.map(t => `<tr><td class="l"><b>${esc(t.stock)}</b></td><td>${t.bought}</td><td>${fmt(t.entry)}</td><td>${fmt(t.now)}</td><td class="${cls(t.pct)}">${pc(t.pct)}</td><td>${fmt(t.stop)}</td><td>${fmt(t.target)}</td></tr>`)) + "</div>" : "") +
      (v.trades.length ? "<h3>Finished</h3><div class=\"scroll\">" + tblL(["*Stock", "Bought", "At", "Sold", "At", "Result", "*Why"], v.trades.map(t => `<tr><td class="l"><b>${esc(t.stock)}</b></td><td>${t.bought}</td><td>${fmt(t.entry)}</td><td>${t.sold}</td><td>${fmt(t.exit)}</td><td class="${cls(t.pct)}">${pc(t.pct)}</td><td class="l">${esc(t.why)}</td></tr>`)) + "</div>" : "") +
      `<p class="hint" style="margin-top:8px">Prices up to ${v.last}. ${v.stocks} stocks read. Started ${v.start}. Costs of 0.25% on each side are counted.</p>`;
  } catch (e) { $("botOut").innerHTML = ""; err(e); }
}
async function botOld() {
  try { const r = await api("/static/stockbot.json"), lose = r.years.filter(y => y[1] < 0).length, beat = r.years.filter(y => y[1] > y[2]).length;
    $("botOld").innerHTML = `<p class="hint">Every NSE company from ${r.from.slice(0, 4)} to ${r.to.slice(0, 7)}, including companies that later failed. Costs are counted.</p>
      <div class="grid" style="margin-top:12px">${metric("Profit a year", r.bot[0] + "%", "pos")}${metric("After 20% tax", r.tax[0] + "%", "pos")}${metric("Average stock", r.market[0] + "%")}${metric("Worst fall", r.bot[1] + "%", "neg")}${metric("Average stock fell", r.market[1] + "%", "neg")}${metric("Trades won", r.win + "%")}</div>
      <p style="margin:14px 0 4px">Growth of ₹1 before tax: bot (green), average stock (dashed)</p>${labSpark(r.curve, r.market_curve)}` +
      box("warn", "<b>It is not proven yet.</b> It lost money in 2025 and in 2026 up to October. It did better than the average stock in only " + beat + " of " + r.years.length + " years. A large part of its advantage came from staying in cash during big falls. It passed 6 of our 7 checks, but not the strict luck check as we first wrote it.") +
      `<h3>Year by year</h3><div class="scroll" style="max-height:420px">` + tbl(["Year", "Bot", "Average stock"], [...r.years].reverse().map(y => `<tr><td>${y[0]}</td><td class="${cls(y[1])}">${pc(y[1])}</td><td class="${cls(y[2])}">${pc(y[2])}</td></tr>`)) + `</div><p class="hint" style="margin-top:8px">Lost money in ${lose} of ${r.years.length} years.</p>`;
  } catch (e) { err(e); }
}
PLUS.bot = () => { botGo(); if (!$("botOld").innerHTML) botOld(); };

/* hosted copy: show Log out, and check every 5 minutes, while this page is open, that saving still works */
const meCheck = () => api("/api/me").then(m => { $("outForm").hidden = !m.login; if (m.save_error) toast("Your changes are not being saved right now. Do not close this page. It keeps trying.", "err"); return m; });
meCheck().then(m => { if (m.login) setInterval(() => meCheck().catch(() => {}), 300000); }).catch(() => {});

/* ---------- from the KalmanFinance and book PDFs ---------- */
async function tOptTime() { try { const r = await post("/api/tools/option_time", {kind: val("otKind"), spot: val("otSpot"), strike: val("otK"), premium: val("otP"), days: val("otD"), qty: val("otQ")});
  $("tOtOut").innerHTML = box("warn", `<b>If the price does not move, you lose about ${rs(Math.round(r.per_day))} tomorrow (${r.per_day_pct}% of what you paid).</b>`) +
    `<div class="grid" style="margin-top:12px">${metric("You pay", rs(r.paid))}${metric("If fear falls by one fifth", "-" + rs(Math.abs(r.fear_falls)), "neg")}${metric("No profit, no loss at expiry", fmt(r.even))}${metric("Move needed", pc(r.move))}${metric("Normal day move in this price", r.day_move + "%")}${metric("Expected volatility", r.iv + "%")}</div>` +
    `<h3>Value on the next days, if the price stays still</h3><div class="scroll">` + tblL(["*After", "Worth"], r.week.map((x, i) => `<tr><td class="l">${i + 1} ${i ? "days" : "day"}</td><td>${rs(Math.round(x))}</td></tr>`)).replace("<table", '<table class="tight"') + `</div><p class="hint" style="margin-top:8px">A formula estimate (Black-Scholes) before charges. Real prices can differ. It does not say up or down.</p>`; } catch (e) { $("tOtOut").innerHTML = ""; err(e); } }
async function tAddPlan() { try { const r = await post("/api/tools/add_plan", {capital: val("apCap"), risk_pct: val("apPct"), entry: val("apE"), stop: val("apS"), lot: val("apL"), parts: val("apN")});
  $("tApOut").innerHTML = box(r.qty ? "ok2" : "err", `<b>${esc(r.say)}</b>`) + (r.qty ? r.rows.map(x => `<p style="margin:8px 0"><b>Part ${x.part}:</b> buy ${r.qty} at ${fmt(x.buy)}. Put all stops at ${fmt(x.stop)}. If the stop is hit: <span class="${cls(x.if_hit)}">${rs(x.if_hit)}</span></p>`).join("") + `<div class="grid" style="margin-top:12px">${metric("Money used, all parts", rs(r.used))}${metric("Times your money", r.times + "x")}${metric("If price falls 10% overnight", "-" + rs(r.fall10), "neg")}${metric("If it falls 20%", "-" + rs(r.fall20), "neg")}</div>` + (r.times > 1 ? box("warn", "<b>This is more than your own money.</b> Use fewer parts or a wider stop.") : "") : "") +
    `<p class="hint" style="margin-top:8px">Before costs. We tested adding on 11,412 breakouts in NSE shares since 2006: the average trade was a little better (+0.16R, not +0.10R), but only 23% won and it lost since 2024. It is not proven.</p>`; } catch (e) { $("tApOut").innerHTML = ""; err(e); } }
async function tPeg() { try { const r = await post("/api/tools/peg", {pe: val("pgPe"), growth: val("pgG")}); $("tPgOut").innerHTML = box(r.peg < .75 ? "ok2" : "warn", `<b>${r.peg}.</b> ${esc(r.say)} Below 0.75 is what the book looks for. The growth is only a guess.`); } catch (e) { $("tPgOut").innerHTML = ""; err(e); } }
async function tMagic() { try { const r = await post("/api/tools/magic", {text: val("mgText")}); $("tMgOut").innerHTML = r.rows.map((x, i) => `<p style="margin:8px 0"><b>${i + 1}. ${esc(x.name)}</b>: total ${x.total}. ROCE ${x.roce}% (rank ${x.r_roce}), profit for the price ${x.yield}% (rank ${x.r_yield})</p>`).join("") + `<p class="hint" style="margin-top:8px">Lowest total is best. It compares only the companies you typed. The book buys 20 to 30 of them and holds for a year. It is not a buy list.</p>`; } catch (e) { $("tMgOut").innerHTML = ""; err(e); } }

/* ---------- buyback: how many shares must be taken to make money ---------- */
function tBuyback() {
  const now = +$("bbNow").value, bb = +$("bbBuy").value, acc = +$("bbAcc").value / 100, fall = +$("bbFall").value / 100;
  if (!(now > 0 && bb > 0) || !(acc >= 0 && acc <= 1) || !(fall >= 0 && fall < 1)) return $("tBbOut").innerHTML = box("err", "Fill in both prices. Percentages must be between 0 and 100.");
  const up = bb / now - 1, cost = .004, need = (cost + fall) / (up + fall), net = acc * up - (1 - acc) * fall - cost, old = up >= .2 ? [26, 5.6, 17] : [34, 3.4, 24], was = (old[0] * up - (100 - old[0]) * old[1] / 100) / 100 - cost, n = Math.floor(200000 / now);
  $("tBbOut").innerHTML = (up <= 0 ? box("err", "<b>No reason to join.</b> The market price is already higher than the buyback price.") :
      need > 1 ? box("err", "<b>It cannot pay.</b> Even if all your shares are taken, costs are higher than the gain.") :
      box(net > 0 ? "ok2" : "warn", `<b>At least ${Math.ceil(need * 100)}% of your shares must be taken just to break even.</b> With your guess of ${Math.round(acc * 100)}% you would ${net >= 0 ? "make" : "lose"} about ${Math.abs(net * 100).toFixed(1)}% before tax.`) +
      `<div class="grid" style="margin-top:12px">${metric("Extra price offered", pc(+(up * 100).toFixed(1)), cls(up))}${metric("Most shares for the small-holder part", n)}${metric("Result on that many", rs(Math.round(n * now * net)), cls(net))}</div>` +
      (up < .1 ? "" : box(was > 0 ? "ok2" : "warn", `<b>If it goes like old deals with this much extra:</b> ${old[0]}% of shares taken and the rest down ${old[1]}% (average of ${old[2]} deals). Then you would ${was >= 0 ? "make" : "lose"} about ${Math.abs(was * 100).toFixed(1)}% before tax.`))) +
    `<p class="hint" style="margin-top:10px">Small holder means shares worth ₹2 lakh or less on the record date. You must buy at least one market day before the record date. We checked 51 buybacks from 2024 to 2026: about 4 in 10 shares were taken on average, the rest fell about 3.5%, and the average result was +1.6% a deal with wins only 55% of the time. That is not good enough to call proven. The higher the extra price, the fewer shares were taken.</p>`;
}

/* ---------- Monthly ideas, fake money ---------- */
const mBox = (v, name) => box("warn", v.days < 120 ? `Too early to judge: ${v.days} of at least 120 market days.` : `${v.days} market days done.`) +
  `<div class="grid" style="margin-top:12px">${metric("Fake money now", rs(v.money), cls(v.pct))}${metric("Result", pc(v.pct), cls(v.pct))}${metric(name, pc(v.market_pct), cls(v.market_pct || 0))}${metric("Worst fall", v.fall + "%")}</div>`;
async function bandNow() {
  $("bandNow").innerHTML = '<div class="loading">Reading the prices...</div>';
  try { const r = await api("/api/band/now"); $("bandNow").innerHTML = r.rows.map(x => box(x.hold ? "ok2" : "warn", `<b>${esc(x.name)}: ${x.hold ? "the rule is holding" : "the rule is out"}.</b> Price ${fmt(x.price)} at ${esc(x.at)}. ` + (x.hold ? `It sells if a candle closes under ${fmt(x.middle)}.` : `It buys if a candle closes above ${fmt(x.upper)}.`))).join("") +
    '<p class="hint" style="margin-top:8px">If the rule is already holding, do not jump in late. Wait for the next fresh signal. Prices can be a few minutes late. Fake money only for now.</p>'; } catch (e) { $("bandNow").innerHTML = ""; err(e); }
}
async function bandGo() {
  try { const b = await api("/api/band");
    $("mBand").innerHTML = !b.started ? '<p class="hint">The fake-money test starts after the next daily run.</p>' : mBox(b, "Just holding Nifty") +
      (b.open.length ? "<h3>Holding now</h3>" + b.open.map(x => `<p>${esc(x.market)}: bought at ${fmt(x.price)}, last price ${fmt(x.now)}</p>`).join("") : '<p class="hint" style="margin-top:10px">No open trade. It waits for a fresh signal.</p>') +
      (b.trades.length ? "<div class=\"scroll\" style=\"margin-top:10px\">" + tblL(["*Market", "Result", "Bought", "At", "Sold", "At"], b.trades.map(x => `<tr><td class="l">${esc(x.market)}</td><td class="${cls(x.pct)}">${pc(x.pct)}</td><td>${x.bought.slice(0, 16)}</td><td>${fmt(x.entry)}</td><td>${x.sold.slice(0, 16)}</td><td>${fmt(x.exit)}</td></tr>`)) + "</div>" : "");
  } catch (e) { $("mBand").innerHTML = ""; err(e); }
}
async function mGo() {
  bandGo();
  $("mTurn").innerHTML = '<div class="loading">Loading...</div>';
  try { const r = await api("/api/monthly"), d = r.dates, t = r.turn;
    $("mTurn").innerHTML = box(d.action ? "ok2" : "warn", d.action === "buy" ? "<b>Today is the buy day.</b> Fake money only for now." : d.action === "sell" ? "<b>Today is the sell day.</b>" :
        d.in ? `<b>Inside the window.</b> Sell day: ${d.sell}. Next buy day: ${d.next_buy}.` : `<b>Stay out now.</b> Buy day: ${d.buy}. Sell day: ${d.sell}.`) +
      (d.sure ? "" : box("warn", "NSE has not given the holiday list for this year yet, so the dates may move.")) + (t ? mBox(t, "Just holding Nifty") +
      (t.trades.length ? "<div class=\"scroll\" style=\"margin-top:10px\">" + tblL(["Bought", "At", "Sold", "At", "Result"], t.trades.map(x => `<tr><td>${x.bought}</td><td>${fmt(x.entry)}</td><td>${x.sold}</td><td>${fmt(x.exit)}</td><td class="${cls(x.pct)}">${pc(x.pct)}</td></tr>`)) + "</div>" : "") : '<p class="hint">The fake-money test starts after the next daily run.</p>');
    [["mTop", r.top, 10], ["mSmall", r.small, 20]].forEach(([id, k, n]) => $(id).innerHTML = k ? mBox(k, "Average stock") + (k.good ? "" : box("warn", "The average stock is below its 100-day average, so this idea stays in cash.")) +
      `<h3>Strongest ${n} today</h3><p>${k.list.map(esc).join(", ") || "-"}</p><p class="hint">This is a list for study, not a buy list. The bot changes its stocks only at the end of the month.</p>` +
      (k.open.length ? "<h3>Holding now</h3><div class=\"scroll\">" + tblL(["*Stock", "Result", "Bought", "At", "Now"], k.open.map(x => `<tr><td class="l"><b>${esc(x.stock)}</b></td><td class="${cls(x.pct)}">${pc(x.pct)}</td><td>${x.bought}</td><td>${fmt(x.entry)}</td><td>${fmt(x.now)}</td></tr>`)) + "</div>" : "")
      : '<p class="hint">The fake-money test starts after the next daily run.</p>');
    const s = r.strangle, q = s && s.open;
    $("mOpt").innerHTML = !s || !s.started ? '<p class="hint">The fake-money test starts after the next daily run.</p>' : box("warn", s.finished < s.need ? `Too early to judge: ${s.finished} of at least ${s.need} finished trades. That takes about a year.` : `${s.finished} trades done.`) +
      (q ? `<h3>Open now</h3><div class="grid">${metric("Sold call", fmt(q.call.strike))}${metric("Sold put", fmt(q.put.strike))}${metric("Premium got", fmt(q.sold))}${metric("Cost to close", fmt(q.value))}${metric("Now, one lot", rs(q.rs), cls(q.rs))}${metric("Margin needed, about", rs(q.margin))}</div><p class="hint" style="margin-top:8px">Expiry ${q.expiry}. Close at ${fmt(q.goal)} (profit), at ${fmt(q.stop)} (loss), or 21 days before expiry. Sold on ${q.day}.</p>` : `<p class="hint">No open trade. It sells again about 45 days before a monthly expiry.</p>`) +
      (s.trades.length ? "<h3>Finished</h3><div class=\"scroll\">" + tblL(["Sold", "One lot", "On margin", "Closed", "*Why"], s.trades.map(x => `<tr><td>${x.sold_on}</td><td class="${cls(x.rs)}">${rs(x.rs)}</td><td class="${cls(x.pct)}">${pc(x.pct)}</td><td>${x.left_on}</td><td class="l">${esc(x.why)}</td></tr>`)) + "</div>" : "");
    $("mMix").innerHTML = r.mix ? `<p class="hint" style="margin-top:10px"><b>Fake money so far:</b> ${pc(r.mix.pct)} (${r.mix.days} ${r.mix.days === 1 ? "day" : "days"}).</p>` : '<p class="hint" style="margin-top:10px">The fake-money result shows here after the first daily runs.</p>';
  } catch (e) { $("mTurn").innerHTML = ""; err(e); }
}
async function mOld() {
  try { const r = await api("/static/monthly.json"), part = (x, name, years, note) => `<h3>On old prices, ${years}</h3><div class="grid">${metric("Profit a year", x.bot[0] + "%", "pos")}${metric(name, x.market[0] + "%")}${metric("Worst fall", x.bot[1] + "%", "neg")}${metric(name + " fell", x.market[1] + "%", "neg")}</div><p style="margin:14px 0 4px">Growth of ₹1 before tax: idea (green), ${name.toLowerCase()} (dashed)</p>${labSpark(x.curve, x.market_curve)}` + box("warn", note) +
      `<details class="lrn"><summary>Year by year</summary><div class="scroll">` + tbl(["Year", "Idea", name], [...x.years].reverse().map(y => `<tr><td>${y[0]}</td><td class="${cls(y[1])}">${pc(y[1])}</td><td class="${cls(y[2])}">${pc(y[2])}</td></tr>`)) + "</div></details>";
    $("mBandOld").innerHTML = part(r.band, "Holding Nifty", "2012 to 2026", "<b>It makes a little less than holding Nifty, but falls much less.</b> It passed on old years we had never used, but only just. In 2024 to 2026 it made 3.8% a year. Costs of 0.1% a trade are counted. Money that waits can earn in a liquid fund: with that, 13.1% a year.");
    $("mTurnOld").innerHTML = part(r.turn, "Holding Nifty", "1996 to 2026", "<b>Not proven for the future.</b> It was strong for 28 years, but made almost nothing in 2024, 2025 and 2026. Money kept in a liquid fund on the other days can add about 4% a year. That is not counted here.");
    $("mTopOld").innerHTML = part(r.top, "Average stock", "2006 to 2026", "<b>Big falls are normal here.</b> It once fell 41% and lost money in several years. When we changed the stocks on other days of the month, it made 15.7% to 19% a year, so expect less than the number above.");
    $("mSmallOld").innerHTML = part(r.small, "Average stock", "2006 to 2026", "<b>Smaller companies are harder to buy and sell.</b> We counted 0.5% cost on each side. With 1% it made 18% a year, not 22.8%. When we changed the stocks on other days of the month, it made 17% to 23% and fell up to 44%. Expect less than the number above.");
    $("mOptOld").innerHTML = "<h3>Real NSE prices, 2011 to 2026</h3>" + box("err", "<b>It works only on the famous day.</b> Selling 45 days before expiry looked very good. A few days earlier or later, most of the profit is gone. That is luck, not a strategy. The worst single trade lost more than half of the margin.") +
      `<div class="scroll">` + tbl(["Sell before expiry", "Won", "A year, on margin", "Worst year"], r.option.map(x => `<tr><td>${x[0]}</td><td>${x[1]}%</td><td class="${cls(x[2])}">${pc(x[2])}</td><td class="neg">${x[3]}%</td></tr>`)).replace("<table", '<table class="tight"') + "</div>";
    $("mTube").innerHTML = tblL(["*Idea", "*Answer", "*Our result", "*Channel"], r.youtube.map(x => `<tr><td class="l"><b>${esc(x[0])}</b></td><td class="l">${esc(x[3])}</td><td class="l">${esc(x[2])}</td><td class="l">${esc(x[1])}</td></tr>`));
  } catch (e) { err(e); }
}
PLUS.month = () => { mGo(); if (!$("mTube").innerHTML) mOld(); };

/* ---------- Home: can we use real money yet? ---------- */
const readyGo = async () => {
  try { const r = await api("/api/ready"), word = {wait: "Not yet", no: "No, a check failed", stop: "Stop, it fell too much", ready: "All checks met"};
    $("readyOut").innerHTML = !r.ideas.length ? '<p class="hint">The fake-money results show here after the next daily run.</p>' :
      box(r.ready.length ? "ok2" : "warn", r.ready.length ? `<b>All checks are met for: ${r.ready.map(esc).join(", ")}.</b> That is not a promise of profit. If you start, use a small amount you can afford to lose.` :
        `<b>Not yet.</b> Every idea must first do well for ${r.need} market days with fake money.` + (r.earliest ? ` The earliest date is <b>${new Date(r.earliest + "T00:00").toLocaleDateString("en-GB", {day: "numeric", month: "long", year: "numeric"})}</b>.` : "")) +
      r.ideas.map(x => `<details class="lrn"><summary><b>${esc(x.name)}</b>: ${word[x.state]}. Day ${x.days} of ${r.need}</summary>` + x.checks.map(c => `<p style="margin:6px 0"><span class="${c[1] ? "pos" : ""}">${c[1] ? "✓ Yes" : "Not yet"}</span>: ${esc(c[0])} <small style="color:var(--mute)">(${esc(c[2])})</small></p>`).join("") + "</details>").join("");
  } catch (e) { $("readyOut").innerHTML = '<p class="hint">Could not load this now. Try again in a few minutes.</p>'; }
};
PLUS.home = readyGo;
readyGo();
