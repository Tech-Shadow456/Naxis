"use strict";
const $ = s => document.querySelector(s);
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const num = (n, d = 2) => n == null || isNaN(n) ? "–" : Number(n).toLocaleString(undefined, {maximumFractionDigits: d});
const pct = (n, d = 2) => n == null ? "–" : (n >= 0 ? "+" : "") + Number(n).toFixed(d) + "%";
const cls = n => n > 0 ? "up" : n < 0 ? "down" : "";
const ago = t => { const s = Math.max(0, Date.now() / 1000 - t); return s < 90 ? Math.round(s) + "s ago" : s < 5400 ? Math.round(s / 60) + "m ago" : s < 129600 ? Math.round(s / 3600) + "h ago" : Math.round(s / 86400) + "d ago"; };
let timer = null, sortKey = "volume_quote", sortDir = -1, seen = new Set(), firstAlerts = true;

async function api(path, body) {
  const opt = body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json", "X-NAXIS": "1"}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.status);
  return j;
}
function toast(title, msg, level) {
  const d = document.createElement("div"); d.className = "toast " + (level || "");
  d.innerHTML = "<b>" + esc(title) + "</b><div class='muted'>" + esc(msg || "") + "</div>";
  $("#toasts").appendChild(d); setTimeout(() => d.remove(), 12000);
}
function beep() { try { const a = new (window.AudioContext || window.webkitAudioContext)(), o = a.createOscillator(), g = a.createGain(); o.connect(g); g.connect(a.destination); o.frequency.value = 880; g.gain.value = .15; o.start(); o.stop(a.currentTime + .25); } catch (e) {} }
function setTimer(fn, ms) { if (timer) clearInterval(timer); timer = setInterval(() => fn().catch(e => console.log(e)), ms); }

// ------------------------------------------------------------------ chart
function drawChart(cv, d, live) {
  const dpr = window.devicePixelRatio || 1, W = cv.clientWidth, H = cv.clientHeight;
  cv.width = W * dpr; cv.height = H * dpr; const g = cv.getContext("2d"); g.scale(dpr, dpr); g.clearRect(0, 0, W, H);
  const cs = d.candles.map(r => ({t: r[0], o: r[1], h: r[2], l: r[3], c: r[4], v: r[5]}));
  if (!cs.length) { g.fillStyle = "#7d889c"; g.fillText(d.candle_note || "Loading candles for this coin... (first open can take a few seconds)", 20, 30); return; }
  if (live) { const k = cs[cs.length - 1]; k.c = live; k.h = Math.max(k.h, live); k.l = Math.min(k.l, live); }
  const R = 70, T = 8, ph = H * 0.74, vh = H * 0.18, n = cs.length, w = Math.min((W - R - 6) / n, 18);
  let hi = Math.max(...cs.map(k => k.h)), lo = Math.min(...cs.map(k => k.l));
  (d.positions || []).forEach(p => { hi = Math.max(hi, p.target_price); lo = Math.min(lo, p.stop_price); });
  const pad = (hi - lo) * .05 || hi * .01; hi += pad; lo -= pad;
  const y = p => T + (hi - p) / (hi - lo) * (ph - T);
  g.font = "11px system-ui"; g.fillStyle = "#7d889c"; g.strokeStyle = "#1c2433"; g.lineWidth = 1;
  for (let i = 0; i <= 4; i++) { const p = lo + (hi - lo) * i / 4, yy = y(p); g.beginPath(); g.moveTo(0, yy); g.lineTo(W - R, yy); g.stroke(); g.fillText(num(p, p < 1 ? 6 : 2), W - R + 6, yy + 4); }
  const vmax = Math.max(...cs.map(k => k.v)) || 1;
  cs.forEach((k, i) => {
    const x = i * w + w / 2, up = k.c >= k.o, col = up ? "#26c281" : "#ef4a5b";
    g.strokeStyle = col; g.fillStyle = col;
    g.beginPath(); g.moveTo(x, y(k.h)); g.lineTo(x, y(k.l)); g.stroke();
    const yo = y(k.o), yc = y(k.c); g.fillRect(x - w * .35, Math.min(yo, yc), w * .7, Math.max(1, Math.abs(yo - yc)));
    g.globalAlpha = .45; const bh = k.v / vmax * vh; g.fillRect(x - w * .35, H - bh, w * .7, bh); g.globalAlpha = 1;
  });
  const line = (arr, col) => { g.strokeStyle = col; g.lineWidth = 1.4; g.beginPath(); let st = false; arr.forEach((v, i) => { if (v == null) return; const x = i * w + w / 2; st ? g.lineTo(x, y(v)) : (g.moveTo(x, y(v)), st = true); }); g.stroke(); g.lineWidth = 1; };
  line(d.sma9, "#ffd166"); line(d.sma21, "#b388ff");
  (d.positions || []).forEach(p => [[p.entry_price, "#4cc2ff", "buy"], [p.stop_price, "#ef4a5b", "stop"], [p.target_price, "#26c281", "target"]].forEach(([v, c, l]) => {
    g.strokeStyle = c; g.setLineDash([5, 4]); g.beginPath(); g.moveTo(0, y(v)); g.lineTo(W - R, y(v)); g.stroke(); g.setLineDash([]); g.fillStyle = c; g.fillText(l, 6, y(v) - 3); }));
  const last = cs[cs.length - 1]; g.fillStyle = last.c >= last.o ? "#26c281" : "#ef4a5b"; g.fillRect(W - R, y(last.c) - 9, R, 18); g.fillStyle = "#04120b"; g.fillText(num(last.c, last.c < 1 ? 6 : 2), W - R + 4, y(last.c) + 4);
  cv.__lay = {cs, w, d};
}
function drawRsi(cv, arr) {
  const dpr = window.devicePixelRatio || 1, W = cv.clientWidth, H = cv.clientHeight; cv.width = W * dpr; cv.height = H * dpr;
  const g = cv.getContext("2d"); g.scale(dpr, dpr); const R = 70, w = Math.min((W - R - 6) / arr.length, 18), y = v => H - 4 - v / 100 * (H - 8);
  g.strokeStyle = "#222b3a"; [30, 70].forEach(v => { g.beginPath(); g.moveTo(0, y(v)); g.lineTo(W - R, y(v)); g.stroke(); });
  g.fillStyle = "#7d889c"; g.font = "11px system-ui"; g.fillText("RSI 30", W - R + 6, y(30) + 4); g.fillText("RSI 70", W - R + 6, y(70) + 4);
  g.strokeStyle = "#4cc2ff"; g.beginPath(); let st = false; arr.forEach((v, i) => { if (v == null) return; const x = i * w + w / 2; st ? g.lineTo(x, y(v)) : (g.moveTo(x, y(v)), st = true); }); g.stroke();
}

