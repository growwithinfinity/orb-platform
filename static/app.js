
const CFG = [
  ["or_start","Range start","text","09:15"],["or_end","Range end","text","09:45"],["exit_time","Time exit","text","14:30"],
  ["min_range","Skip if range < (pts)","number",40],["max_range","Skip if range > (pts, 0=off)","number",0],
  ["sl_mode","SL mode","select",["range","points","percent"]],["sl_points","SL points","number",30],["sl_percent","SL percent","number",0.5],
  ["rr","Reward : Risk","number",2],["use_target","Use target","select",["yes","no (time exit only)"]],
  ["ema_period","Trend filter EMA (0=off)","number",0],
  ["qty","Quantity (fixed sizing)","number",65],["slippage_pts","Slippage (pts/side)","number",2],["commission_pct","Commission % /side","number",0.03],
  ["capital","Capital (Rs)","number",1000000]
];
const RISK = [
  ["enabled","Risk gate","select",["on","off"]],["sizing","Sizing","select",["fixed","risk"]],["lot_size","Lot size (verify!)","number",65],
  ["max_lots","Max lots","number",5],["max_loss_per_trade","Max loss / trade (Rs)","number",15000],
  ["max_daily_loss","Max daily loss (Rs)","number",20000],["max_drawdown_pct","Kill switch: drawdown %","number",15]
];
const $ = id => document.getElementById(id);
function build(grid, fields, pre) {
  fields.forEach(([k,label,type,def]) => {
    const d = document.createElement("div");
    d.innerHTML = `<label>${label}</label>` + (type === "select"
      ? `<select id="${pre}${k}">${def.map(o=>`<option>${o}</option>`).join("")}</select>`
      : `<input id="${pre}${k}" type="${type}" step="any" value="${def}">`);
    $(grid).appendChild(d);
  });
}
build("cfgGrid", CFG, "f_"); build("riskGrid", RISK, "r_");
function readAll() {
  const config = {}, risk = {}; let capital = 1000000;
  CFG.forEach(([k,,type]) => { const v = $("f_"+k).value;
    if (k === "capital") capital = parseFloat(v);
    else if (k === "use_target") config[k] = v === "yes";
    else config[k] = type === "number" ? parseFloat(v) : v; });
  ["qty","ema_period"].forEach(k => config[k] = Math.round(config[k]));
  RISK.forEach(([k,,type]) => { const v = $("r_"+k).value;
    risk[k] = k === "enabled" ? v === "on" : (type === "number" ? parseFloat(v) : v); });
  ["lot_size","max_lots"].forEach(k => risk[k] = Math.round(risk[k]));
  return { config, risk, capital };
}
async function api(path, opts) {
  const r = await fetch(path, opts);
  if (r.status === 401) location.href = "/login";
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail) || r.statusText);
  return j;
}
const post = (p, b) => api(p, { method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify(b||{}) });
const fmt = n => (n == null ? "-" : Number(n).toLocaleString("en-IN", {maximumFractionDigits:2}));
const cls = n => n > 0 ? "pos" : n < 0 ? "neg" : "";
const tbl = (head, rows) => `<table><tr>${head.map(h=>`<th>${h}</th>`).join("")}</tr>${rows.join("")}</table>`;
function err(e) { toast(e.message || String(e), "err"); }

