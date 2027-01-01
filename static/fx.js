/* Page routing, theme, animations (hero candles, market-flow canvas, heatmap), market pages. No external libraries. */
(function () {
const g = id => document.getElementById(id);
const TITLES = {guard:"Guard", setups:"Setup Tester", tools:"Tools & Learn", flow:"Order Flow", bot:"Stock Bot", month:"Monthly Ideas", lab: "Strategy Lab", home:"Home", data:"Data & Strategy", market:"Market scanner", tm:"Time Machine", trade:"Paper & Risk", auto:"Autopilot", ob:"Order Blocks", journal:"Journal", alerts:"Alerts & Live"};
let SCAN = null;

/* ---------- toast ---------- */
window.toast = function (msg, type) {
  const el = document.createElement("div"); el.className = "toast " + (type || ""); el.textContent = msg;
  g("toasts").appendChild(el); setTimeout(() => { el.style.opacity = 0; el.style.transition = ".4s"; setTimeout(() => el.remove(), 400); }, type === "err" ? 7000 : 3500);
};

/* ---------- routing ---------- */
window.go = function (p) {
  if (!TITLES[p]) p = "home";
  document.querySelectorAll(".page").forEach(e => e.classList.toggle("on", e.id === "p-" + p));
  document.querySelectorAll("#nav button").forEach(b => b.classList.toggle("on", b.dataset.go === p));
  g("pageTitle").textContent = TITLES[p]; location.hash = p; window.scrollTo({top: 0});
  if (p === "market") setTimeout(() => { sizeFlow(); if (SCAN) drawHeat(SCAN); }, 30);
  if (p === "journal") loadJournal();
  if (p === "lab" && FX.onLabLoad) FX.onLabLoad();
  if (p === "auto") { autoLoad(); raceLoad(); }
  if (PLUS[p]) PLUS[p]();
  if (p === "ob") obStart(); else obStop();
};
document.querySelectorAll("#nav button").forEach(b => b.onclick = () => go(b.dataset.go));
const on = p => g("p-" + p).classList.contains("on");

/* ---------- theme ---------- */
const root = document.documentElement;
root.dataset.theme = localStorage.getItem("orbTheme") || "dark";
g("themeBtn").onclick = () => { root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark"; localStorage.setItem("orbTheme", root.dataset.theme); if (SCAN) drawHeat(SCAN); };

/* ---------- market clock (IST, weekdays 09:15-15:30; holidays not known) ---------- */
function clock() {
  const t = new Date(new Date().toLocaleString("en-US", {timeZone: "Asia/Kolkata"}));
  const mins = t.getHours() * 60 + t.getMinutes(), wk = t.getDay() > 0 && t.getDay() < 6;
  const open = wk && mins >= 555 && mins < 930;
  g("mktDot").className = "dot " + (open ? "live" : "off");
  g("mktTxt").innerHTML = `NSE <b>${open ? "open" : "closed"}</b> &middot; ${t.toLocaleTimeString("en-GB", {hour: "2-digit", minute: "2-digit"})} IST`;
}
clock(); setInterval(clock, 15000);

/* ---------- count-up ---------- */
function countUp(el, text, cls) {
  el.className = (el.className.replace(/\b(pos|neg)\b/g, "") + " " + (cls || "")).trim();
  const m = String(text).match(/^(-?)([\d,]*\.?\d+)(.*)$/);
  if (!m || matchMedia("(prefers-reduced-motion: reduce)").matches) { el.textContent = text; return; }
  const to = parseFloat(m[2].replace(/,/g, "")), dec = (m[2].split(".")[1] || "").length, t0 = performance.now();
  (function f(now) { const k = Math.min(1, (now - t0) / 900), e = 1 - Math.pow(1 - k, 3);
    el.textContent = m[1] + (to * e).toLocaleString("en-IN", {minimumFractionDigits: dec, maximumFractionDigits: dec}) + m[3];
    if (k < 1) requestAnimationFrame(f); else el.textContent = text; })(t0);
}
const mark = id => g(id).classList.add("done");

/* ---------- hooks used by app.js ---------- */
window.FX = {
  onData(i) {
    const c = g("dataChip");
    if (!i.loaded) { c.innerHTML = '<span class="dot"></span><span>No data loaded</span>'; return; }
    c.innerHTML = `<span class="dot ${i.synthetic ? "off" : "live"}"></span><span><b>${i.synthetic ? "Synthetic" : i.source.replace("yahoo: ", "").replace("upstox: ", "Upstox ")}</b> &middot; ${i.days} days</span>`;
    mark("stData");
  },
  onBacktest(r) {
    const m = r.metrics; mark("stBt"); if (m.total_pnl === undefined) return;
    countUp(g("kPnl"), (m.total_pnl < 0 ? "-" : "") + "₹" + fmt(Math.abs(m.total_pnl)), cls(m.total_pnl));
    countUp(g("kWin"), m.win_rate_pct + "%"); countUp(g("kPf"), String(m.profit_factor ?? "∞"));
    g("homeEq").style.display = ""; drawChart(r.equity.map(p => p.equity), "homeChart");
    document.querySelectorAll("#metrics .metric b").forEach(b => { const t = b.textContent; if (/^-?[\d,]+(\.\d+)?%?$/.test(t)) countUp(b, t, /neg/.test(b.className) ? "neg" : /pos/.test(b.className) ? "pos" : ""); });
  },
  onScan(r) {
    mark("stScan"); g("kBreadth").innerHTML = `<span class="pos">${r.bullish_count}</span> <small>up</small> &nbsp;<span class="neg">${r.bearish_count}</span> <small>down</small>`;
  },
  onBudget(b) { g("kBudget").className = "v " + (b.state === "OK" ? "pos" : "neg"); g("kBudget").textContent = b.state; }
};
const _br = window.budgetRender; window.budgetRender = b => { _br(b); FX.onBudget(b); };
const _rp = window.renderPaper; window.renderPaper = s => { _rp(s); if (s.session !== null) mark("stPaper"); };
const _rd = window.runDay; window.runDay = async () => { await _rd(); if (g("fanChart")) mark("stTm"); };
const _rm = window.runMC; window.runMC = async () => { await _rm(); if (g("mcChart")) mark("stTm"); };

/* ---------- quick actions ---------- */
window.quickLoad = async function () {
  toast("Loading real Nifty data...");
  try { showData(await post("/api/data/store/load", {})); } catch (e) { try { showData(await post("/api/data/yahoo", {})); } catch (e2) { err(e2); return; } }
  toast("Data loaded", "ok");
};
window.quickBacktest = async function () {
  const i = await api("/api/data"); if (!i.loaded) return toast("Load data first (click 'Load real Nifty data').", "err");
  go("data"); await runBacktest(); g("resultCard").scrollIntoView({behavior: "smooth"});
};
window.exportPine = async function () {
  try { const a = readAll(); const r = await post("/api/pine", {config: a.config, capital: a.capital}); g("pineBox").style.display = ""; g("pineCode").textContent = r.code; } catch (e) { err(e); }
};
window.copyPine = () => navigator.clipboard.writeText(g("pineCode").textContent).then(() => toast("Copied", "ok"));

/* ---------- ticker ---------- */
function setTicker(rows) {
  const html = rows.map(r => `<span><b>${r.symbol}</b> ${fmt(r.close)} <span class="${cls(r.change_pct)}" style="margin:0">${r.change_pct > 0 ? "▲" : r.change_pct < 0 ? "▼" : ""} ${Math.abs(r.change_pct)}%</span></span>`).join("");
  g("ticker").innerHTML = `<div class="track">${html}${html}</div>`;
}

/* ---------- squarified treemap ---------- */
function squarify(items, x, y, w, h) {
  const total = items.reduce((a, i) => a + i.v, 0); if (!total || w <= 0 || h <= 0) return [];
  items.forEach(i => i.a = i.v * w * h / total);
  const out = []; let rest = items.slice();
  while (rest.length) {
    const short = Math.min(w, h), worst = r => { const s = r.reduce((a, b) => a + b.a, 0), mx = Math.max(...r.map(b => b.a)), mn = Math.min(...r.map(b => b.a)); return Math.max(short * short * mx / (s * s), s * s / (short * short * mn)); };
    let row = [rest[0]], k = 1;
    while (k < rest.length && worst(row.concat(rest[k])) <= worst(row)) { row.push(rest[k]); k++; }
    const s = row.reduce((a, b) => a + b.a, 0);
    if (w >= h) { const cw = s / h; let cy = y; row.forEach(b => { const ch = b.a / cw; out.push({...b, x, y: cy, w: cw, h: ch}); cy += ch; }); x += cw; w -= cw; }
    else { const rh = s / w; let cx = x; row.forEach(b => { const bw = b.a / rh; out.push({...b, x: cx, y, w: bw, h: rh}); cx += bw; }); y += rh; h -= rh; }
    rest = rest.slice(row.length);
  }
  return out;
}
function miniSpark(a, col) { const mn = Math.min(...a), mx = Math.max(...a), sp = (mx - mn) || 1;
  return `<svg viewBox="0 0 100 40" preserveAspectRatio="none"><path d="${a.map((v, i) => (i ? "L" : "M") + (i * 100 / (a.length - 1)).toFixed(1) + " " + (36 - (v - mn) * 32 / sp).toFixed(1)).join(" ")}" fill="none" stroke="${col}" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>`; }
function drawHeat(r) {
  const el = g("heat"), W = el.clientWidth, H = 480; if (!W) return; el.style.height = H + "px";
  const rows = r.all || []; if (!rows.length) return;
  const grp = {up: [], dn: [], nt: []};
  rows.forEach(x => grp[x.bias === "BULLISH" ? "up" : x.bias === "BEARISH" ? "dn" : "nt"].push({...x, v: x.bias === "NEUTRAL" ? 0.5 + Math.abs(x.change_pct) * 0.4 : 1 + Math.min(12, Math.abs(x.strength))}));
  const wt = k => grp[k].reduce((a, b) => a + b.v, 0), parts = ["up", "dn", "nt"].filter(k => grp[k].length);
  let share = {}; const raw = {up: wt("up"), dn: wt("dn"), nt: wt("nt") * .6}, tot = parts.reduce((a, k) => a + raw[k], 0);
  parts.forEach(k => share[k] = raw[k] / tot);
  if (share.nt !== undefined) { const want = Math.max(share.nt, Math.min(.46, .011 * grp.nt.length)), others = 1 - share.nt;
    parts.forEach(k => share[k] = k === "nt" ? want : (others ? share[k] * (1 - want) / others : 0)); }
  let y = 0, html = "", n = 0;
  parts.forEach(k => {
    const hh = H * share[k];
    squarify(grp[k].sort((a, b) => b.v - a.v), 0, y, W, hh).forEach(t => {
      const a = Math.min(1, Math.abs(t.change_pct) / 3), col = k === "up" ? `rgba(25,229,140,${.32 + .55 * a})` : k === "dn" ? `rgba(255,59,92,${.32 + .55 * a})` : t.change_pct > 0 ? `rgba(25,229,140,${.10 + .22 * a})` : t.change_pct < 0 ? `rgba(255,59,92,${.10 + .22 * a})` : "rgba(138,151,169,.22)";
      const big = t.w > 92 && t.h > 66, sm = t.w < 78 || t.h < 46;
      html += `<div class="tile${sm ? " sm" : ""}" title="${t.symbol} ${t.change_pct}%" data-s="${t.symbol}" style="left:${t.x + 1}px;top:${t.y + 1}px;width:${t.w - 2}px;height:${t.h - 2}px;background:${col};animation-delay:${n++ * 14}ms"><b>${t.symbol}</b>${t.h > 34 ? `<span>${t.change_pct > 0 ? "+" : ""}${t.change_pct}%${t.h > 52 && t.w > 90 ? " · x" + t.volume_ratio : ""}</span>` : ""}${big ? miniSpark(t.series, "#fff") : ""}</div>`;
    });
    y += hh;
  });
  el.innerHTML = html;
  el.querySelectorAll(".tile").forEach(t => t.onclick = () => showTile(t.dataset.s));
}
function showTile(sym) {
  const full = [...SCAN.top_bullish, ...SCAN.top_bearish].find(x => x.symbol === sym), a = SCAN.all.find(x => x.symbol === sym), d = g("tileDetail");
  d.className = "detail on";
  d.innerHTML = `<div class="grid"><div class="metric"><small>${sym}</small><b>${fmt(a.close)}</b></div>
    <div class="metric"><small>Day move</small><b class="${cls(a.change_pct)}">${a.change_pct}%</b></div>
    <div class="metric"><small>Volume vs 20-day avg</small><b>x${a.volume_ratio}</b></div>
    <div class="metric"><small>20-day range</small><b>${a.breakout_20d ? "breakout " + a.breakout_20d : "inside"}</b></div>
    ${full && full.levels ? `<div class="metric"><small>Plan: ${full.levels.side}</small><b style="font-size:15px">${full.levels.entry} / stop ${full.levels.stop} / target ${full.levels.target}</b></div>` : ""}</div>`;
}

/* ---------- market-flow canvas (real bullish / bearish counts) ---------- */
const flow = {c: g("flowCanvas"), up: 0, dn: 0, parts: [], on: false};
function sizeFlow() { const b = g("flowBox"), r = devicePixelRatio || 1; flow.W = b.clientWidth; flow.H = b.clientHeight; flow.c.width = flow.W * r; flow.c.height = flow.H * r; flow.c.getContext("2d").setTransform(r, 0, 0, r, 0, 0); }
function bez(p, t) { const u = 1 - t; return [u*u*u*p[0][0] + 3*u*u*t*p[1][0] + 3*u*t*t*p[2][0] + t*t*t*p[3][0], u*u*u*p[0][1] + 3*u*u*t*p[1][1] + 3*u*t*t*p[2][1] + t*t*t*p[3][1]]; }
function spawn(side) {
  const {W, H} = flow, bx = W * .72, top = side === "up", y0 = top ? H * (.06 + Math.random() * .4) : H * (.54 + Math.random() * .4), yt = top ? H * (.14 + Math.random() * .26) : H * (.6 + Math.random() * .26);
  flow.parts.push({side, t: 0, v: .0035 + Math.random() * .005, p: [[0, y0], [W * .3, y0], [W * .45, yt], [bx, yt]], w: .8 + Math.random() * 1.4});
}
let lastF = performance.now();
function frame(now) {
  requestAnimationFrame(frame);
  const dt = Math.min(4, Math.max(.5, ((now || lastF) - lastF) / 16.7)); lastF = now || lastF;
  if (!on("market") || document.hidden || !flow.W) return;
  const ctx = flow.c.getContext("2d"), {W, H} = flow, tot = flow.up + flow.dn;
  ctx.clearRect(0, 0, W, H);
  const gr = "25,229,140", rd = "255,59,92", barX = W * .72, bw = 12;
  const share = tot ? flow.up / tot : .5;
  if (flow.on) { if (Math.random() < (.25 + share * 1.1) * dt) spawn("up"); if (Math.random() < (.25 + (1 - share) * 1.1) * dt) spawn("dn"); }
  flow.parts = flow.parts.filter(p => (p.t += p.v * dt) < 1);
  flow.parts.forEach(p => { const col = p.side === "up" ? gr : rd; ctx.lineWidth = p.w; ctx.lineCap = "round";
    for (let k = 0; k < 7; k++) { const a = bez(p.p, Math.max(0, p.t - k * .012)), b = bez(p.p, Math.max(0, p.t - (k + 1) * .012)); ctx.strokeStyle = `rgba(${col},${.9 - k * .12})`; ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke(); } });
  [["up", H * .06, H * .42, gr, "BULLISH", flow.up], ["dn", H * .56, H * .42, rd, "BEARISH", flow.dn]].forEach(([k, y, h, col, lab, n]) => {
    const gd = ctx.createLinearGradient(0, y, 0, y + h); gd.addColorStop(0, `rgba(${col},.95)`); gd.addColorStop(1, `rgba(${col},.35)`);
    ctx.shadowColor = `rgb(${col})`; ctx.shadowBlur = flow.on ? 18 : 0; ctx.fillStyle = flow.on ? gd : "rgba(138,151,169,.25)"; ctx.beginPath(); ctx.roundRect(barX, y, bw, h, 6); ctx.fill(); ctx.shadowBlur = 0;
    ctx.fillStyle = flow.on ? `rgb(${col})` : "#8a97a9"; ctx.font = "700 12px system-ui"; ctx.fillText(lab, barX + 22, y + 18);
    ctx.font = "700 26px system-ui"; ctx.fillText(flow.on ? n : "–", barX + 22, y + 48); ctx.font = "12px system-ui"; ctx.globalAlpha = .7; ctx.fillText("stocks", barX + 22, y + 66); ctx.globalAlpha = 1; });
}
window.addEventListener("resize", () => { sizeFlow(); if (SCAN && on("market")) drawHeat(SCAN); });
sizeFlow(); requestAnimationFrame(frame);
function setFlow(r) { flow.up = r.bullish_count; flow.dn = r.bearish_count; flow.on = true; flow.parts = []; g("flowEmpty").style.display = "none"; }

/* ---------- hero candles (decorative) ---------- */
(function hero() {
  const c = g("heroCanvas"), ctx = c.getContext("2d"); let W, H, candles = [], price = 100, off = 0, last = performance.now();
  const N = 46, mk = () => { const o = price, cl = o + (Math.random() - .48) * 4, hi = Math.max(o, cl) + Math.random() * 2.2, lo = Math.min(o, cl) - Math.random() * 2.2; price = cl; return {o, c: cl, h: hi, l: lo}; };
  for (let i = 0; i < N + 2; i++) candles.push(mk());
  const size = () => { const r = devicePixelRatio || 1; W = c.clientWidth; H = c.clientHeight; c.width = W * r; c.height = H * r; ctx.setTransform(r, 0, 0, r, 0, 0); };
  size(); addEventListener("resize", size);
  (function draw(now) {
    requestAnimationFrame(draw);
    if (!on("home") || document.hidden) { last = now; return; }
    off += (now - last) / 1000 * .9; last = now; if (off >= 1) { off -= 1; candles.shift(); candles.push(mk()); }
    ctx.clearRect(0, 0, W, H);
    const mn = Math.min(...candles.map(x => x.l)), mx = Math.max(...candles.map(x => x.h)), sp = mx - mn, cw = W / N, y = v => H * .12 + (1 - (v - mn) / sp) * H * .72;
    ctx.strokeStyle = "rgba(255,255,255,.05)"; for (let i = 1; i < 6; i++) { ctx.beginPath(); ctx.moveTo(0, H * i / 6); ctx.lineTo(W, H * i / 6); ctx.stroke(); }
    candles.forEach((k, i) => { const x = (i - off) * cw + cw / 2, up = k.c >= k.o, col = up ? "25,229,140" : "255,59,92";
      ctx.strokeStyle = `rgba(${col},.85)`; ctx.fillStyle = `rgba(${col},.8)`; ctx.lineWidth = 1.4; ctx.beginPath(); ctx.moveTo(x, y(k.h)); ctx.lineTo(x, y(k.l)); ctx.stroke();
      ctx.shadowColor = `rgb(${col})`; ctx.shadowBlur = 8; ctx.fillRect(x - cw * .28, Math.min(y(k.o), y(k.c)), cw * .56, Math.max(2, Math.abs(y(k.o) - y(k.c)))); ctx.shadowBlur = 0; });
    ctx.beginPath(); candles.forEach((k, i) => { const x = (i - off) * cw + cw / 2; i ? ctx.lineTo(x, y(k.c)) : ctx.moveTo(x, y(k.c)); });
    ctx.strokeStyle = "rgba(90,162,255,.7)"; ctx.lineWidth = 1.6; ctx.stroke();
  })(last);
})();

/* ---------- strategy lab ---------- */
function labSpark(a, b) {
  const all = a.concat(b || []), mn = Math.min(...all), mx = Math.max(...all), W = 300, H = 60, sp = (mx - mn) || 1;
  const P = v => v.map((y, i) => (i ? "L" : "M") + (i * W / Math.max(v.length - 1, 1)).toFixed(1) + " " + (H - 4 - (y - mn) * (H - 8) / sp).toFixed(1)).join(" ");
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" height="60">${b ? `<path d="${P(b)}" fill="none" stroke="#8a97a9" stroke-width="1.3" stroke-dasharray="3"/>` : ""}<path d="${P(a)}" fill="none" stroke="#19E58C" stroke-width="2"/></svg>`;
}
window.labSpark = labSpark;
function showLab(r, which) {
  const el = g("labOut");
  if (!r || !r.rows) { el.innerHTML = ""; return; }
  const badge = ok => `<span class="badge ${ok ? "up" : "dn"}">${ok ? "PASS" : "REJECTED"}</span>`;
  let h = `<p style="margin:0 0 8px"><b>${r.tested}</b> strategies tested, <b class="${r.passed ? "pos" : "neg"}">${r.passed} passed</b>. <span style="color:var(--mute)">Last run: ${r.ran_at || ""}</span></p>`;
  if (r.kind === "index") {
    h += tbl(["Market", "Idea", "Return/yr", "Worst fall", "Sharpe", "Unseen blocks OK", "Luck check", "Buy&hold /yr", "Buy&hold fall", "Verdict"],
      r.rows.map(x => `<tr><td><b>${x.market}</b></td><td>${x.label}</td><td>${x.cagr}%</td><td>${x.max_dd}%</td><td>${x.sharpe}</td><td>${x.blocks_ok}/4</td><td>${x.luck == null ? "-" : (x.luck * 100).toFixed(0) + "% random"}</td><td>${x.bh_cagr}%</td><td>${x.bh_dd}%</td><td>${badge(x.passed)}<br><small style="color:var(--mute)">${x.why}</small></td></tr>`));
    r.rows.filter(x => x.passed).forEach(x => { const c = r.curves[x.market]; h += `<p style="margin:14px 0 4px"><b>${x.market}: ${x.label}</b> (green) vs buy &amp; hold (dashed)</p>${labSpark(c[x.strategy], c.buy_hold)}`; });
  } else if (r.kind === "stock_families") {
    h = `<p style="margin:0 0 8px"><b>${r.tested}</b> tests (${r.stocks} stocks x ${r.families.length} ideas). <b>${r.single_passes}</b> single-stock passes, but about <b>${(r.tested * 0.05).toFixed(0)}</b> would pass by luck alone. <b class="${r.passed ? "pos" : "neg"}">${r.passed} ideas pass</b> across stocks. <span style="color:var(--mute)">Last run: ${r.ran_at || ""}</span></p>`;
    h += tbl(["Idea", "Rule", "Passed on", "Luck would give", "Chance it is luck", "Beats holding on", "Median Sharpe", "Holding Sharpe", "Verdict"],
      r.families.map(x => `<tr><td><b>${x.strategy}</b></td><td>${x.label}</td><td>${x.passed_on}/${x.stocks} stocks</td><td>${x.expected_by_luck}</td><td>${(x.p_value * 100).toFixed(1)}%</td><td>${x.beats_hold_on}/${x.stocks}</td><td>${x.median_sharpe}</td><td>${x.median_hold_sharpe}</td><td>${badge(x.passed)}</td></tr>`));
  } else if (r.kind === "options") {
    h += '<div style="overflow-x:auto">' + tbl(["Strategy", "What it does", "Trades", "Win rate", "Profit / yr (1 lot)", "Worst fall (1 lot)", "Capital / lot", "Sharpe", "t-stat", "Unseen blocks OK", "Avg / trade", "Worst trade", "Nifty hold Sharpe", "Verdict"],
      r.rows.map(x => `<tr><td><b>${x.strategy}</b></td><td>${x.label}</td><td>${x.trades}</td><td>${x.win_rate}%</td><td class="${x.yearly_pnl_per_lot >= 0 ? "pos" : "neg"}">&#8377;${x.yearly_pnl_per_lot}</td><td class="neg">&#8377;${x.max_dd_per_lot}</td><td>&#8377;${x.capital_per_lot}</td><td>${x.sharpe}</td><td>${x.t_stat}</td><td>${x.blocks_ok}/4</td><td class="${x.avg_pnl_per_lot >= 0 ? "pos" : "neg"}">&#8377;${x.avg_pnl_per_lot}</td><td class="neg">&#8377;${x.worst_pnl_per_lot}</td><td>${x.bh_sharpe}</td><td>${badge(x.passed)}<br><small style="color:var(--mute)">${x.why}</small></td></tr>`)) + '</div>';
    r.rows.filter(x => x.passed).forEach(x => { h += `<p style="margin:14px 0 4px"><b>${x.strategy}</b> growth of 1 on unseen data</p>${labSpark(r.curves[x.strategy])}`; });
  } else {
    h += tbl(["Look-back", "Return/yr", "Worst fall", "Sharpe", "Equal-weight all stocks /yr", "Their Sharpe", "1st half Sharpe", "2nd half Sharpe", "Verdict"],
      r.rows.map(x => `<tr><td>${x.lookback_months} months</td><td>${x.cagr}%</td><td>${x.max_dd}%</td><td>${x.sharpe}</td><td>${x.ew_cagr}%</td><td>${x.ew_sharpe}</td><td>${x.first_half_sharpe}</td><td>${x.second_half_sharpe}</td><td>${badge(x.passed)}</td></tr>`));
    if (r.rows.length) { const b = r.rows[r.rows.length - 1]; h += `<p style="margin:14px 0 4px"><b>12-month momentum</b> (green) vs all stocks equal-weight (dashed)</p>${labSpark(b.curve, b.ew_curve)}`; }
  }
  el.innerHTML = '<style>#labOut td:first-child,#labOut th:first-child,#labOut td:nth-child(2),#labOut th:nth-child(2){text-align:left}</style>' + h + `<p style="margin:12px 0 0;color:var(--amber,#FFB020);font-size:12.5px">${r.warning}</p>`;
}
let LABPOLL = null;
function labProgress(p) {
  if (p.error) { g("labOut").innerHTML = ""; err(new Error("Options Lab failed: " + p.error)); return; }
  if (p.running) {
    g("labOut").innerHTML = `<div class="loading">Options Lab: ${p.stage} ${p.need ? p.done + " / " + p.need : ""}. The first run downloads about 1,500 days of NSE prices (10-30 minutes); later runs only fetch new days. You can leave this page open.</div>`;
    clearTimeout(LABPOLL); LABPOLL = setTimeout(async () => labProgress(await (await fetch("/api/lab/options_progress")).json()), 5000);
  } else fetch("/api/lab/last").then(x => x.json()).then(s => s.options && showLab(s.options, "options"));
}
window.runLab = async function (which) {
  const wait = {stocks: "about 30-60 seconds", stock_families: "about 1-3 minutes", options: "starting"}[which] || "about 10 seconds";
  g("labOut").innerHTML = `<div class="loading">Researching on real data... ${wait}</div>`;
  try { const r = await post("/api/lab/run", {which}); r.kind === "progress" ? labProgress(r) : showLab(r, which); } catch (e) { g("labOut").innerHTML = ""; err(e); }
};
FX.onLabLoad = async function () { try { const s = await (await fetch("/api/lab/last")).json(); const k = Object.keys(s)[0]; if (k) showLab(s[k], k); } catch (e) {} };

/* ---------- order block terminal ---------- */
let OB = null, OBT = null, OBSEL = null, OBF = "all";
function obProfile(z, W, H, big) {
  const p = z.profile, n = p.vol.length, mx = Math.max(...p.vol) || 1, span = (p.hi - p.lo) || 1;
  const Y = v => H - 4 - (v - p.lo) / span * (H - 8), bh = (H - 8) / n;
  const bull = z.est_flow >= 0, col = bull ? "#19E58C" : "#FF3B5C";
  let s = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">`;
  if (z.block) { const y1 = Y(z.block.high), y2 = Y(z.block.low), c2 = z.block.side === "BULL" ? "25,229,140" : "255,59,92";
    s += `<rect x="0" y="${y1}" width="${W}" height="${Math.max(y2 - y1, 2)}" fill="rgba(${c2},.22)" stroke="rgba(${c2},.9)" stroke-dasharray="${z.block.status === "tested" ? "4 3" : "0"}" stroke-width="1"/>`; }
  p.vol.forEach((v, i) => { const w = v / mx * (W * .62), y = H - 4 - (i + 1) * bh;
    s += `<rect x="0" y="${y + .5}" width="${w}" height="${Math.max(bh - 1, 1)}" fill="${col}" opacity="${i === Math.round((p.poc - p.lo) / span * n - .5) ? .95 : .42}"/>`; });
  s += `<line x1="0" x2="${W}" y1="${Y(p.poc)}" y2="${Y(p.poc)}" stroke="#FFB020" stroke-width="1.2"/>`;
  s += `<line x1="0" x2="${W}" y1="${Y(z.vwap)}" y2="${Y(z.vwap)}" stroke="#6FA3FF" stroke-width="1.2" stroke-dasharray="5 3"/>`;
  s += `<line x1="0" x2="${W}" y1="${Y(z.ltp)}" y2="${Y(z.ltp)}" stroke="#fff" stroke-width="1.4"/>`;
  if (big) s += `<text x="${W - 4}" y="${Y(p.poc) - 3}" fill="#FFB020" font-size="10" text-anchor="end">POC ${p.poc.toFixed(2)}</text><text x="${W - 4}" y="${Y(z.vwap) + 11}" fill="#6FA3FF" font-size="10" text-anchor="end">VWAP ${z.vwap}</text><text x="${W - 4}" y="${Y(z.ltp) - 3}" fill="#fff" font-size="10" text-anchor="end">LTP ${z.ltp}</text>`;
  return s + "</svg>";
}
const obSplit = (a, b, ca, cb) => { const t = (a + b) || 1; return `<div class="obbar"><i style="width:${a / t * 100}%;background:${ca}"></i><i style="width:${b / t * 100}%;background:${cb}"></i></div>`; };
function obList() {
  if (!OB) return [];
  const q = g("obSearch").value.trim().toUpperCase(), srt = g("obSort").value;
  let a = OB.items.filter(z => (!q || z.symbol.includes(q)) && (OBF === "all" || (OBF === "near" ? (z.block && z.block_dist_pct <= .5) : z.side === OBF)));
  const k = { flow: z => -Math.abs(z.est_flow), chg: z => -Math.abs(z.change_pct), vol: z => -z.volume, near: z => z.block ? z.block_dist_pct : 99 }[srt];
  return a.sort((x, y) => k(x) - k(y));
}
function obDraw() {
  if (!OB) return;
  const a = obList(), cls2 = z => z.side === "BUY" ? "buy" : z.side === "SELL" ? "sell" : "";
  g("obGrid").innerHTML = a.length ? a.map(z => `<div class="obt ${cls2(z)}" onclick="obPick('${z.symbol}')">
    <div class="r1"><span class="sym">${z.symbol}</span><span class="pill ${z.side === "BUY" ? "b" : z.side === "SELL" ? "s" : "m"}">${z.side}${z.agree ? " ✓" : ""}</span></div>
    <div class="r1"><span class="px">${fmt(z.ltp)}</span><span class="chg ${z.change_pct >= 0 ? "pos" : "neg"}">${z.change_pct >= 0 ? "+" : ""}${z.change_pct}%</span></div>
    ${obProfile(z, 220, 112)}
    <div class="oblab"><span>Order book (real)</span><span>${(z.book_imbalance * 100).toFixed(0)}%</span></div>${obSplit(z.total_buy_qty, z.total_sell_qty, "var(--green)", "var(--red)")}
    <div class="oblab"><span>~ Traded flow (estimate)</span><span>${(z.est_flow * 100).toFixed(0)}%</span></div>${obSplit(z.est_buy_vol, z.est_sell_vol, "var(--green)", "var(--red)")}
    <div class="foot"><span>VWAP ${z.vs_vwap_pct >= 0 ? "+" : ""}${z.vs_vwap_pct}%</span><span>${z.block ? `~${z.block.side} block ${z.block.status} · ${z.block_dist_pct}% away` : "no block"}</span></div></div>`).join("") : '<div class="empty">Nothing matches this filter.</div>';
  const up = OB.items.filter(z => z.change_pct > 0).length;
  g("obStat").innerHTML = `<span><b>${OB.count}</b> stocks</span><span><b class="pos">${OB.items.filter(z => z.side === "BUY").length}</b> buy flow</span><span><b class="neg">${OB.items.filter(z => z.side === "SELL").length}</b> sell flow</span><span><b>${OB.items.filter(z => z.block && z.block_dist_pct <= .5).length}</b> near a block</span><span>${up} up / ${OB.count - up} down</span><span>Updated ${OB.as_of.slice(11, 19)} IST</span>`;
  if (OBSEL) obPick(OBSEL, true);
}
window.obPick = function (sym, keep) {
  const z = OB && OB.items.find(x => x.symbol === sym); if (!z) return; OBSEL = sym;
  const lad = (arr, c) => arr.map(r => `<tr><td class="${c}">${r.price}</td><td>${r.quantity}</td><td>${r.orders}</td></tr>`).join("");
  g("obDetail").innerHTML = `<div class="dbox"><div><b>${z.symbol}</b> &nbsp;day range ${z.low} – ${z.high}${obProfile(z, 420, 220, true)}</div>
    <div><b>Order book depth (real, 5 levels)</b>${tbl(["Bid", "Qty", "Orders"], [lad(z.depth.buy, "pos")])}${tbl(["Ask", "Qty", "Orders"], [lad(z.depth.sell, "neg")])}</div>
    <div><b>What this means</b><p style="color:var(--mute);font-size:13px">Pending orders: <b>${fmt(z.total_buy_qty)}</b> buy vs <b>${fmt(z.total_sell_qty)}</b> sell (real).<br>Most traded price today: <b>${z.profile.poc.toFixed(2)}</b>. Price is ${z.vs_vwap_pct >= 0 ? "above" : "below"} VWAP by ${Math.abs(z.vs_vwap_pct)}%.<br>~ Estimated flow: ${(z.est_flow * 100).toFixed(0)}% ${z.est_flow >= 0 ? "buying" : "selling"}.<br>${z.block ? `~ ${z.block.side} order block formed at ${z.block.time}: ${z.block.low} – ${z.block.high} (${z.block.status}).` : "No order block found today."}</p><small style="color:var(--mute)">This is information, not advice. Paper trade first.</small></div></div>`;
  if (!keep) g("obDetail").scrollIntoView({behavior: "smooth", block: "start"});
};
async function obLoad() {
  try { OB = await (await fetch("/api/ob/snapshot")).json(); if (OB.detail) throw new Error(OB.detail); g("obLive").textContent = "LIVE"; obDraw(); }
  catch (e) { g("obGrid").innerHTML = `<div class="empty">${e.message}</div>`; g("obLive").textContent = "OFFLINE"; }
}
window.obStart = function () { obLoad(); clearInterval(OBT); OBT = setInterval(obLoad, 20000); };
window.obStop = function () { clearInterval(OBT); };
document.querySelectorAll("#obFilter button").forEach(b => b.onclick = () => { OBF = b.dataset.f; document.querySelectorAll("#obFilter button").forEach(x => x.classList.toggle("on", x === b)); obDraw(); });
g("obSort").onchange = obDraw; g("obSearch").oninput = obDraw;

/* ---------- autopilot ---------- */
function showAuto(st) {
  const el = g("autoOut");
  if (!st.strategies || !st.strategies.length) { el.innerHTML = '<div class="empty">Not started. First run the Strategy Lab, then press "Start autopilot".</div>'; return; }
  let h = `<p style="margin:0 0 8px;color:var(--mute)">Paper capital: Rs ${fmt(st.capital)} &middot; last check: ${st.last_run || "never"} &middot; kill switch at ${st.kill_dd_pct}% drawdown</p>`;
  st.strategies.forEach(s => {
    const v = s.view || {};
    h += `<div class="card" style="margin:10px 0"><b>${s.market}: ${s.label}</b> <small style="color:var(--mute)">(settings ${s.params.join(", ")})</small>
      <div style="display:flex;gap:28px;flex-wrap:wrap;margin:10px 0">
        <div><small>TODAY'S DECISION</small><div style="font-size:22px;font-weight:700">${v.action || "-"}</div><small style="color:var(--mute)">${v.why || ""} (close ${v.close || "-"} on ${v.signal_date || "-"})</small></div>
        <div><small>PAPER RESULT</small><div class="${(s.return_pct||0) >= 0 ? "pos" : "neg"}" style="font-size:22px;font-weight:700">${s.return_pct ?? 0}%</div><small style="color:var(--mute)">just holding: ${s.bh_return_pct ?? 0}%</small></div>
        <div><small>DAYS FOLLOWED</small><div style="font-size:22px;font-weight:700">${s.days_followed || 0}</div><small style="color:var(--mute)">since ${s.start}</small></div>
        <div><small>WORST FALL</small><div style="font-size:22px;font-weight:700">${s.drawdown_pct ?? 0}%</div></div></div>
      ${s.curve.length > 1 ? labSpark(s.curve.map(x => x[1]), s.curve.map(x => x[2])) + '<small style="color:var(--mute)">green = autopilot, dashed = just holding</small>' : '<small style="color:var(--mute)">The chart appears after the first full market day is followed.</small>'}
      ${s.trades.length ? tbl(["Date", "Side", "Price", "Result"], s.trades.slice(-8).reverse().map(t => `<tr><td>${t.date}</td><td>${t.side}</td><td>${t.price}</td><td>${t.pnl_pct != null ? t.pnl_pct + "%" : ""}</td></tr>`)) : ""}</div>`;
  });
  if (st.log && st.log.length) h += `<small style="color:var(--mute)">${st.log.slice(-4).join(" &middot; ")}</small>`;
  el.innerHTML = h;
}
window.autoLoad = async function () { try { showAuto(await (await fetch("/api/auto/state")).json()); } catch (e) {} };
window.autoEnroll = async function () { g("autoOut").innerHTML = '<div class="loading">Starting... about 10 seconds</div>'; try { showAuto(await post("/api/auto/enroll", {})); } catch (e) { autoLoad(); err(e); } };
window.autoRun = async function () { g("autoOut").innerHTML = '<div class="loading">Checking real prices...</div>'; try { showAuto(await post("/api/auto/run", {})); } catch (e) { autoLoad(); err(e); } };
window.autoReset = async function () { if (confirm("Delete the autopilot paper history?")) showAuto(await post("/api/auto/reset", {})); };

/* ---------- fake-money race ---------- */
const RACE_COL = {split: "#19E58C", safer: "#C77DFF", momentum: "#FFB020", hold: "#6FA3FF"};
function raceChart(st) {
  const L = st.racers.map(r => ({id: r.id, v: [st.capital].concat(r.curve.map(x => x[1]))})), all = L.flatMap(x => x.v);
  const mn = Math.min(...all), mx = Math.max(...all), sp = (mx - mn) || 1, W = 1000, H = 200, Y = v => (H - 8 - (v - mn) * (H - 16) / sp).toFixed(1);
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" style="height:200px;margin-top:10px"><line x1="0" x2="${W}" y1="${Y(st.capital)}" y2="${Y(st.capital)}" stroke="#8a97a9" stroke-opacity=".5" stroke-dasharray="4"/>` +
    L.map(x => `<path d="${x.v.map((y, i) => (i ? "L" : "M") + (i * W / (x.v.length - 1)).toFixed(1) + " " + Y(y)).join(" ")}" fill="none" stroke="${RACE_COL[x.id]}" stroke-width="2.2" vector-effect="non-scaling-stroke"/>`).join("") + "</svg>";
}
function showRace(st) {
  const el = g("raceOut"); g("raceStart").style.display = st.racers.length ? "none" : ""; RACE_CLOUD = !!st.cloud;
  if (!st.racers.length) { el.innerHTML = '<div class="empty">Not started. Press "Start the race".</div>'; return; }
  const holds = r => Object.keys(r.weights).length ? Object.entries(r.weights).filter(x => x[1] > .001).map(([k, v]) => `${k} ${(v * 100).toFixed(0)}%`).join(", ") : (st.days ? "Cash" : "Buys next market day");
  el.innerHTML = '<style>#raceOut td:first-child,#raceOut th:first-child{text-align:left;white-space:normal}</style>' +
    `<div class="banner ${st.days < st.min_days ? "warn" : "ok2"}" style="margin-top:0">${st.verdict}</div>` + (st.note ? `<div class="banner err">${st.note}</div>` : "") +
    tbl(["Idea", "Worth now", "Result", "Worst fall", "Holding now"], st.racers.map(r => `<tr><td><span style="color:${RACE_COL[r.id]}">&#9679;</span> <b>${r.name}</b><br><small style="color:var(--mute)">${r.what}</small></td><td>&#8377;${fmt(Math.round(r.equity))}</td><td class="${cls(r.return_pct)}">${r.return_pct > 0 ? "+" : ""}${r.return_pct}%</td><td>${r.worst_fall_pct}%</td><td>${holds(r)}</td></tr>`)) +
    (st.days ? raceChart(st) : "") + `<small style="color:var(--mute)">Started after the close on ${st.start}. Prices counted up to ${st.last}. Costs of 0.15% per trade included, taxes not included.${st.price_check ? "<br>" + st.price_check.text : ""}${st.cloud ? "<br>This race runs by itself on GitHub every market day, in the evening or night." : ""}</small>`;
}
let RACE_CLOUD = false;
window.raceLoad = async function () { try { showRace(await api("/api/race/state")); } catch (e) { err(e); } };
window.raceGo = async function (what) { if (what === "run" && RACE_CLOUD) return raceLoad(); g("raceOut").innerHTML = '<div class="loading">Checking real prices...</div>'; try { showRace(await post("/api/race/" + what, {})); } catch (e) { raceLoad(); err(e); } };

/* ---------- market pages ---------- */
window.runScan = async function (useWl) {
  go("market"); g("scanOut").innerHTML = '<div class="loading">Scanning stocks... about 10-30 seconds</div>';
  g("heat").innerHTML = '<div class="empty">Scanning...</div>';
  try {
    const r = await post("/api/scanner/run", {watchlist: useWl, top: 8}); SCAN = r;
    const row = (x, c) => `<tr><td><b>${x.symbol}</b> ${x.breakout_20d ? `<span class="badge ${c}">20d breakout ${x.breakout_20d.toLowerCase()}</span>` : ""}</td><td class="${cls(x.change_pct)}">${x.change_pct > 0 ? "+" : ""}${x.change_pct}%</td><td>x${x.volume_ratio}</td><td>${x.levels ? x.levels.side : ""}</td><td>${fmt(x.close)}</td><td>${x.levels ? x.levels.stop : ""}</td><td>${x.levels ? x.levels.target : ""}</td></tr>`;
    g("scanOut").innerHTML = `<p style="margin:0 0 8px">Scanned <b>${r.scanned}</b> stocks: <b class="pos">${r.bullish_count} bullish</b>, <b class="neg">${r.bearish_count} bearish</b>, ${r.neutral_count} neutral.</p><div class="scroll">` +
      tbl(["Stock", "Move", "Volume", "Side", "Entry", "Stop", "Target"], r.top_bullish.map(x => row(x, "up")).concat(r.top_bearish.map(x => row(x, "dn")))) + `</div><p style="color:var(--mute);margin:10px 0 0;font-size:12.5px">${r.note}</p>`;
    setFlow(r); drawHeat(r); setTicker(r.all); FX.onScan(r); g("tileDetail").className = "detail";
  } catch (e) { g("scanOut").innerHTML = ""; g("heat").innerHTML = '<div class="empty">Scan failed. See the message at the bottom right.</div>'; err(e); }
};
window.runOrb = async function (useWl) {
  go("market"); g("orbOut").innerHTML = '<div class="loading">Reading today\'s opening ranges... about 20-40 seconds</div>';
  try { const r = await post("/api/scanner/orb", {watchlist: useWl});
    const badge = s => s === "BREAKOUT_UP" ? '<span class="badge up">breakout up</span>' : s === "BREAKOUT_DOWN" ? '<span class="badge dn">breakout down</span>' : s === "FAILED_BREAKOUT" ? '<span class="badge fail">failed breakout</span>' : `<span class="badge">${s.replace("_", " ").toLowerCase()}</span>`;
    g("orbOut").innerHTML = `<p style="margin:0 0 8px">First ${r.or_minutes} minutes: <b class="pos">${r.up} up</b>, <b class="neg">${r.down} down</b>, ${r.inside} inside, ${r.failed} failed.</p><div class="scroll">` +
      tbl(["Stock", "State", "Since", "Range low", "Range high", "Last", "Plan (side / entry / stop / target)"], r.rows.map(x =>
        `<tr><td><b>${x.symbol}</b></td><td>${badge(x.state)}</td><td>${x.since ?? ""}</td><td>${x.or_low ?? ""}</td><td>${x.or_high ?? ""}</td><td>${x.last ?? ""}</td><td>${x.plan ? `${x.plan.side} ${x.plan.entry} / ${x.plan.stop} / ${x.plan.target}` : ""}</td></tr>`)) + `</div><p style="color:var(--mute);margin:10px 0 0;font-size:12.5px">${r.note}</p>`;
  } catch (e) { g("orbOut").innerHTML = ""; err(e); }
};
window.runNews = async function (useWl) {
  go("market"); g("newsOut").innerHTML = '<div class="loading">Fetching headlines...</div>';
  try { const r = await post("/api/news", {watchlist: useWl, hours: 24}), syms = Object.keys(r.news).filter(k => r.news[k].length);
    g("newsOut").innerHTML = (syms.length ? syms.map(k => `<h3 style="margin:14px 0 4px">${k}</h3>` + r.news[k].map(n =>
      `<div class="it"><span class="${n.tone === "positive" ? "pos" : n.tone === "negative" ? "neg" : ""}" style="margin-top:2px">&#9679;</span><div><a href="${n.link}" target="_blank" rel="noopener">${n.title}</a>${n.tags.map(t => `<span class="tag2">${t}</span>`).join("")}</div></div>`).join("")).join("") : "<p style='color:var(--mute)'>No headlines found (add stocks to your watchlist first if you used that button).</p>") +
      (Object.keys(r.errors).length ? `<p style="color:var(--mute)">Could not load: ${Object.keys(r.errors).join(", ")}</p>` : "") + `<p style="color:var(--mute);font-size:12.5px">${r.note}</p>`;
  } catch (e) { g("newsOut").innerHTML = ""; err(e); }
};

/* ---------- start ---------- */
api("/api/data").then(i => { if (i.loaded) showData(i); }).catch(() => {});
go((location.hash || "#home").slice(1));
})();