// ------------------------------------------------------------------ pages
async function pageHome() {
  $("#view").innerHTML = `<h1>Welcome back</h1><div class="sub">Live market overview, your positions and your assistant.</div>
  <div class="grid two"><div><div class="card" style="margin-bottom:14px"><h2>Assistant</h2><div class="chat" id="chat"></div>
  <div class="row"><input id="ci" style="flex:1" placeholder="Ask: top, positions, accuracy, news, explain SOLUSDT, help"><button id="cs">Send</button></div></div>
  <div class="grid" id="cards"></div></div><div><div class="card" style="margin-bottom:14px"><h2>Breaking news</h2><div id="hnews"></div></div><div class="card"><h2>Alerts</h2><div id="halerts"></div></div></div></div>`;
  async function loadChat() { const c = await api("/api/chat"); $("#chat").innerHTML = c.rows.map(m => `<div class="msg ${m.role}">${esc(m.content)}</div>`).join("") || "<div class='muted'>Say hello, or type help.</div>"; $("#chat").scrollTop = 1e9; }
  async function send() { const t = $("#ci").value.trim(); if (!t) return; $("#ci").value = ""; $("#chat").insertAdjacentHTML("beforeend", `<div class="msg user">${esc(t)}</div><div class="msg assistant muted">thinking...</div>`); $("#chat").scrollTop = 1e9; try { await api("/api/chat", {text: t}); } catch (e) { toast("Chat error", e.message); } loadChat(); }
  $("#cs").onclick = send; $("#ci").onkeydown = e => { if (e.key === "Enter") send(); };
  await loadChat();
  async function draw() {
    const h = await api("/api/home");
    const mv = l => l.map(r => `<tr class="click" onclick="location.hash='#/coin/${r.symbol}'"><td>${esc(r.symbol)}</td><td>${num(r.price, 6)}</td><td class="${cls(r.change_24h)}">${pct(r.change_24h, 1)}</td></tr>`).join("");
    const a = h.accuracy;
    $("#cards").innerHTML = `<div class="card"><h2>Market</h2><div class="big">${h.coins}</div><div class="muted">coins monitored</div></div>
    <div class="card"><h2>Open positions</h2><div class="big ${cls(h.pnl_total)}">${num(h.pnl_total)}</div><div class="muted">${h.positions.length} open, net of all costs</div></div>
    <div class="card"><h2>Prediction record</h2><div class="big">${a.n}</div><div class="muted">${a.n ? "judged, UP signals right " + (a.up_precision == null ? "–" : Math.round(a.up_precision * 100) + "%") : "no judged predictions yet"}</div></div>
    <div class="card"><h2>Top gainers 24h</h2><table>${mv(h.gainers)}</table></div><div class="card"><h2>Top losers 24h</h2><table>${mv(h.losers)}</table></div>`;
    $("#hnews").innerHTML = h.news.map(n => `<div style="margin-bottom:8px"><a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.title)}</a><div class="muted">${esc(n.source)} · ${ago(n.ts)} ${n.flags ? '<span class="tag warn">' + esc(n.flags) + "</span>" : ""}</div></div>`).join("") || "<div class='muted'>No news yet.</div>";
    $("#halerts").innerHTML = h.alerts.map(a => `<div style="margin-bottom:8px"><b>${esc(a.title)}</b><div class="muted">${esc(a.message)}</div></div>`).join("") || "<div class='muted'>No new alerts.</div>";
  }
  await draw(); setTimer(draw, 10000);
}