function showData(i) {
  const el = $("dataInfo"); window.FX && FX.onData(i);
  if (!i.loaded) { el.className = "banner warn"; el.textContent = "No data loaded."; return; }
  el.className = "banner " + (i.synthetic ? "warn" : "ok2");
  el.textContent = `${i.source} · ${i.bars} bars · ${i.days} days · ${i.bar_minutes}-min · ${i.from.slice(0,10)} → ${i.to.slice(0,10)}` +
    (i.synthetic ? "  ⚠ synthetic data: results are meaningless for real trading" : i.days < 200 ? "  ⚠ under 200 days: too little data to trust results" : "");
}
async function loadSynthetic() { try { showData(await post("/api/data/synthetic", {days: +$("synDays").value})); } catch(e){ err(e); } }
async function updateStore() { try { $("dataInfo").textContent="Downloading..."; const i = await post("/api/data/store/update", {}); showData(i); toast("Done. New bars added: " + i.added_bars + ". Total days saved: " + i.days, "ok"); } catch(e){ err(e); } }
async function loadStore() { try { showData(await post("/api/data/store/load", {})); } catch(e){ err(e); } }
async function saveUpstoxToken() { try { const r = await post("/api/upstox/token", {token: $("upTok").value}); $("upTok").value=""; $("dataInfo").textContent = r.connected ? "Upstox connected. Nifty now: " + r.nifty : "Token saved but Upstox said: " + r.why; } catch(e){ err(e); } }
async function loadUpstox() { try { $("dataInfo").textContent="Fetching from Upstox (about 30 sec)..."; showData(await post("/api/data/upstox", {})); } catch(e){ err(e); } }
async function loadYahoo() { try { $("dataInfo").textContent="Fetching..."; showData(await post("/api/data/yahoo", {})); } catch(e){ err(e); } }
async function uploadCsv() {
  const f = $("csv").files[0]; if (!f) return toast("Choose a CSV first", "err");
  const fd = new FormData(); fd.append("file", f);
  try { showData(await api("/api/data/upload", {method:"POST", body: fd})); } catch(e){ err(e); }
}