async function pageMarket() {
  $("#view").innerHTML = `<h1>Market</h1><div class="sub">Every USDT and INR coin on CoinDCX. Click a row for the live chart. Click a heading to sort. Spread is the gap between buy and sell price: a wide spread (orange) eats your profit on top of the 2.2% fees.</div>
  <div class="card"><div class="row" style="margin-bottom:10px"><input id="mf" placeholder="Filter, e.g. BTC"><span class="muted" id="mc"></span></div><div class="tablewrap"><table><thead><tr>
  ${[["symbol", "Coin"], ["price", "Price"], ["change_24h", "24h %"], ["spread", "Spread"], ["trend", "Trend"], ["score", "Score"], ["p_up", "P(up)"], ["rsi", "RSI"], ["volume_quote", "Volume"]].map(([k, t]) => `<th data-k="${k}">${t}</th>`).join("")}
  </tr></thead><tbody id="mt"></tbody></table></div></div>`;
  let rows = [];
  const show = () => { const f = $("#mf").value.toUpperCase(); let r = rows.filter(x => x.symbol.includes(f)); r.sort((a, b) => ((a[sortKey] ?? -1e18) > (b[sortKey] ?? -1e18) ? 1 : -1) * sortDir || 0);
    $("#mc").textContent = r.length + " shown"; $("#mt").innerHTML = r.slice(0, 400).map(x => `<tr class="click" onclick="location.hash='#/coin/${x.symbol}'"><td>${esc(x.symbol)}</td><td>${num(x.price, 6)}</td><td class="${cls(x.change_24h)}">${pct(x.change_24h, 1)}</td><td class="${x.spread > 1 ? "warn" : "muted"}">${x.spread == null ? "–" : x.spread.toFixed(2) + "%"}</td><td class="${x.trend == "UP" ? "up" : x.trend == "DOWN" ? "down" : "muted"}">${x.trend || "–"}</td><td>${x.score == null ? "–" : Math.round(x.score)}</td><td>${x.p_up == null ? "–" : Math.round(x.p_up * 100) + "%"}</td><td>${x.rsi == null ? "–" : Math.round(x.rsi)}</td><td>${num(x.volume_quote, 0)}</td></tr>`).join(""); };
  document.querySelectorAll("th[data-k]").forEach(th => th.onclick = () => { const k = th.dataset.k; sortDir = sortKey == k ? -sortDir : -1; sortKey = k; show(); });
  $("#mf").oninput = show;
  async function draw() { rows = (await api("/api/market")).rows; rows.forEach(r => r.spread = r.ask > 0 && r.bid > 0 ? (r.ask - r.bid) / r.ask * 100 : null); show(); }
  await draw(); setTimer(draw, 10000);
}

async function pageCoin(sym) {
  $("#view").innerHTML = `<div id="ch"></div><div class="grid two" style="margin-top:14px"><div><div class="card"><div id="lc"></div><canvas id="cv" style="height:360px"></canvas><div class="muted" id="tip" style="margin:6px 0">Yellow = 9-candle average, purple = 21-candle average. 5-minute candles.</div><canvas id="rv" style="height:90px"></canvas></div>
  <div class="card" style="margin-top:14px"><h2>News about this coin</h2><div id="cn"></div></div></div><div id="side"></div></div>`;
  let last = null;
  async function draw() {
    const d = await api("/api/coin?symbol=" + encodeURIComponent(sym)); last = d; const m = d.market, s = d.score;
    $("#ch").innerHTML = `<div class="row"><div><h1>${esc(sym)} <span class="tag">${s ? esc(s.trend) : "no scan yet"}</span></h1><div class="big">${m ? num(m.price, 8) : "–"} <span class="${cls(m && m.change_24h)}" style="font-size:16px">${m ? pct(m.change_24h, 2) : ""}</span></div></div>
    <div style="margin-left:auto" class="row"><button class="ghost" id="wb">${d.watching ? "Unwatch" : "Watch"}</button><button class="ghost" id="bb">Ask Brain</button></div></div>`;
    $("#wb").onclick = async () => { await api("/api/watch", {symbol: sym, on: !d.watching}); draw(); };
    $("#bb").onclick = async () => { $("#bb").textContent = "thinking..."; try { const r = await api("/api/brain/opinion", {symbol: sym}); toast("Brain says " + r.opinion, r.text); } catch (e) { toast("Brain", e.message); } $("#bb").textContent = "Ask Brain"; draw(); };
    $("#lc").innerHTML = d.live_chart ? `<div class="note">${esc(d.candle_note || "Chart built from live prices (no exchange candles exist for this coin).")}</div>` : "";
    drawChart($("#cv"), d, m && m.price); drawRsi($("#rv"), d.rsi);
    $("#cn").innerHTML = d.news.map(n => `<div style="margin-bottom:8px"><a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.title)}</a><div class="muted">${esc(n.source)} · ${ago(n.ts)} · sentiment ${n.sentiment}</div></div>`).join("") || "<div class='muted'>No news matched this coin yet.</div>";
    const bar = (l, v, c) => `<div>${l} <b>${v == null ? "–" : Math.round(v * 100) + "%"}</b></div><div class="bar"><i style="width:${(v || 0) * 100}%;background:${c}"></i></div>`;
    const lastModel = d.predictions.find(p => p.source == "model");
    const price = m ? m.price : 0;
    $("#side").innerHTML = `<div class="card"><h2>Prediction (next 60 min)</h2>${s && s.p_up != null ? bar("UP: +4% first", s.p_up, "#26c281") + bar("DOWN: -2% first", s.p_down, "#ef4a5b") + bar("Neither", s.p_expired, "#7d889c") +
      `<div class="muted">A probability, not a promise. A +4% target needs about a 2.2% rise just to break even after fees and TDS.</div>` : `<div class="note">${d.live_chart ? "No prediction for coins that only have a live-price chart." : "No approved prediction model yet. Open the Learning page to train and approve one."}</div>`}
      ${lastModel ? `<div style="margin-top:8px"><b>Why:</b><ul>${lastModel.reasons.split(" | ").map(r => `<li>${esc(r)}</li>`).join("")}</ul></div>` : ""}
      ${s ? `<div class="muted">Score ${Math.round(s.score)}/100 · RSI ${Math.round(s.rsi)} · volume ${num(s.vol_ratio, 1)}x · buyers ${s.ob_ratio == null ? "–" : Math.round(s.ob_ratio * 100) + "%"} of order book</div>` : ""}</div>
      <div class="card" style="margin-top:14px"><h2>Track this coin (stop-loss guard)</h2><div class="muted" style="margin-bottom:8px">Enter what you bought. NAXIS only watches; it never trades.</div>
      <div class="row"><input id="pp" placeholder="Buy price" value="${price || ""}" size="10"><input id="pq" placeholder="Quantity" size="8"></div>
      <div class="row" style="margin-top:8px"><input id="ps" placeholder="Stop (default -2%)" size="12"><input id="pt" placeholder="Target (default +4%)" size="12"></div>
      <div style="margin-top:8px"><button id="pa">Start watching</button></div>
      ${d.positions.map(p => `<div class="note" style="margin-top:10px">Open: bought ${p.entry_price} x ${p.qty}, stop ${num(p.stop_price, 6)}, target ${num(p.target_price, 6)} <span class="tag">${p.level || "ok"}</span></div>`).join("")}</div>`;
    $("#pa").onclick = async () => { try { await api("/api/positions/add", {symbol: sym, price: $("#pp").value, qty: $("#pq").value, stop: $("#ps").value, target: $("#pt").value}); toast("Position added", "The guard is watching " + sym + " every 5 seconds."); draw(); } catch (e) { toast("Could not add", e.message); } };
  }
  $("#cv").onmousemove = e => { const L = $("#cv").__lay; if (!L) return; const i = Math.floor(e.offsetX / L.w); const k = L.cs[i]; if (k) $("#tip").textContent = new Date(k.t * 1000).toLocaleTimeString() + "  O " + num(k.o, 6) + "  H " + num(k.h, 6) + "  L " + num(k.l, 6) + "  C " + num(k.c, 6) + "  Vol " + num(k.v, 0); };
  await draw(); setTimer(draw, 5000);
}