let LAST = null, TAB = "trades";
async function runBacktest() {
  $("runBtn").disabled = true; $("runMsg").textContent = "Running...";
  try { LAST = await post("/api/backtest", readAll()); renderResult(); $("runMsg").textContent = ""; }
  catch(e) { $("runMsg").textContent = ""; err(e); }
  $("runBtn").disabled = false;
}
function renderResult() {
  const r = LAST; $("resultCard").style.display = "";
  $("synthWarn").innerHTML = r.data.synthetic ? `<div class="banner warn">Synthetic random data. This only proves the software works, not that the strategy makes money.</div>` : "";
  $("haltWarn").innerHTML = r.halted ? `<div class="banner err">${r.halted}</div>` : "";
  const m = r.metrics;
  if (m.total_pnl === undefined) { $("metrics").innerHTML = `<div class="banner warn">${m.note || "No trades"}${m.blocked ? " ("+m.blocked+" entries blocked by risk gate)" : ""}</div>`; $("chart").innerHTML = ""; $("resTabs").innerHTML = ""; $("resBody").innerHTML = tabBlocked(); return; }
  const items = [
    ["Total PnL", fmt(m.total_pnl), cls(m.total_pnl)], ["Return", m.return_pct+"%", cls(m.return_pct)],
    ["Max drawdown", fmt(m.max_drawdown), "neg"], ["Max DD %", m.max_drawdown_pct+"%", ""],
    ["Trades", m.trades, ""], ["Blocked by risk gate", m.blocked, m.blocked ? "neg" : ""],
    ["Win rate", m.win_rate_pct+"%", ""], ["Profit factor", m.profit_factor ?? "∞", ""],
    ["Expectancy / trade", fmt(m.expectancy), cls(m.expectancy)], ["Avg R", m.avg_r, cls(m.avg_r)],
    ["Avg win", fmt(m.avg_win), "pos"], ["Avg loss", fmt(m.avg_loss), "neg"],
    ["PnL before costs", fmt(m.gross_before_costs), ""], ["Total costs", fmt(m.total_costs), "neg"],
    ["Worst losing streak", m.longest_losing_streak, ""], ["Exits", Object.entries(m.exits).map(([k,v])=>k+":"+v).join(" "), ""]
  ];
  $("metrics").innerHTML = items.map(([k,v,c]) => `<div class="metric"><small>${k}</small><b class="${c}">${v}</b></div>`).join("");
  drawChart(r.equity.map(p => p.equity)); renderTabs();
  window.FX && FX.onBacktest(r);
}
function renderTabs() {
  const names = [["trades","Trades"],["stats","Detailed stats"],["blocked","Blocked entries"]];
  $("resTabs").innerHTML = names.map(([k,n]) => `<button class="${TAB===k?"on":""}" onclick="TAB='${k}';renderTabs()">${n}</button>`).join("");
  $("resBody").innerHTML = TAB === "trades" ? tabTrades() : TAB === "stats" ? tabStats() : tabBlocked();
}
function tabTrades() {
  return tbl(["Entry","Exit","Side","Qty","Entry px","Exit px","Reason","Risk","R","Costs","PnL"], LAST.trades.map(t =>
    `<tr><td>${t.entry_ts.slice(0,16).replace("T"," ")}</td><td>${t.exit_ts.slice(11,16)}</td><td>${t.side}</td><td>${t.qty}</td><td>${fmt(t.entry)}</td><td>${fmt(t.exit)}</td><td>${t.reason}</td><td>${fmt(t.risk)}</td><td>${t.r}</td><td>${fmt(t.cost)}</td><td class="${cls(t.pnl)}">${fmt(t.pnl)}</td></tr>`));
}
function tabBlocked() {
  if (!LAST.blocked.length) return `<p style="color:var(--mute)">No entries were blocked.</p>`;
  return tbl(["Time","Side","Price","Reason(s)"], LAST.blocked.map(b => `<tr><td>${b.ts.slice(0,16).replace("T"," ")}</td><td>${b.side}</td><td>${fmt(b.price)}</td><td style="text-align:left;white-space:normal">${b.reasons.join("; ")}</td></tr>`));
}
function grp(title, rows) {
  return `<h3>${title}</h3>` + tbl(["","Trades","PnL","Win %","Profit factor"], rows.map(g => `<tr><td>${g.key}</td><td>${g.trades}</td><td class="${cls(g.pnl)}">${fmt(g.pnl)}</td><td>${g.win_rate_pct}</td><td>${g.profit_factor ?? "-"}</td></tr>`));
}
function tabStats() {
  const s = LAST.stats; if (!s.by_month) return "<p>No stats.</p>";
  return `<div class="banner ${s.significance_note.startsWith("Not") ? "warn" : "ok2"}" style="margin-top:0">t-stat of expectancy: ${s.t_stat_expectancy ?? "-"} &middot; ${s.significance_note}</div>
    <div class="grid" style="margin-top:8px"><div class="metric"><small>Sharpe (daily, annualised)</small><b>${s.sharpe_daily_annualised ?? "-"}</b></div>
    <div class="metric"><small>Best trade</small><b class="pos">${fmt(s.best_trade)}</b></div><div class="metric"><small>Worst trade</small><b class="neg">${fmt(s.worst_trade)}</b></div></div>` +
    grp("By month", s.by_month) + grp("By weekday", s.by_weekday) + grp("By side", s.by_side) + grp("By exit reason", s.by_exit);
}
function drawChart(v, id = "chart") {
  const W = 1000, H = 240, p = 8, min = Math.min(...v), max = Math.max(...v), span = (max - min) || 1;
  const x = i => p + i * (W - 2*p) / Math.max(v.length - 1, 1), y = a => H - p - (a - min) * (H - 2*p) / span;
  const path = v.map((a,i) => (i ? "L" : "M") + x(i).toFixed(1) + " " + y(a).toFixed(1)).join(" ");
  const up = v[v.length-1] >= v[0], col = up ? "#19E58C" : "#FF3B5C", gid = "g" + id;
  $(id).innerHTML = `<defs><linearGradient id="${gid}" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="${col}" stop-opacity=".35"/><stop offset="1" stop-color="${col}" stop-opacity="0"/></linearGradient></defs>` +
    `<line x1="0" x2="${W}" y1="${y(v[0])}" y2="${y(v[0])}" stroke="#8a97a9" stroke-opacity=".4" stroke-dasharray="4"/>` +
    `<path d="${path} L ${x(v.length-1)} ${H} L ${x(0)} ${H} Z" fill="url(#${gid})" class="fadein"/>` +
    `<path d="${path}" pathLength="1" class="draw" fill="none" stroke="${col}" stroke-width="2.4" stroke-linejoin="round" vector-effect="non-scaling-stroke" style="filter:drop-shadow(0 0 6px ${col})"/>` +
    `<text x="10" y="16" fill="#8a97a9" font-size="12">${fmt(max)}</text><text x="10" y="${H-10}" fill="#8a97a9" font-size="12">${fmt(min)}</text>`;
}