async function pagePositions() {
  $("#view").innerHTML = `<h1>Positions</h1><div class="sub">Coins you hold (or practise with). Live profit or loss after fees, GST and TDS (before 30% tax). NAXIS never places orders.</div>
  <div class="card" style="margin-bottom:14px"><h2>Add a position</h2><div class="row"><input id="a1" placeholder="Coin e.g. SOLUSDT"><input id="a2" placeholder="Buy price"><input id="a3" placeholder="Quantity"><input id="a4" placeholder="Stop (optional)"><input id="a5" placeholder="Target (optional)"><button id="ab">Add</button></div></div>
  <div class="card"><div class="tablewrap"><table><thead><tr><th>Coin</th><th>Status</th><th>Bought</th><th>Now</th><th>Qty</th><th>Stop</th><th>Target</th><th>Net P/L</th><th>%</th><th></th></tr></thead><tbody id="pt"></tbody></table></div></div>`;
  $("#ab").onclick = async () => { try { await api("/api/positions/add", {symbol: $("#a1").value, price: $("#a2").value, qty: $("#a3").value, stop: $("#a4").value, target: $("#a5").value}); draw(); } catch (e) { toast("Could not add", e.message); } };
  async function draw() {
    const r = (await api("/api/positions")).rows;
    $("#pt").innerHTML = r.map(p => `<tr><td><a href="#/coin/${p.symbol}">${esc(p.symbol)}</a></td><td>${p.status}${p.level ? ' <span class="tag">' + p.level + "</span>" : ""}</td><td>${num(p.entry_price, 6)}</td><td>${num(p.price, 6)}</td><td>${num(p.qty, 6)}</td><td>${num(p.stop_price, 6)}</td><td>${num(p.target_price, 6)}</td><td class="${cls(p.pnl)}">${num(p.pnl)}</td><td class="${cls(p.pnl_pct)}">${pct(p.pnl_pct)}</td><td>${p.status == "open" ? `<button class="ghost" data-id="${p.id}">Close</button>` : ""}</td></tr>`).join("") || "<tr><td colspan=10 class='muted'>No positions yet.</td></tr>";
    document.querySelectorAll("button[data-id]").forEach(b => b.onclick = async () => { const pr = prompt("Sell price (leave empty for the current price)", ""); try { await api("/api/positions/close", {id: b.dataset.id, price: pr}); draw(); } catch (e) { toast("Could not close", e.message); } });
  }
  await draw(); setTimer(draw, 5000);
}

async function pagePredictions() {
  $("#view").innerHTML = `<h1>Predictions</h1><div class="sub">Every prediction is saved, then judged against what really happened. Judging takes up to 60 minutes.</div><div class="grid" id="ac"></div><div class="card" style="margin-top:14px"><h2>Calibration of the model (does 20% really mean 20%?)</h2><div id="cal"></div></div><div class="card" style="margin-top:14px"><h2>Recent predictions</h2><div class="tablewrap"><table><thead><tr><th>Time</th><th>Coin</th><th>Source</th><th>UP</th><th>DOWN</th><th>Neither</th><th>Said</th><th>Happened</th></tr></thead><tbody id="pr"></tbody></table></div></div>`;
  async function draw() {
    const a = await api("/api/accuracy");
    const card = (t, r) => `<div class="card"><h2>${t}</h2><div class="big">${r.n}</div><div class="muted">judged · ${r.pending} waiting<br>exact-label accuracy ${r.accuracy == null ? "–" : Math.round(r.accuracy * 100) + "%"}<br>strong UP signals ${r.up_signals}, right ${r.up_precision == null ? "–" : Math.round(r.up_precision * 100) + "%"}<br>avg net result per UP signal ${r.ev_net == null ? "–" : pct(r.ev_net * 100)}</div></div>`;
    $("#ac").innerHTML = card("Model", a.model) + card("Baseline (no skill)", a.baseline) + card("Brain opinions", a.brain);
    $("#cal").innerHTML = a.model.calibration.length ? `<table><thead><tr><th>Model said</th><th>Cases</th><th>Average predicted</th><th>Actually happened</th></tr></thead>${a.model.calibration.map(c => `<tr><td>${c.range}</td><td>${c.n}</td><td>${Math.round(c.predicted * 100)}%</td><td>${Math.round(c.actual * 100)}%</td></tr>`).join("")}</table>` : "<span class='muted'>Not enough judged predictions yet.</span>";
    const r = (await api("/api/predictions")).rows;
    $("#pr").innerHTML = r.map(p => `<tr title="${esc(p.reasons)}"><td>${ago(p.ts)}</td><td><a href="#/coin/${p.symbol}">${esc(p.symbol)}</a></td><td>${p.source}</td><td>${Math.round(p.p_up * 100)}%</td><td>${Math.round(p.p_down * 100)}%</td><td>${Math.round(p.p_expired * 100)}%</td><td>${p.label}</td><td class="${p.outcome == p.label ? "up" : p.outcome ? "down" : "muted"}">${p.outcome || "waiting"}</td></tr>`).join("");
  }
  await draw(); setTimer(draw, 15000);
}

async function pageNews() {
  $("#view").innerHTML = `<h1>World crypto news</h1><div class="sub">Public headlines, matched to coins, with simple sentiment and event flags (HACK, BAN, DELIST, LEGAL, ETF, LISTING).</div><div class="card" id="nl"></div>`;
  async function draw() { const r = (await api("/api/news")).rows; $("#nl").innerHTML = r.map(n => `<div style="padding:8px 0;border-bottom:1px solid var(--line)"><a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.title)}</a><div class="muted">${esc(n.source)} · ${ago(n.ts)} · sentiment <span class="${cls(n.sentiment)}">${n.sentiment}</span> ${n.flags ? '<span class="tag warn">' + esc(n.flags) + "</span>" : ""} ${esc((n.symbols || "").replace(/^,|,$/g, "").replace(/,/g, " "))}</div></div>`).join("") || "<span class='muted'>No news collected yet (it downloads every 10 minutes while NAXIS runs).</span>"; }
  await draw(); setTimer(draw, 30000);
}