async function runCompare() {
  try { $("runMsg").textContent = "Comparing..."; const r = await post("/api/compare", readAll()); $("runMsg").textContent = "";
    $("cmpCard").style.display = "";
    $("cmpBody").innerHTML = `<div class="banner warn" style="margin-top:0">${r.warning}</div>` + tbl(["Variant","Trades","PnL","Win %","Profit factor","Max DD","Costs","Avg R"],
      r.rows.map(x => `<tr><td>${x.label}</td><td>${x.trades}</td><td class="${cls(x.pnl)}">${fmt(x.pnl)}</td><td>${x.win_rate_pct ?? "-"}</td><td>${x.profit_factor ?? "-"}</td><td>${fmt(x.max_drawdown)}</td><td>${fmt(x.costs)}</td><td>${x.avg_r ?? "-"}</td></tr>`));
  } catch(e) { $("runMsg").textContent = ""; err(e); }
}
async function runOOS() {
  try { const r = await post("/api/outofsample", readAll()); $("cmpCard").style.display = "";
    const row = (n, m) => `<tr><td>${n}</td><td>${m.days}</td><td>${m.trades}</td><td class="${cls(m.total_pnl)}">${fmt(m.total_pnl)}</td><td>${m.win_rate_pct ?? "-"}</td><td>${m.profit_factor ?? "-"}</td><td>${fmt(m.max_drawdown)}</td></tr>`;
    $("cmpBody").innerHTML = `<div class="banner warn" style="margin-top:0">${r.note} Split date: ${r.split_date}</div>` +
      tbl(["Period","Days","Trades","PnL","Win %","Profit factor","Max DD"], [row("TRAIN (first 70%)", r.train), row("TEST (last 30%)", r.test)]);
  } catch(e) { err(e); }
}

async function runMC() {
  try { if (!LAST) await runBacktest();
    const r = await post("/api/timemachine/trades", {n_sims: 10000, horizon: +$("mcH").value, ruin_pct: +$("mcRuin").value});
    const f = r.final_pnl;
    $("mcOut").innerHTML = `<div class="grid"><div class="metric"><small>Bad luck (5th %ile)</small><b class="${cls(f.p5)}">${fmt(f.p5)}</b></div>
      <div class="metric"><small>Typical (median)</small><b class="${cls(f.median)}">${fmt(f.median)}</b></div>
      <div class="metric"><small>Good luck (95th %ile)</small><b class="${cls(f.p95)}">${fmt(f.p95)}</b></div>
      <div class="metric"><small>Chance of losing money</small><b>${r.prob_loss_pct}%</b></div>
      <div class="metric"><small>Chance drawdown &gt; ${r.prob_drawdown_over_pct.limit}%</small><b>${r.prob_drawdown_over_pct.prob}%</b></div>
      <div class="metric"><small>Median / worst-5% drawdown</small><b>${r.max_drawdown_pct.median}% / ${r.max_drawdown_pct.p95}%</b></div></div>
      <svg class="chart" id="mcChart" viewBox="0 0 1000 200" preserveAspectRatio="none" style="height:160px;margin-top:8px"></svg>
      <p style="color:var(--mute);margin:4px 0 0">Based on ${r.based_on_trades} backtest trades, ${r.horizon_trades} future trades, ${r.n_sims} simulations. If the bad-luck number is a big loss, the backtest profit may just be luck.</p>`;
    const all = r.sample_paths.flat(), mn = Math.min(...all), mx = Math.max(...all), sp = (mx-mn)||1, n = r.sample_paths[0].length;
    $("mcChart").innerHTML = r.sample_paths.map(p => `<path d="${p.map((a,i)=>(i?"L":"M")+(i*1000/(n-1)).toFixed(1)+" "+(195-(a-mn)*190/sp).toFixed(1)).join(" ")}" fill="none" stroke="#4c9aff" stroke-opacity=".35" vector-effect="non-scaling-stroke"/>`).join("") +
      `<line x1="0" x2="1000" y1="${195-(0-mn)*190/sp}" y2="${195-(0-mn)*190/sp}" stroke="#8b95a3" stroke-dasharray="4"/>`;
  } catch(e) { err(e); }
}
async function runDay() {
  try { const r = await post("/api/timemachine/day", {side:$("tmSide").value, entry:+$("tmEntry").value, sl:+$("tmSl").value, tp:$("tmTp").value, entry_time:$("tmTime").value});
    const c = x => `${x.pct}% <small style="color:var(--mute)">(${x.ci95[0]}–${x.ci95[1]})</small>`;
    const vc = r.verdict === "TRADE" ? "pos" : "neg";
    $("dayOut").innerHTML = `<div class="banner ${r.verdict === "TRADE" ? "ok2" : "warn"}" style="margin-top:0"><b class="${vc}" style="font-size:20px">Verdict: ${r.verdict}</b> &mdash; ${r.verdict_why}</div>
      <div class="grid"><div class="metric"><small>Target first</small><b class="pos">${c(r.target_first)}</b></div>
      <div class="metric"><small>Stop first</small><b class="neg">${c(r.stop_first)}</b></div>
      <div class="metric"><small>Still open at exit time</small><b>${c(r.open_at_close)}</b></div>
      <div class="metric"><small>Worst day</small><b class="neg">${r.worst_r} R</b></div>
      <div class="metric"><small>Average result</small><b class="${cls(r.avg_points)}">${r.avg_points} pts (${r.avg_r} R)</b></div></div>
      ${r.simulated ? `<h3 style="margin-bottom:4px">${r.simulated.sims.toLocaleString()} simulated sessions</h3><div class="grid">
        <div class="metric"><small>Target first</small><b class="pos">${(r.simulated.p_target*100).toFixed(1)}%</b></div>
        <div class="metric"><small>Stop first</small><b class="neg">${(r.simulated.p_stop*100).toFixed(1)}%</b></div>
        <div class="metric"><small>Still open at exit</small><b>${(r.simulated.p_neither*100).toFixed(1)}%</b></div>
        <div class="metric"><small>Average result</small><b class="${cls(r.simulated.avg_r)}">${r.simulated.avg_r} R</b></div>
        <div class="metric"><small>Closes above entry</small><b>${(r.simulated.p_green*100).toFixed(1)}%</b></div></div>
        <p style="color:var(--mute);margin:4px 0 0">${r.simulated.note} Drawn from ${r.simulated.pool_days} real past sessions. Below: the real past days.</p>` : ""}
      <svg class="chart" id="fanChart" viewBox="0 0 1000 260" preserveAspectRatio="none" style="height:220px;margin-top:8px"></svg>
      <p style="color:var(--mute);margin:6px 0 0">Green = paths that hit the target, red = hit the stop, grey = still open at exit time (${r.fan.length} of ${r.historical_days_used} past days drawn). ${r.historical_days_used} past days used. ${r.note}</p>`;
    const sgn = $("tmSide").value === "long" ? 1 : -1, tpP = r.target_points, slP = r.risk_points;
    const maxLen = Math.max(...r.fan.map(f => f.p.length)), hi = Math.max(tpP ?? 0, ...r.fan.flatMap(f => f.p)) * 1.05, lo = Math.min(-slP, ...r.fan.flatMap(f => f.p)) * 1.05, spn = (hi - lo) || 1;
    const Y = v => (255 - (v - lo) * 250 / spn).toFixed(1), col = {0: "#8b95a3", 1: "#2ecc71", 2: "#ff5c5c"};
    $("fanChart").innerHTML = r.fan.map(f => `<path d="${f.p.map((a,i)=>(i?"L":"M")+(i*1000/(maxLen-1)).toFixed(1)+" "+Y(a)).join(" ")}" fill="none" stroke="${col[f.o]}" stroke-opacity=".45" vector-effect="non-scaling-stroke"/>`).join("") +
      (tpP != null ? `<line x1="0" x2="1000" y1="${Y(tpP)}" y2="${Y(tpP)}" stroke="#2ecc71" stroke-dasharray="6"/>` : "") +
      `<line x1="0" x2="1000" y1="${Y(-slP)}" y2="${Y(-slP)}" stroke="#ff5c5c" stroke-dasharray="6"/><line x1="0" x2="1000" y1="${Y(0)}" y2="${Y(0)}" stroke="#8b95a3" stroke-dasharray="3"/>`;
  } catch(e) { err(e); }
}