async function pageLearning() {
  $("#view").innerHTML = `<h1>Learning</h1><div class="sub">NAXIS proposes. You decide. A model is only used after you approve it, and you can roll back at any time.</div>
  <div class="card" style="margin-bottom:14px"><div class="row"><button id="tr">Train and compare models</button><button class="ghost" id="rb">Roll back to previous model</button><span id="ts" class="muted"></span></div>
  <div class="muted" style="margin-top:8px">Uses real saved history only. The newest 30% of the data is kept unseen for testing. Takes several minutes on an old PC.</div></div>
  <div class="card" style="margin-bottom:14px"><h2>Models</h2><div class="tablewrap"><table><thead><tr><th>#</th><th>Name</th><th>Status</th><th>Log-loss</th><th>Baseline</th><th>Test rows</th><th>Alert level</th><th></th></tr></thead><tbody id="ml"></tbody></table></div></div>
  <div class="card"><h2>Experiments</h2><div id="ex"></div></div>`;
  $("#tr").onclick = async () => { const r = await api("/api/learning/train", {}); toast("Training", r.started ? "Started. This page updates when it finishes." : r.reason); draw(); };
  $("#rb").onclick = async () => { const t = prompt("Type ROLLBACK to go back to the previously approved model"); if (!t) return; try { await api("/api/learning/rollback", {confirm: t}); draw(); } catch (e) { toast("Rollback", e.message); } };
  async function draw() {
    const l = await api("/api/learning"); const t = l.train || {};
    $("#ts").textContent = t.running ? "Training is running..." : t.error ? "Last training failed: " + t.error : t.finished ? "Last training finished " + ago(t.finished) : "";
    $("#tr").disabled = !!t.running;
    $("#ml").innerHTML = l.models.map(m => { const x = m.metrics; return `<tr><td>${m.id}</td><td>${esc(m.name)}</td><td>${m.status}${String(l.active) == String(m.id) ? ' <span class="tag up">ACTIVE</span>' : ""}</td><td>${x.logloss == null ? "–" : x.logloss.toFixed(4)}</td><td>${x.baseline_logloss == null ? "–" : x.baseline_logloss.toFixed(4)}</td><td>${x.n_test || "–"}</td><td>${x.alert_p_up == null ? "none" : x.alert_p_up}</td><td>${m.status == "candidate" ? `<button data-a="${m.id}">Approve</button> <button class="ghost" data-r="${m.id}">Reject</button>` : ""}</td></tr>`; }).join("") || "<tr><td colspan=8 class='muted'>No models yet. Run the backfill, then press Train.</td></tr>";
    document.querySelectorAll("button[data-a]").forEach(b => b.onclick = async () => { const c = prompt("Approving makes NAXIS use this model for predictions.\nType APPROVE to confirm:"); if (!c) return; try { await api("/api/learning/approve", {id: b.dataset.a, confirm: c}); draw(); } catch (e) { toast("Approve", e.message); } });
    document.querySelectorAll("button[data-r]").forEach(b => b.onclick = async () => { await api("/api/learning/reject", {id: b.dataset.r}); draw(); });
    $("#ex").innerHTML = l.experiments.map(e => `<div style="padding:6px 0;border-bottom:1px solid var(--line)"><b>${esc(e.name)}</b> <span class="muted">${esc(e.description)} · ${ago(e.ts)}</span><div>${esc(e.verdict)}</div></div>`).join("") || "<span class='muted'>No experiments yet.</span>";
  }
  await draw(); setTimer(draw, 5000);
}

async function pageAlerts() {
  $("#view").innerHTML = `<h1>Alerts</h1><div class="sub">Stop-loss guard, news risk and strong signals.</div><div class="row" style="margin-bottom:10px"><button class="ghost" id="aa">Mark all as read</button><button class="ghost" id="an">Enable desktop notifications</button></div><div class="card" id="al"></div>`;
  $("#aa").onclick = async () => { await api("/api/alerts/ack", {id: "all"}); draw(); };
  $("#an").onclick = () => window.Notification ? Notification.requestPermission().then(p => toast("Notifications", p)) : toast("Notifications", "On the phone, alerts come from the NAXIS app itself.");
  async function draw() { const r = (await api("/api/alerts")).rows; $("#al").innerHTML = r.map(a => `<div style="padding:8px 0;border-bottom:1px solid var(--line);opacity:${a.acked ? .55 : 1}"><b class="${a.level == "critical" || a.level == "high" ? "down" : a.level == "medium" ? "warn" : ""}">${esc(a.title)}</b> <span class="muted">${ago(a.ts)} · ${a.kind}</span><div class="muted">${esc(a.message)}</div></div>`).join("") || "<span class='muted'>No alerts yet.</span>"; }
  await draw(); setTimer(draw, 5000);
}