async function paperReset() { try { renderPaper(await post("/api/paper/reset", {...readAll(), require_approval: $("reqAppr").value === "1", use_guard: !!$("useGuard").value})); } catch(e){ err(e); } }
async function paperReplay(resume) { try { renderPaper(await post("/api/paper/replay", {days: +$("repDays").value, resume})); } catch(e){ err(e); } }
async function paperState() { renderPaper(await api("/api/paper/state")); }
async function decide(id, what) { try { renderPaper(await post(`/api/paper/${what}/${id}`)); $("resumeBtn").style.display = ""; } catch(e){ err(e); } }
function renderPaper(s) {
  if (s.session === null) { $("paper").innerHTML = "<pre>No session.</pre>"; return; }
  const op = s.open_position ? `${s.open_position.side} ${s.open_position.qty} @ ${s.open_position.price}` : "flat";
  const rg = s.opening_range.high != null ? `${s.opening_range.low} – ${s.opening_range.high}` : "n/a";
  const pend = s.pending_orders.filter(p => p.status === "pending");
  $("resumeBtn").style.display = (s.replay_remaining > 0) ? "" : "none";
  $("paper").innerHTML = PLUS.paperGuard(s) + (s.risk_halted ? `<div class="banner err">${s.risk_halted}</div>` : "") + `<div class="grid">
    <div class="metric"><small>Paper capital</small><b>${fmt(s.capital)}</b></div>
    <div class="metric"><small>Position</small><b>${op}</b></div>
    <div class="metric"><small>Today's range</small><b>${rg}</b></div>
    <div class="metric"><small>Bars / blocked entries</small><b>${s.bars_seen} / ${s.blocked.length}</b></div></div>` +
    (pend.length ? `<h3>Waiting for your approval</h3>` + pend.map(p => `<div class="banner warn">#${p.id}: <b>${p.side} ${p.qty}</b> near ${p.signal_price}, stop ${p.sl}, target ${p.tp ?? "none"}
      <button class="ok" onclick="decide(${p.id},'approve')">Approve</button> <button class="no" onclick="decide(${p.id},'reject')">Reject</button></div>`).join("") : "") +
    `<h3>Closed paper trades</h3><div class="scroll">` + tbl(["Entry","Exit","Side","Entry px","Exit px","Reason","PnL"], s.closed_trades.map(t =>
      `<tr><td>${t.entry_ts.slice(0,16).replace("T"," ")}</td><td>${t.exit_ts.slice(11,16)}</td><td>${t.side}</td><td>${fmt(t.entry)}</td><td>${fmt(t.exit)}</td><td>${t.reason}</td><td class="${cls(t.pnl)}">${fmt(t.pnl)}</td></tr>`)) + `</div>` +
    (s.pending_orders.length ? `<h3>All orders</h3>` + tbl(["#","Side","Qty","Signal px","Status"], s.pending_orders.map(p => `<tr><td>${p.id}</td><td>${p.side}</td><td>${p.qty}</td><td>${p.signal_price}</td><td>${p.status}</td></tr>`)) : "");
}

async function importBt() { try { const r = await post("/api/journal/import", {source:"backtest"}); loadJournal(); toast(r.added + " trades added", "ok"); } catch(e){ err(e); } }
async function importPaper() { try { const r = await post("/api/journal/import", {source:"paper"}); loadJournal(); toast(r.added + " trades added", "ok"); } catch(e){ err(e); } }
async function saveNote(id) { await post("/api/journal/note", {id, note: $("n"+id).value}); }
async function loadJournal() {
  const j = await api("/api/journal");
  $("journal").innerHTML = j.entries.length ? tbl(["#","Source","Entry","Side","PnL","Note (saves when you click away)"], j.entries.map(e =>
    `<tr><td>${e.id}</td><td>${e.source}</td><td>${e.entry_ts.slice(0,16).replace("T"," ")}</td><td>${e.side}</td><td class="${cls(e.pnl)}">${fmt(e.pnl)}</td>
     <td><input id="n${e.id}" value="${(e.note||"").replace(/"/g,"&quot;")}" onchange="saveNote(${e.id})" style="min-width:260px"></td></tr>`)) : "<p style='color:var(--mute)'>Journal is empty.</p>";
}
async function tgConnect() { try { $("tgInfo").textContent = "Connecting..."; const r = await post("/api/alerts/telegram", {token: $("tgTok").value}); $("tgTok").value = ""; if (r.chat_id) $("tgChat").textContent = r.chat_id; $("tgInfo").textContent = r.sent_to.includes("telegram") ? "Connected! Check Telegram for a message." : "Saved, but sending failed: " + r.errors.join("; "); } catch(e){ $("tgInfo").textContent = ""; err(e); } }
async function makeTopic() { try { const r = await post("/api/alerts/topic", {}); $("topicName").textContent = r.topic; $("alertInfo").textContent = "Now subscribe to this exact name in the ntfy app, then press Send test alert."; } catch(e){ err(e); } }
async function testAlert() { try { const r = await post("/api/alerts/test"); $("alertInfo").textContent = r.sent_to.length ? "Sent to: " + r.sent_to.join(", ") : "Logged in app only. Press Make my private topic first." + (r.errors.length ? " Errors: " + r.errors.join("; ") : ""); } catch(e){ err(e); } }

(async () => {
  showData(await api("/api/data"));
  const l = await api("/api/live/status");
  $("live").className = "banner " + (l.live_enabled ? "err" : "warn");
  $("live").textContent = l.live_enabled ? "LIVE ORDER PLACEMENT IS ENABLED (ORB_ALLOW_LIVE=1). Real money at risk." : l.note + " A live market-data feed is not built yet, so real orders cannot be sent from this dashboard.";
  paperState(); loadJournal();
  const a = await api("/api/alerts"); $("alertInfo").textContent = a.channels.length ? "Channels: " + a.channels.join(", ") : "No phone channel configured (in-app log only)."; if (a.topic) $("topicName").textContent = a.topic; if (a.tg_chat) $("tgChat").textContent = a.tg_chat;
})();

function wlRender(list) { $("wlOut").innerHTML = list.length ? "Watchlist: " + list.map(s => `<span style="margin-right:8px">${s.replace(".NS","")} <a href="#" onclick="wlDel('${s}');return false" style="color:var(--bad,#ff5c5c)">x</a></span>`).join("") : "Watchlist is empty."; }
async function wlLoad() { try { wlRender((await api("/api/watchlist")).symbols); } catch(e){} }
async function wlAdd() { try { wlRender((await post("/api/watchlist/add", {symbol: $("wlSym").value})).symbols); $("wlSym").value = ""; } catch(e){ err(e); } }
async function wlDel(s) { try { wlRender((await post("/api/watchlist/remove", {symbol: s})).symbols); } catch(e){ err(e); } }
function spark(a) { const mn = Math.min(...a), mx = Math.max(...a), sp = (mx-mn)||1; return `<svg viewBox="0 0 100 24" preserveAspectRatio="none" style="width:90px;height:22px"><path d="${a.map((v,i)=>(i?"L":"M")+(i*100/(a.length-1)).toFixed(1)+" "+(22-(v-mn)*20/sp).toFixed(1)).join(" ")}" fill="none" stroke="${a[a.length-1]>=a[0]?"#2ecc71":"#ff5c5c"}" stroke-width="1.5" vector-effect="non-scaling-stroke"/></svg>`; }
function budgetRender(b) {
  const s = b.settings; $("bCap").value = s.capital; $("bDay").value = s.max_loss_per_day; $("bTrade").value = s.max_loss_per_trade; $("bN").value = s.max_trades_per_day;
  $("budgetOut").innerHTML = `<div class="banner ${b.state === "OK" ? "ok2" : b.state === "WARN" ? "warn" : "err"}" style="margin-top:0"><b>${b.state}</b> &mdash; ${b.message}
    Today's P&amp;L ${fmt(b.today_pnl)}, trades ${b.trades_today}/${s.max_trades_per_day}, loss budget used ${b.loss_budget_used_pct}%. Risk per trade = ${b.risk_per_trade_pct_of_capital}% of capital.</div>`;
}
async function budgetLoad() { try { budgetRender(await api("/api/budget")); } catch(e){} }
async function budgetSave() { try { budgetRender(await post("/api/budget", {capital: $("bCap").value, max_loss_per_day: $("bDay").value, max_loss_per_trade: $("bTrade").value, max_trades_per_day: $("bN").value})); } catch(e){ err(e); } }
wlLoad(); budgetLoad();