async function pageSettings() {
  $("#view").innerHTML = `<h1>Settings and health</h1><div class="sub">Everything runs on this PC. Nothing leaves it except public market and news requests.</div><div class="grid" id="sg"></div>`;
  async function draw() {
    const [h, s] = await Promise.all([api("/api/health"), api("/api/settings")]);
    const jobs = Object.entries(h.jobs).map(([k, v]) => `<tr><td>${k}</td><td class="${v.ok ? "up" : "down"}">${v.ok ? "ok" : "failing"}</td><td>${ago(v.ts)}</td><td class="muted">${esc(v.error || "")}</td></tr>`).join("") || "<tr><td colspan=4 class='muted'>Monitor not running (started with --no-monitor).</td></tr>";
    $("#sg").innerHTML = `<div class="card"><h2>Background jobs</h2><table><tbody>${jobs}</tbody></table></div>
    <div class="card"><h2>Data health</h2><div>Market data age: <b class="${h.data_age_sec != null && h.data_age_sec < 60 ? "up" : "down"}">${h.data_age_sec == null ? "no data" : h.data_age_sec + "s"}</b></div><div>Invalid rows rejected: ${h.rejected_rows}</div><div>Database: ${h.db_mb} MB · NAXIS memory: ${h.memory_mb} MB</div><div>Active model: ${h.active_model || "none"} · alert level ${h.alert_p_up == null ? "none" : h.alert_p_up}</div><h2 style="margin-top:12px">Recent problems</h2>${h.issues.map(i => `<div class="muted">${ago(i.ts)} ${esc(i.source)}: ${esc(i.detail)}</div>`).join("") || "<div class='muted'>None</div>"}</div>
    <div class="card"><h2>Brain (local language model)</h2><div>Status: <b class="${s.brain.running ? "up" : "warn"}">${s.brain.running ? "running" : "not running"}</b></div><div class="muted">Models: ${esc(s.brain.models.join(", ") || "none")}</div><div class="row" style="margin-top:8px"><input id="bm" value="${esc(s.brain_model)}"><button id="bs">Save model name</button></div><div class="muted" style="margin-top:8px">Run <code>python -m app.cli hardware</code> first to see if your PC can run it. Nothing is downloaded automatically.</div></div>
    <div class="card"><h2>Watchlist</h2><div>${s.watchlist.map(w => `<span class="tag">${esc(w)}</span> `).join("") || "<span class='muted'>Empty. Use Watch on a coin page.</span>"}</div></div>
    <div class="card"><h2>Backups</h2><button id="bk">Back up the database now</button><div class="muted" style="margin-top:8px">${s.backups.map(esc).join("<br>") || "No backups yet. NAXIS makes one daily while running."}</div></div>`;
    $("#bs").onclick = async () => { await api("/api/settings", {brain_model: $("#bm").value}); toast("Saved", ""); };
    $("#bk").onclick = async () => { const r = await api("/api/backup", {}); toast("Backup saved", r.file); draw(); };
  }
  await draw(); setTimer(draw, 10000);
}

// ------------------------------------------------------------------ router and alerts
const pages = {home: pageHome, market: pageMarket, positions: pagePositions, predictions: pagePredictions, news: pageNews, learning: pageLearning, alerts: pageAlerts, settings: pageSettings};
async function route() {
  if (timer) clearInterval(timer);
  const parts = (location.hash || "#/home").slice(2).split("/"), name = parts[0] || "home";
  document.querySelectorAll("nav a").forEach(a => a.classList.toggle("on", a.dataset.r == name || (name == "coin" && a.dataset.r == "market")));
  try { name == "coin" ? await pageCoin(decodeURIComponent(parts[1] || "")) : await (pages[name] || pageHome)(); }
  catch (e) { $("#view").innerHTML = "<div class='note'>Could not load this page: " + esc(e.message) + "</div>"; }
}
async function poll() {
  try {
    const [a, h] = await Promise.all([api("/api/alerts?unacked=1"), api("/api/health")]);
    $("#bell").textContent = "Alerts " + a.rows.length; $("#bell").className = "pill" + (a.rows.length ? " hot" : "");
    const age = h.data_age_sec; $("#live").textContent = age == null ? "waiting for data" : age < 60 ? "LIVE · " + age + "s" : "STALE · " + Math.round(age / 60) + "m old"; $("#live").className = "pill " + (age != null && age < 60 ? "ok" : "bad");
    $("#foot").innerHTML = (h.counts.market_latest) + " coins<br>" + h.counts.candles + " candles<br>" + (h.memory_mb || "?") + " MB RAM";
    a.rows.slice().reverse().forEach(x => { if (!seen.has(x.id)) { seen.add(x.id); if (!firstAlerts) { toast(x.title, x.message, x.level); beep(); if (window.Notification && Notification.permission == "granted") new Notification(x.title, {body: x.message}); } } });
    firstAlerts = false;
  } catch (e) { $("#live").textContent = "offline"; $("#live").className = "pill bad"; }
}
$("#q").onkeydown = e => { if (e.key == "Enter") { const v = e.target.value.trim().toUpperCase(); if (v) location.hash = "#/coin/" + (/(USDT|INR)$/.test(v) ? v : v + "USDT"); } };
window.addEventListener("hashchange", route); window.addEventListener("resize", () => { if (location.hash.startsWith("#/coin")) route(); });
route(); poll(); setInterval(poll, 5000);
