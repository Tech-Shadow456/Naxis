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
function toast(title, msg, level, kind) {
  const box = $("#toasts"); while (box.children.length >= 3) box.firstChild.remove();      // never more than 3 on screen
  const d = document.createElement("div"); d.className = "toast " + (level || "");
  d.innerHTML = "<b>" + esc(title) + "</b><div class='tmsg'>" + esc(msg || "") + "</div>" +
    (kind == "momentum" ? "<div class='tact'><button class='ghost' data-mute>🔕 Mute momentum alerts</button></div>" : "");
  const swiped = swipeable(d);
  d.onclick = e => { if (swiped()) return; if (e.target.closest("[data-mute]")) { muteMomentum(true); } d.remove(); };
  box.appendChild(d); setTimeout(() => d.remove(), 7000);
}
// Slide a pop-up left or right to dismiss it (finger or mouse). Returns a function telling whether the last gesture was a slide.
function swipeable(d) {
  let x0 = null, dx = 0, moved = false;
  d.style.touchAction = "pan-y";
  d.addEventListener("pointerdown", e => { x0 = e.clientX; dx = 0; moved = false; d.style.transition = "none"; });
  d.addEventListener("pointermove", e => {
    if (x0 == null) return; dx = e.clientX - x0;
    if (Math.abs(dx) > 6) { moved = true; try { d.setPointerCapture(e.pointerId); } catch (_) { /* not supported: still works */ } }
    if (moved) { d.style.transform = `translateX(${dx}px)`; d.style.opacity = Math.max(.2, 1 - Math.abs(dx) / 220); }
  });
  const end = () => {
    if (x0 == null) return; x0 = null; d.style.transition = "transform .18s, opacity .18s";
    if (Math.abs(dx) > 70) { d.style.transform = `translateX(${dx > 0 ? 420 : -420}px)`; d.style.opacity = 0; setTimeout(() => d.remove(), 180); }
    else { d.style.transform = ""; d.style.opacity = ""; }
  };
  d.addEventListener("pointerup", end); d.addEventListener("pointercancel", end);
  return () => moved;
}
async function muteMomentum(mute) {
  try { await api("/api/momentum/settings", {notify: mute ? 0 : 1}); toast(mute ? "Momentum alerts muted" : "Momentum alerts on", mute ? "No more pop-ups or phone notifications for momentum. They are still saved on the Momentum page. Turn them back on there." : "You will be notified again.", ""); if (location.hash.startsWith("#/momentum")) route(); }
  catch (e) { toast("Could not change", e.message); }
}
function beep() { try { const a = new (window.AudioContext || window.webkitAudioContext)(), o = a.createOscillator(), g = a.createGain(); o.connect(g); g.connect(a.destination); o.frequency.value = 880; g.gain.value = .15; o.start(); o.stop(a.currentTime + .25); } catch (e) {} }
function setTimer(fn, ms) { if (timer) clearInterval(timer); timer = setInterval(() => fn().catch(e => console.log(e)), ms); }

const compact = v => v == null ? "–" : Math.abs(v) >= 1e9 ? (v / 1e9).toFixed(2) + "B" : Math.abs(v) >= 1e6 ? (v / 1e6).toFixed(2) + "M" : Math.abs(v) >= 1e3 ? (v / 1e3).toFixed(1) + "k" : Number(v).toFixed(0);
const heatColor = c => c == null ? "rgba(125,139,171,.15)" : c >= 0 ? `rgba(46,229,157,${(.10 + Math.min(Math.abs(c) / 8, 1) * .55).toFixed(2)})` : `rgba(255,84,112,${(.10 + Math.min(Math.abs(c) / 8, 1) * .55).toFixed(2)})`;
function spark(a, w = 72, h = 24) {
  if (!a || a.length < 3) return `<span class="muted">–</span>`;
  const mn = Math.min(...a), mx = Math.max(...a), r = mx - mn || mx * 1e-6 || 1, up = a[a.length - 1] >= a[0];
  const pts = a.map((v, i) => (i / (a.length - 1) * (w - 2) + 1).toFixed(1) + "," + (h - 2 - (v - mn) / r * (h - 4)).toFixed(1)).join(" ");
  return `<svg class="spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><polyline fill="none" stroke="${up ? "#2ee59d" : "#ff5470"}" stroke-width="1.6" stroke-linejoin="round" points="${pts}"/></svg>`;
}
// ------------------------------------------------------------------ display currency (USDT <-> INR) and theme
const fx = {mode: "USD", rate: 0};
const conv = sym => fx.mode == "INR" && fx.rate && !String(sym).endsWith("INR") ? fx.rate : 1;
const pxs = (sym, p) => { if (p == null) return "–"; const v = p * conv(sym); return (fx.mode == "INR" ? "₹" : "") + num(v, v >= 100 ? 2 : v >= 1 ? 4 : 8); };
const vols = (sym, v) => v == null ? "–" : (fx.mode == "INR" ? "₹" + compact(v * conv(sym)) : String(sym).endsWith("INR") ? "₹" + compact(v) : "$" + compact(v));
function atext(a) {   // alert text; turns USDT amounts into rupees when the ₹ button is on (display only, uses CoinDCX's own USDT/INR price)
  const m = String(a.message || ""); if (fx.mode != "INR" || !fx.rate || m.includes("₹") || String(a.symbol || "").endsWith("INR")) return m;
  const inr = v => "₹" + (v >= 100 ? v.toLocaleString(undefined, {maximumFractionDigits: 2}) : Number(v.toPrecision(5)).toString());
  return m.replace(/\$([\d,]+(?:\.\d+)?)/g, (_, n) => inr(parseFloat(n.replace(/,/g, "")) * fx.rate))
    .replace(/\b(Price|Target|stop) (\d[\d.]*(?:e[+-]?\d+)?)/g, (_, k, n) => k + " " + inr(parseFloat(n) * fx.rate));
}
async function loadRate() { try { const r = await api("/api/rate"); fx.rate = r.rate; fx.mode = r.mode; renderToggles(); } catch (e) { /* keep the last rate */ } }
async function toggleCurrency() {
  const m = fx.mode == "INR" ? "USD" : "INR";
  try { const r = await api("/api/currency", {mode: m}); fx.mode = r.mode; fx.rate = r.rate; renderToggles(); route(); } catch (e) { toast("Could not change currency", e.message); }
}
function setTheme(t, save = true) {
  document.documentElement.dataset.theme = t;
  if (save) { try { localStorage.setItem("naxis_theme", t); } catch (e) { /* blocked */ } }
  const mt = document.querySelector('meta[name="theme-color"]'); if (mt) mt.content = t == "light" ? "#f3f6fb" : "#070a12"; renderToggles();
}
const toggleTheme = () => setTheme(document.documentElement.dataset.theme == "light" ? "dark" : "light");
function renderToggles() {
  const light = document.documentElement.dataset.theme == "light", c = $("#cur"), t = $("#theme");
  if (c) { c.textContent = fx.mode == "INR" ? "₹" : "$"; c.title = fx.mode == "INR" ? "Showing rupees (USDT x " + num(fx.rate, 2) + "). Tap to show USDT" : "Showing USDT. Tap to convert prices to rupees"; c.classList.toggle("on", fx.mode == "INR"); }
  if (t) t.textContent = light ? "☀️" : "🌙";
  document.querySelectorAll(".mcur").forEach(e => e.textContent = fx.mode == "INR" ? "💱 Show USDT prices" : "💱 Convert prices to INR (₹)");
  document.querySelectorAll(".mthm").forEach(e => e.textContent = light ? "🌙 Switch to dark mode" : "☀️ Switch to light mode");
}

// ------------------------------------------------------------------ app zoom, tabs, refresh
let uiZ = 1; try { uiZ = parseFloat(localStorage.getItem("naxis_zoom") || "1") || 1; } catch (e) { /* default */ }
let zTick = 0;
function setZoom(z, save = true) {
  uiZ = Math.max(.75, Math.min(1.35, Math.round(z * 100) / 100)); document.documentElement.style.setProperty("--z", uiZ);
  const zv = $("#zval"); if (zv) zv.textContent = Math.round(uiZ * 100) + "%";
  if (save) { try { localStorage.setItem("naxis_zoom", uiZ); } catch (e) { /* blocked */ } }
  if (!zTick) zTick = requestAnimationFrame(() => { zTick = 0; window.dispatchEvent(new Event("resize")); });
}
function tabify(root, key, onTab) {
  const btns = root.querySelectorAll(".tabs button"), panes = root.querySelectorAll(".tabpane");
  const open = t => { btns.forEach(b => b.classList.toggle("on", b.dataset.t == t)); panes.forEach(p => p.classList.toggle("on", p.dataset.p == t)); try { sessionStorage.setItem("tab:" + key, t); } catch (e) { /* blocked */ } if (onTab) onTab(t); };
  btns.forEach(b => b.onclick = () => open(b.dataset.t));
  let saved = null; try { saved = sessionStorage.getItem("tab:" + key); } catch (e) { /* blocked */ }
  open(saved && root.querySelector(`.tabs button[data-t="${saved}"]`) ? saved : btns[0].dataset.t);
  return open;
}
const ring = v => { const n = v == null ? null : Math.max(0, Math.min(100, Math.round(v))); return `<div class="ring" style="--p:${n || 0};--rc:${n == null ? "var(--muted)" : n >= 65 ? "var(--up)" : n >= 40 ? "var(--warn)" : "var(--down)"}"><b>${n == null ? "–" : n}</b><small>SCORE</small></div>`; };
const dv = (sym, v) => fx.mode == "INR" ? (String(sym).endsWith("INR") ? v : v * (fx.rate || 0)) : (String(sym).endsWith("INR") ? v / (fx.rate || 1) : v);
const money = v => (v < 0 ? "-" : "") + (fx.mode == "INR" ? "₹" : "$") + Math.abs(v).toLocaleString(undefined, {maximumFractionDigits: 2});
const dur = s => s >= 86400 ? Math.floor(s / 86400) + "d " + Math.floor(s % 86400 / 3600) + "h" : s >= 3600 ? Math.floor(s / 3600) + "h " + Math.floor(s % 3600 / 60) + "m" : Math.max(1, Math.round(s / 60)) + "m";
const dstr = ts => ts ? new Date(ts * 1000).toLocaleString([], {day: "numeric", month: "short", year: "2-digit", hour: "2-digit", minute: "2-digit"}) : "–";

// ------------------------------------------------------------------ avatars and profile picture
function avatar(sym, size = 26) {
  const base = String(sym || "?").replace(/(USDT|INR)$/, "") || "?";
  let h = 0; for (const ch of base) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return `<span class="av" style="width:${size}px;height:${size}px;font-size:${Math.round(size * (base.length > 3 ? .3 : .36))}px;background:linear-gradient(135deg,hsl(${h},75%,58%),hsl(${(h + 45) % 360},70%,38%))">${esc(base.slice(0, 4))}</span>`;
}
const coinCell = sym => `<span class="coincell">${avatar(sym)}<b>${esc(sym)}</b></span>`;
const PRESETS = [["#4cc2ff", "#7b61ff"], ["#2ee59d", "#0aa37f"], ["#ff9f43", "#ff5470"], ["#b388ff", "#ff5fa2"], ["#ffd166", "#ff9f43"], ["#5eead4", "#3b82f6"]];
function getMe() { try { return JSON.parse(localStorage.getItem("naxis_me") || "{}"); } catch (e) { return {}; } }
function setMe(o) { try { localStorage.setItem("naxis_me", JSON.stringify(o)); } catch (e) { toast("Could not save", "This browser blocks local storage, so the picture is kept only until you close the app."); window.__me = o; } renderMe(); }
function renderMe() {
  const me = Object.assign({}, window.__me || {}, getMe()), el = $("#me"); if (!el) return;
  const p = PRESETS[me.preset || 0] || PRESETS[0];
  el.innerHTML = me.img ? `<img src="${me.img}" alt="">` : `<span style="background:linear-gradient(135deg,${p[0]},${p[1]})">${esc((me.name || "N").trim().slice(0, 1).toUpperCase() || "N")}</span>`;
}
function openMe() {
  const old = $("#mepanel"); if (old) { old.remove(); return; }
  const me = getMe(), d = document.createElement("div"); d.id = "mepanel"; d.className = "mepanel";
  d.innerHTML = `<h2>Your profile</h2><input id="men" placeholder="Your name" value="${esc(me.name || "")}" maxlength="20"><div class="row" style="margin:10px 0">${PRESETS.map((c, i) => `<button class="sw ${!me.img && (me.preset || 0) == i ? "on" : ""}" data-i="${i}" style="background:linear-gradient(135deg,${c[0]},${c[1]})"></button>`).join("")}</div>
    <div class="row"><button id="mep">Choose photo</button><button class="ghost" id="mer">Remove photo</button><button class="ghost" id="mex">Close</button></div><input type="file" id="mef" accept="image/*" hidden>`;
  document.body.appendChild(d);
  $("#men").oninput = e => { setMe(Object.assign(getMe(), {name: e.target.value})); if (location.hash.startsWith("#/home") || !location.hash) route(); };
  d.querySelectorAll(".sw").forEach(b => b.onclick = () => { const m = getMe(); delete m.img; m.preset = +b.dataset.i; setMe(m); d.remove(); });
  $("#mep").onclick = () => $("#mef").click(); $("#mex").onclick = () => d.remove();
  $("#mer").onclick = () => { const m = getMe(); delete m.img; setMe(m); d.remove(); };
  $("#mef").onchange = e => {
    const f = e.target.files[0]; if (!f) return; const img = new Image(), url = URL.createObjectURL(f);
    img.onload = () => { const c = document.createElement("canvas"), k = Math.min(1, 160 / Math.min(img.width, img.height)), w = img.width * k, h = img.height * k; c.width = c.height = 160;
      const g = c.getContext("2d"); g.drawImage(img, (160 - w) / 2, (160 - h) / 2, w, h); URL.revokeObjectURL(url);
      const m = getMe(); m.img = c.toDataURL("image/jpeg", .85); setMe(m); d.remove(); };
    img.onerror = () => toast("Could not read that picture", "Try a JPG or PNG photo."); img.src = url;
  };
}

// ------------------------------------------------------------------ pages
async function pageHome() {
  $("#view").innerHTML = `<div class="strip" id="strip"></div><div class="pulse" id="pulse"></div>
  <div class="fitrow"><div class="card heatcard fitgrow"><h2>Heatmap · top 40 by volume</h2><div class="heat" id="heat"></div></div>
  <div class="card tabcard fitgrow" id="htab"><div class="tabs"><button data-t="mom">Momentum</button><button data-t="alerts">Alerts</button><button data-t="news">News</button><button data-t="chat">Assistant</button><button data-t="over">Overview</button></div>
    <div class="tabpane" data-p="mom"><div id="hmom"></div></div><div class="tabpane" data-p="alerts"><div id="halerts"></div></div><div class="tabpane" data-p="news"><div id="hnews"></div></div>
    <div class="tabpane chatpane" data-p="chat"><div class="chat" id="chat"></div><div class="row"><input id="ci" style="flex:1" placeholder="Ask: top, positions, accuracy, news, explain SOLUSDT, help"><button id="cs">Send</button></div></div>
    <div class="tabpane" data-p="over"><div class="grid" id="cards"></div></div></div></div>`;
  tabify($("#htab"), "home");
  async function loadChat() { const c = await api("/api/chat"); $("#chat").innerHTML = c.rows.map(m => `<div class="msg ${m.role}">${esc(m.content)}</div>`).join("") || "<div class='muted'>Say hello, or type help.</div>"; $("#chat").scrollTop = 1e9; }
  async function send() { const t = $("#ci").value.trim(); if (!t) return; $("#ci").value = ""; $("#chat").insertAdjacentHTML("beforeend", `<div class="msg user">${esc(t)}</div><div class="msg assistant muted">thinking...</div>`); $("#chat").scrollTop = 1e9; try { await api("/api/chat", {text: t}); } catch (e) { toast("Chat error", e.message); } loadChat(); }
  $("#cs").onclick = send; $("#ci").onkeydown = e => { if (e.key === "Enter") send(); };
  await loadChat();
  async function draw() {
    const h = await api("/api/home");
    const mv = l => l.map(r => `<tr class="click" onclick="location.hash='#/coin/${r.symbol}'"><td>${coinCell(r.symbol)}</td><td>${pxs(r.symbol, r.price)}</td><td class="${cls(r.change_24h)}">${pct(r.change_24h, 1)}</td></tr>`).join("");
    $("#strip").innerHTML = h.gainers.slice(0, 8).map(r => `<a class="chipc" href="#/coin/${r.symbol}">${avatar(r.symbol, 22)}<span>${esc(r.symbol.replace(/(USDT|INR)$/, ""))}</span><b class="${cls(r.change_24h)}">${pct(r.change_24h, 1)}</b></a>`).join("");
    const pl = h.pulse, tot = pl.up + pl.down + pl.flat || 1;
    $("#pulse").innerHTML = `<div class="tile"><span>Market breadth</span><b>${pl.up} up · ${pl.down} down</b><div class="split"><i class="g" style="width:${pl.up / tot * 100}%"></i><i class="r" style="width:${pl.down / tot * 100}%"></i></div></div>
      <div class="tile"><span>24h USDT volume</span><b>$${compact(pl.usdt_volume)}</b><small>${h.coins} coins watched</small></div>
      <div class="tile"><span>Momentum alerts (1h)</span><b>${pl.momentum_1h}</b><small>${pl.risky_1h} flagged risky</small></div>
      <div class="tile"><span>Open P&amp;L</span><b class="${cls(h.pnl_total)}">${num(h.pnl_total)}</b><small>${h.positions.length} open positions</small></div>`;
    $("#heat").innerHTML = h.heat.map(r => `<a class="ht" href="#/coin/${r.symbol}" style="background:${heatColor(r.change_24h)}"><b>${esc(r.symbol.replace(/(USDT|INR)$/, ""))}</b><span class="${cls(r.change_24h)}">${pct(r.change_24h, 1)}</span></a>`).join("") || "<span class='muted'>Waiting for market data...</span>";
    $("#hmom").innerHTML = h.momentum_recent.map(r => `<a class="mrow" href="#/coin/${r.symbol}">${avatar(r.symbol, 24)}<b>${esc(r.symbol.replace(/(USDT|INR)$/, ""))}</b><span class="up">+${num(r.gain, 1)}%</span><span class="muted">${esc(RULE_LABEL[r.rule] || r.rule)}</span>${r.risky ? '<span class="tag warn">⚠️ risky</span>' : ""}<span class="muted mr-end">${ago(r.ts)}</span><span class="${r.outcome == "UP" ? "up" : r.outcome == "DOWN" ? "down" : "muted"}">${r.outcome || "…"}</span></a>`).join("") || "<div class='muted'>No momentum alerts yet.</div>";
    const a = h.accuracy;
    $("#cards").innerHTML = `<div class="card"><h2>Market</h2><div class="big">${h.coins}</div><div class="muted">coins monitored</div></div>
    <div class="card"><h2>Open positions</h2><div class="big ${cls(h.pnl_total)}">${num(h.pnl_total)}</div><div class="muted">${h.positions.length} open, net of all costs</div></div>
    <div class="card"><h2>Prediction record</h2><div class="big">${a.n}</div><div class="muted">${a.n ? "judged, UP signals right " + (a.up_precision == null ? "–" : Math.round(a.up_precision * 100) + "%") : "no judged predictions yet"}</div></div>
    <div class="card"><h2>Top gainers 24h</h2><table>${mv(h.gainers)}</table></div><div class="card"><h2>Top losers 24h</h2><table>${mv(h.losers)}</table></div>`;
    $("#hnews").innerHTML = h.news.map(n => `<div style="margin-bottom:8px"><a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.title)}</a><div class="muted">${esc(n.source)} · ${ago(n.ts)} ${n.flags ? '<span class="tag warn">' + esc(n.flags) + "</span>" : ""}</div></div>`).join("") || "<div class='muted'>No news yet.</div>";
    $("#halerts").innerHTML = h.alerts.map(a => `<div style="margin-bottom:8px"><b>${esc(a.title)}</b><div class="muted">${esc(atext(a))}</div></div>`).join("") || "<div class='muted'>No new alerts.</div>";
  }
  await draw(); setTimer(draw, 10000);
}

async function pageMarket() {
  $("#view").innerHTML = `<h1>Market</h1><div class="sub">Every USDT and INR coin on CoinDCX. Click a row for the live chart. Click a heading to sort. Spread is the gap between buy and sell price: a wide spread (orange) eats your profit on top of the 2.2% fees.</div>
  <div class="card fitgrow tcard"><div class="row" style="margin-bottom:10px"><input id="mf" placeholder="Filter, e.g. BTC"><span class="muted" id="mc"></span></div><div class="tablewrap"><table><thead><tr>
  ${[["symbol", "Coin"], ["price", "Price"], ["change_24h", "24h %"], [null, "20 min"], ["ob_ratio", "Buyers vs sellers"], ["spread", "Spread"], ["trend", "Trend"], ["score", "Score"], ["p_up", "P(up)"], ["rsi", "RSI"], ["volume_quote", "Volume"]].map(([k, t]) => k ? `<th data-k="${k}">${t}</th>` : `<th>${t}</th>`).join("")}
  </tr></thead><tbody id="mt"></tbody></table></div></div>`;
  let rows = [], limit = 300;
  const show = () => { const f = $("#mf").value.toUpperCase(); let r = rows.filter(x => x.symbol.includes(f)); r.sort((a, b) => ((a[sortKey] ?? -1e18) > (b[sortKey] ?? -1e18) ? 1 : -1) * sortDir || 0);
    $("#mc").innerHTML = (r.length > limit ? limit + " of " + r.length + " coins shown. " : r.length + " coins. ") + (r.length > limit ? '<a href="#" id="ma">Show all</a>' : ""); if ($("#ma")) $("#ma").onclick = e => { e.preventDefault(); limit = 1e6; show(); }; $("#mt").innerHTML = r.slice(0, limit).map(x => `<tr class="click" onclick="location.hash='#/coin/${x.symbol}'"><td>${coinCell(x.symbol)}</td><td>${x.price > 0 ? pxs(x.symbol, x.price) : "–"}</td><td class="${cls(x.change_24h)}">${pct(x.change_24h, 1)}</td><td>${spark(x.spark)}</td><td>${x.ob_ratio == null ? "<span class='muted'>–</span>" : `<span class="mbar" title="${Math.round(x.ob_ratio * 100)}% buyers"><i style="width:${x.ob_ratio * 100}%"></i></span>`}</td><td class="${x.spread > 1 ? "warn" : "muted"}">${x.spread == null ? "–" : x.spread.toFixed(2) + "%"}</td><td class="${x.trend == "UP" ? "up" : x.trend == "DOWN" ? "down" : "muted"}">${x.trend || "–"}</td><td>${x.score == null ? "–" : Math.round(x.score)}</td><td>${x.p_up == null ? "–" : Math.round(x.p_up * 100) + "%"}</td><td>${x.rsi == null ? "–" : Math.round(x.rsi)}</td><td>${num(x.volume_quote, 0)}</td></tr>`).join(""); };
  document.querySelectorAll("th[data-k]").forEach(th => th.onclick = () => { const k = th.dataset.k; sortDir = sortKey == k ? -sortDir : -1; sortKey = k; show(); });
  $("#mf").oninput = show;
  async function draw() { rows = (await api("/api/market")).rows; rows.forEach(r => r.spread = r.ask > 0 && r.bid > 0 ? (r.ask - r.bid) / r.ask * 100 : null); show(); }
  await draw(); setTimer(draw, 10000);
}

async function pageCoin(sym) {
  $("#view").innerHTML = `<div id="ch"></div><div class="fitrow coinrow"><div class="card chartcard fitgrow"><div id="lc"></div><div id="chart" class="fitchart"></div></div>
  <div class="card tabcard fitgrow" id="ctab"><div class="tabs"><button data-t="book">Order book</button><button data-t="alarms">Alarms</button><button data-t="stats">Stats</button><button data-t="analysis">Analysis</button><button data-t="news">News</button></div>
    <div class="tabpane" data-p="book"><div id="obhost"></div></div><div class="tabpane" data-p="alarms"><div id="alarmhost"></div></div>
    <div class="tabpane" data-p="stats"><div class="tiles" id="tiles"></div></div><div class="tabpane" data-p="analysis"><div id="side"></div></div><div class="tabpane" data-p="news"><div id="cn"></div></div></div></div>`;
  let openTab = () => {};
  let last = null, myAlarms = [];
  const chart = NChart.create($("#chart"), {symbol: sym, scale: conv(sym), fit: true, onAlarm: p => { openTab("alarms"); alarmBox(p); }}); orderBookPanel($("#obhost"), sym);
  let alarmShown = false; openTab = tabify($("#ctab"), "coin", t => { if (t == "alarms" && !alarmShown) { alarmShown = true; alarmBox(); } });
  const coinLines = d => { const out = []; (d.positions || []).forEach(p => out.push({price: p.entry_price, color: "#1a8fd8", label: "buy"}, {price: p.stop_price, color: "#ef4a5b", label: "stop"}, {price: p.target_price, color: "#22b573", label: "target"}));
    myAlarms.forEach(a => out.push({price: a.price, color: "#f5a623", label: "🔔 " + (a.direction == "above" ? "rises to" : "falls to")})); return out; };
  async function refreshAlarms() { try { myAlarms = (await api("/api/alarms?symbol=" + encodeURIComponent(sym))).active; } catch (e) { myAlarms = []; } if (last) chart.setLines(coinLines(last)); }
  async function alarmBox(prefill) {
    await refreshAlarms(); const k = conv(sym), cur = last && last.market ? last.market.price : null, unit = fx.mode == "INR" || sym.endsWith("INR") ? "₹" : "", v0 = prefill != null ? prefill * k : cur ? cur * k : "";
    const host = $("#alarmhost");
    host.innerHTML = `<div class="card alarmcard"><h2>🔔 Price alarm for ${esc(sym)}</h2>
      <div class="muted">You get an alert when the price reaches or crosses your price, going up or going down. Price now: <b>${cur ? pxs(sym, cur) : "–"}</b></div>
      <div class="row" style="margin:8px 0"><input id="alp" inputmode="decimal" placeholder="Alarm price ${unit}" value="${v0 ? Number(Number(v0).toPrecision(7)) : ""}"><select id="ald"><option value="auto">Auto: alert when price gets there</option><option value="above">Alert when it rises to it</option><option value="below">Alert when it falls to it</option></select></div>
      <div class="row"><input id="aln" placeholder="Note (optional)" maxlength="60" style="flex:1"><button id="als">Set alarm</button></div><div id="allist" style="margin-top:10px"></div></div>`;
    const list = () => { $("#allist").innerHTML = myAlarms.map(a => `<div class="alrow"><span>${a.direction == "above" ? "▲ rises to" : "▼ falls to"} <b>${pxs(sym, a.price)}</b>${a.note ? ` <span class="muted">· ${esc(a.note)}</span>` : ""}</span><button class="ghost" data-del="${a.id}">✕</button></div>`).join("") || "<div class='muted'>No active alarms on this coin.</div>";
      $("#allist").querySelectorAll("[data-del]").forEach(b => b.onclick = async () => { await api("/api/alarms/delete", {id: b.dataset.del}); await refreshAlarms(); list(); }); };
    list(); 
    $("#als").onclick = async () => { const v = parseFloat(String($("#alp").value).replace(/,/g, "")); if (!(v > 0)) return toast("Enter a price", "Type the price you want the alarm at.");
      try { const r = await api("/api/alarms/add", {symbol: sym, price: v / k, direction: $("#ald").value, note: $("#aln").value}); toast("Alarm set", (r.direction == "above" ? "You will be alerted when " : "You will be alerted when ") + sym + (r.direction == "above" ? " rises to " : " falls to ") + pxs(sym, r.price)); await refreshAlarms(); list(); }
      catch (e) { toast("Could not set the alarm", e.message); } };
  }
  refreshAlarms();
  async function draw() {
    const d = await api("/api/coin?symbol=" + encodeURIComponent(sym)); last = d; const m = d.market, s = d.score;
    const closes = (d.candles || []).slice(-60).map(c => c[4] * conv(sym)), chg = m ? m.change_24h : null;
    const chips = s ? [["Trend", s.trend, s.trend == "UP" ? "up" : s.trend == "DOWN" ? "down" : ""], ["RSI", Math.round(s.rsi), s.rsi > 70 ? "down" : s.rsi < 30 ? "up" : ""], ["Volume", num(s.vol_ratio, 1) + "×", s.vol_ratio > 1.5 ? "up" : ""],
      ["Book", s.ob_ratio == null ? "–" : Math.round(s.ob_ratio * 100) + "% buy", s.ob_ratio == null ? "" : s.ob_ratio > .55 ? "up" : s.ob_ratio < .45 ? "down" : ""], ["1h", s.ret_1h == null ? "–" : pct(s.ret_1h, 1), cls(s.ret_1h)]] : [];
    $("#ch").innerHTML = `<div class="card hero"><div class="heroTop"><div class="heroL">${avatar(sym, 44)}<div><div class="hname">${esc(sym)}</div><div class="hprice">${m ? pxs(sym, m.price) : "–"} <span class="${cls(chg)}">${m ? pct(chg, 2) : ""}</span></div></div></div>
      <div class="heroM">${spark(closes, 110, 34)}</div>${ring(s ? s.score : null)}
      <div class="heroB"><button class="hbtn" id="alb" title="Price alarm">🔔</button><button class="hbtn" id="wb" title="${d.watching ? "Stop watching" : "Watch this coin"}">${d.watching ? "★" : "☆"}</button><button class="hbtn" id="bb" title="Ask the Brain">🧠</button></div></div>
      <div class="herochips">${chips.map(([k, v, c]) => `<span class="hc"><i>${k}</i><b class="${c}">${v}</b></span>`).join("") || '<span class="muted">No scan yet for this coin.</span>'}</div></div>`;
    $("#alb").onclick = () => { openTab("alarms"); alarmBox(); }; $("#wb").onclick = async () => { await api("/api/watch", {symbol: sym, on: !d.watching}); draw(); };
    $("#bb").onclick = async () => { $("#bb").textContent = "…"; try { const r = await api("/api/brain/opinion", {symbol: sym}); toast("Brain says " + r.opinion, r.text); } catch (e) { toast("Brain", e.message); } draw(); };
    $("#lc").innerHTML = d.live_chart ? `<div class="note">${esc(d.candle_note || "Chart built from live prices (no exchange candles exist for this coin).")}</div>` : "";
    chart.setScale(conv(sym)); chart.setLive(m && m.price); chart.setLines(coinLines(d));
    const atrs = ((d.ind || {}).atr || []).filter(x => x != null), atr = atrs.length ? atrs[atrs.length - 1] : null, spr = m && m.ask > 0 && m.bid > 0 ? (m.ask - m.bid) / m.ask * 100 : null;
    $("#tiles").innerHTML = [["24h volume", m ? vols(sym, m.volume_quote) : "–", ""], ["Spread", spr == null ? "–" : spr.toFixed(2) + "%", spr > 1 ? "warn" : ""],
      ["RSI 14", s ? Math.round(s.rsi) : "–", s && (s.rsi > 70 ? "down" : s.rsi < 30 ? "up" : "")], ["Candle size (ATR)", atr && m ? (atr / m.price * 100).toFixed(2) + "%" : "–", ""],
      ["Trend", s ? s.trend : "–", s && (s.trend == "UP" ? "up" : s.trend == "DOWN" ? "down" : "")], ["Buyers in book", s && s.ob_ratio != null ? Math.round(s.ob_ratio * 100) + "%" : "–", s && s.ob_ratio != null ? (s.ob_ratio > .55 ? "up" : s.ob_ratio < .45 ? "down" : "") : ""]]
      .map(([t, v, c]) => `<div class="tile"><span>${t}</span><b class="${c}">${v}</b></div>`).join("");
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
  await draw(); setTimer(draw, 5000);
}

async function pagePositions() {
  let filter = "all", rows = [];
  $("#view").innerHTML = `<h1>Portfolio</h1><div class="sub">Enter what you bought. NAXIS keeps the history and shows your profit or loss after fees, GST and TDS (before 30% tax). Amounts follow the ₹ / $ button. NAXIS never places orders.</div>
  <div class="tiles" id="psum"></div>
  <div class="grid two"><div class="card"><h2>Profit and loss history</h2><canvas id="pcv" class="pcv"></canvas><div class="muted" id="pnote"></div></div><div class="card"><h2>By asset</h2><div class="assets" id="passets"></div></div></div>
  <div class="card" style="margin-top:14px"><div class="row" style="justify-content:space-between"><h2>Add what you bought</h2><button class="ghost" id="ptog">＋ Add</button></div>
    <div id="pform" hidden><div class="row"><input id="a1" placeholder="Coin e.g. SOLUSDT" size="14"><input id="a2" inputmode="decimal" placeholder="Buy price (coin's own currency)" size="14"><input id="a3" inputmode="decimal" placeholder="Quantity" size="10"></div>
    <div class="row" style="margin-top:8px"><label class="muted">Bought on <input id="a6" type="datetime-local"></label><input id="a4" inputmode="decimal" placeholder="Stop (optional)" size="10"><input id="a5" inputmode="decimal" placeholder="Target (optional)" size="10"></div>
    <div class="row" style="margin-top:8px"><input id="a7" placeholder="Note (optional)" maxlength="80" style="flex:1"><button id="ab">Save</button></div></div></div>
  <div class="card" style="margin-top:14px"><div class="row" style="justify-content:space-between"><h2>History</h2><div class="row" id="pfil"><button class="chip on" data-f="all">All</button><button class="chip" data-f="open">Open</button><button class="chip" data-f="closed">Closed</button></div></div>
  <div class="tablewrap"><table><thead><tr><th>Coin</th><th>Status</th><th>Bought</th><th>Now / sold</th><th>Qty</th><th>Profit / loss</th><th>Bought on</th><th>Held</th><th></th></tr></thead><tbody id="pt"></tbody></table></div></div>`;
  $("#ptog").onclick = () => { $("#pform").hidden = !$("#pform").hidden; };
  $("#ab").onclick = async () => { try { await api("/api/positions/add", {symbol: $("#a1").value, price: $("#a2").value, qty: $("#a3").value, stop: $("#a4").value, target: $("#a5").value, bought: $("#a6").value, note: $("#a7").value}); toast("Saved", "Added to your portfolio."); ["a1", "a2", "a3", "a4", "a5", "a6", "a7"].forEach(i => $("#" + i).value = ""); $("#pform").hidden = true; draw(); } catch (e) { toast("Could not save", e.message); } };
  $("#pfil").querySelectorAll("button").forEach(b => b.onclick = () => { filter = b.dataset.f; $("#pfil").querySelectorAll("button").forEach(x => x.classList.toggle("on", x == b)); table(); });
  function curve(pts) {
    const cv = $("#pcv"), k = cv.getBoundingClientRect().width / (cv.clientWidth || 1) || 1, dpr = (window.devicePixelRatio || 1) * k, W = cv.clientWidth, H = cv.clientHeight; cv.width = W * dpr; cv.height = H * dpr;
    const c = cv.getContext("2d"); c.setTransform(dpr, 0, 0, dpr, 0, 0); c.clearRect(0, 0, W, H); c.font = "11px system-ui,sans-serif";
    const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
    if (pts.length < 2) { c.fillStyle = css("--chart-txt"); c.fillText("Close a position to start your profit and loss history.", 12, 24); return; }
    const vs = pts.map(p => p[1]), lo = Math.min(0, ...vs), hi = Math.max(0, ...vs), pad = (hi - lo) * .1 || 1, y = v => H - 18 - (v - lo + pad) / (hi - lo + 2 * pad) * (H - 30), x = i => 8 + i / (pts.length - 1) * (W - 70);
    c.strokeStyle = css("--chart-grid"); c.beginPath(); c.moveTo(0, y(0)); c.lineTo(W - 60, y(0)); c.stroke();
    const up = vs[vs.length - 1] >= 0, col = up ? css("--up") : css("--down");
    c.beginPath(); pts.forEach((p, i) => i ? c.lineTo(x(i), y(p[1])) : c.moveTo(x(i), y(p[1]))); c.strokeStyle = col; c.lineWidth = 2; c.stroke();
    c.lineTo(x(pts.length - 1), y(0)); c.lineTo(x(0), y(0)); c.closePath(); c.fillStyle = col + "22"; c.fill();
    c.fillStyle = css("--chart-txt"); c.fillText(money(vs[vs.length - 1]), W - 58, y(vs[vs.length - 1]) + 4); c.fillText(new Date(pts[0][0] * 1000).toLocaleDateString([], {day: "numeric", month: "short"}), 8, H - 3); c.fillText(new Date(pts[pts.length - 1][0] * 1000).toLocaleDateString([], {day: "numeric", month: "short"}), W - 118, H - 3);
  }
  function summary() {
    let inv = 0, val = 0, unreal = 0, real = 0, wins = 0, nc = 0; const by = {};
    rows.forEach(p => { const a = by[p.symbol] = by[p.symbol] || {n: 0, oq: 0, oc: 0, up: 0, rl: 0, w: 0, c: 0}; a.n++;
      if (p.status == "open") { inv += dv(p.symbol, p.entry_price * p.qty); val += dv(p.symbol, p.price * p.qty); unreal += dv(p.symbol, p.pnl); a.oq += p.qty; a.oc += p.entry_price * p.qty; a.up += p.pnl; }
      else { real += dv(p.symbol, p.pnl); nc++; a.c++; a.rl += p.pnl; if (p.pnl > 0) { wins++; a.w++; } } });
    $("#psum").innerHTML = [["Invested (open)", money(inv), ""], ["Value now", money(val), ""], ["Open profit / loss", money(unreal), cls(unreal)], ["Realized (closed)", money(real), cls(real)], ["Total profit / loss", money(real + unreal), cls(real + unreal)], ["Win rate (closed)", nc ? Math.round(wins / nc * 100) + "% of " + nc : "–", ""]].map(([t, v, c]) => `<div class="tile"><span>${t}</span><b class="${c}">${v}</b></div>`).join("");
    const closed = rows.filter(p => p.status == "closed").sort((x, y) => x.closed_ts - y.closed_ts); let cum = 0; const pts = closed.map(p => { cum += dv(p.symbol, p.pnl); return [p.closed_ts, cum]; });
    if (pts.length) pts.unshift([closed[0].opened_ts, 0]); curve(pts);
    $("#pnote").textContent = nc ? "Cumulative profit and loss of your closed positions, in " + (fx.mode == "INR" ? "rupees" : "dollars (USDT)") + "." : "";
    $("#passets").innerHTML = Object.entries(by).sort((x, y) => (y[1].oc + y[1].rl) - (x[1].oc + x[1].rl)).map(([sym, a]) => `<a class="asset" href="#/coin/${sym}">${avatar(sym, 30)}<div><b>${esc(sym)}</b><div class="muted">${a.n} trade${a.n > 1 ? "s" : ""}${a.oq ? " · holding " + num(a.oq, 6) + " at avg " + pxs(sym, a.oc / a.oq) : ""}</div></div><div class="aR"><span class="${cls(a.up)}">${a.oq ? money(dv(sym, a.up)) : "–"}</span><small class="muted">open</small><span class="${cls(a.rl)}">${a.c ? money(dv(sym, a.rl)) : "–"}</span><small class="muted">${a.c ? "closed" + (a.c ? ", " + Math.round(a.w / a.c * 100) + "% won" : "") : "closed"}</small></div></a>`).join("") || "<div class='muted'>No positions yet. Add what you bought above.</div>";
  }
  function table() {
    const r = rows.filter(p => filter == "all" || p.status == filter);
    $("#pt").innerHTML = r.map(p => `<tr><td><a href="#/coin/${p.symbol}">${esc(p.symbol)}</a>${p.note ? `<div class="muted">${esc(p.note)}</div>` : ""}</td><td>${p.status}${p.level && p.status == "open" ? ' <span class="tag">' + p.level + "</span>" : ""}</td><td>${pxs(p.symbol, p.entry_price)}</td><td>${pxs(p.symbol, p.price)}</td><td>${num(p.qty, 6)}</td>
      <td class="${cls(p.pnl)}">${money(dv(p.symbol, p.pnl))}<div>${pct(p.pnl_pct, 2)}</div></td><td>${dstr(p.opened_ts)}${p.closed_ts ? `<div class="muted">sold ${dstr(p.closed_ts)}</div>` : ""}</td><td>${dur((p.closed_ts || Date.now() / 1000) - p.opened_ts)}</td>
      <td class="nowrap" data-row="${p.id}">${p.status == "open" ? `<button class="ghost" data-sell="${p.id}" data-px="${p.price}">Sell</button> ` : ""}<button class="ghost" data-del="${p.id}">🗑</button></td></tr>`).join("") || "<tr><td colspan=9 class='muted'>Nothing here yet.</td></tr>";
    $("#pt").querySelectorAll("[data-sell]").forEach(b => b.onclick = () => { const cell = b.parentElement; cell.innerHTML = `<input class="sellin" inputmode="decimal" value="${Number(b.dataset.px)}" size="9"><button data-ok>OK</button><button class="ghost" data-no>✕</button>`;
      cell.querySelector("[data-no]").onclick = () => table();
      cell.querySelector("[data-ok]").onclick = async () => { try { const r2 = await api("/api/positions/close", {id: b.dataset.sell, price: cell.querySelector("input").value}); toast("Closed", "Result " + money(dv(rows.find(x => x.id == b.dataset.sell).symbol, r2.pnl)) + " (" + pct(r2.pct, 2) + ")"); draw(); } catch (e) { toast("Could not close", e.message); } }; });
    $("#pt").querySelectorAll("[data-del]").forEach(b => b.onclick = async () => { if (b.dataset.arm) { await api("/api/positions/delete", {id: b.dataset.del}); draw(); } else { b.dataset.arm = 1; b.textContent = "Sure?"; setTimeout(() => { if (b.isConnected) { delete b.dataset.arm; b.textContent = "🗑"; } }, 3000); } });
  }
  async function draw() { rows = (await api("/api/positions")).rows; summary(); if (!document.querySelector(".sellin")) table(); }
  await draw(); setTimer(draw, 6000);
}

async function pagePredictions() {
  $("#view").innerHTML = `<h1>Predictions</h1><div class="sub">Every prediction is saved, then judged against what really happened. Judging takes up to 60 minutes.</div><div class="grid" id="ac"></div><div class="card" style="margin-top:14px"><h2>Calibration of the model (does 20% really mean 20%?)</h2><div id="cal"></div></div><div class="card" style="margin-top:14px"><h2>Recent predictions</h2><div class="tablewrap"><table><thead><tr><th>Time</th><th>Coin</th><th>Source</th><th>UP</th><th>DOWN</th><th>Neither</th><th>Said</th><th>Happened</th></tr></thead><tbody id="pr"></tbody></table></div></div>`;
  async function draw() {
    const a = await api("/api/accuracy");
    const card = (t, r) => `<div class="card"><h2>${t}</h2><div class="big">${r.n}</div><div class="muted">judged · ${r.pending} waiting<br>exact-label accuracy ${r.accuracy == null ? "–" : Math.round(r.accuracy * 100) + "%"}<br>strong UP signals ${r.up_signals}, right ${r.up_precision == null ? "–" : Math.round(r.up_precision * 100) + "%"}<br>avg net result per UP signal ${r.ev_net == null ? "–" : pct(r.ev_net * 100)}</div></div>`;
    $("#ac").innerHTML = card("Model", a.model) + card("Flow: model + order book + momentum", a.flow) + card("Baseline (no skill)", a.baseline) + card("Brain opinions", a.brain);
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
  <div class="card" style="margin-bottom:14px"><div class="row"><button id="bf">1. Download history</button><button id="tr">2. Train and compare models</button><button class="ghost" id="rb">Roll back to previous model</button><span id="ts" class="muted"></span></div>
  <div class="muted" style="margin-top:8px">First press <b>Download history</b> (about a minute, once), then <b>Train</b>. Predictions need this; alerts, charts, order book, heatmap and alarms do not. Uses real saved history only. The newest 30% of the data is kept unseen for testing. Takes several minutes on an old PC.</div></div>
  <div class="card" style="margin-bottom:14px"><h2>Models</h2><div class="tablewrap"><table><thead><tr><th>#</th><th>Name</th><th>Status</th><th>Log-loss</th><th>Baseline</th><th>Test rows</th><th>Alert level</th><th></th></tr></thead><tbody id="ml"></tbody></table></div></div>
  <div class="card"><h2>Experiments</h2><div id="ex"></div></div>`;
  $("#bf").onclick = async () => { try { const r = await api("/api/learning/backfill", {n: 30}); toast("History download", r.started ? "Started. Watch the progress on this page." : r.reason); draw(); } catch (e) { toast("History download", e.message); } };
  $("#tr").onclick = async () => { const r = await api("/api/learning/train", {}); toast("Training", r.started ? "Started. This page updates when it finishes." : r.reason); draw(); };
  $("#rb").onclick = async () => { const t = prompt("Type ROLLBACK to go back to the previously approved model"); if (!t) return; try { await api("/api/learning/rollback", {confirm: t}); draw(); } catch (e) { toast("Rollback", e.message); } };
  async function draw() {
    const l = await api("/api/learning"); const t = l.train || {};
    const bfs = l.backfill || {}; $("#ts").textContent = bfs.running ? "Downloading history... " + bfs.done + " of " + (bfs.total || "?") + " coins" : bfs.error ? "History download failed: " + bfs.error : (bfs.finished && !t.running && !t.finished) ? "History downloaded for " + bfs.saved + " coins. Now press Train." : t.running ? "Training is running..." : t.error ? "Last training failed: " + t.error : t.finished ? "Last training finished " + ago(t.finished) : "";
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
  async function draw() { const r = (await api("/api/alerts")).rows; $("#al").innerHTML = r.map(a => `<div style="padding:8px 0;border-bottom:1px solid var(--line);opacity:${a.acked ? .55 : 1}"><b class="${a.level == "critical" || a.level == "high" ? "down" : a.level == "medium" ? "warn" : ""}">${esc(a.title)}</b> <span class="muted">${ago(a.ts)} · ${a.kind}</span><div class="muted">${esc(atext(a))}</div></div>`).join("") || "<span class='muted'>No alerts yet.</span>"; }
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

const RULE_LABEL = {spike: "1-min spike", m5: "5-min", m10: "10-min", m15: "15-min", climb: "Gradual climb"};
async function pageMomentum() {
  $("#view").innerHTML = `<h1>Momentum alerts</h1><div id="mutebar"></div><div class="sub">You get a phone alert when a coin rises fast, using your bot's rules. Each alert is saved and judged later (did it reach +4% before -2% within 60 minutes?), so you can see which rule really works.</div><div class="grid"><div class="card" id="mset"></div><div class="card"><h2>Which rule works?</h2><div id="mst"></div></div></div><div class="card" style="margin-top:14px"><h2>Recent momentum alerts</h2><div class="tablewrap" id="mrc"></div></div>`;
  const F = [["spike_1m", "Fast spike in 1 min (%)"], ["gain_5m", "Gain in 5 min (%)"], ["gain_10m", "Gain in 10 min (%)"], ["gain_15m", "Gain in 15 min (%)"], ["climb_step", "Gradual climb: each 5-min step (%)"], ["cooldown_min", "Cooldown per coin and rule (minutes, 0 = none)"], ["min_volume_usdt", "HIDE coins under this daily volume ($, 0 = off)"], ["max_spread_pct", "HIDE wide-spread or stale coins above (%, 0 = off)"], ["risk_volume_usdt", "Risk warning: daily volume under ($)"], ["risk_spread_pct", "Risk warning: spread above (%)"]];
  let built = false;
  async function draw() {
    const d = await api("/api/momentum"), s = d.settings;
    $("#mutebar").innerHTML = s.notify ? `<div class="card mutecard"><div><b>🔔 Notifications are ON</b><div class="muted">Momentum pop-ups and phone alerts.</div></div><button class="ghost" id="mm">🔕 Mute</button></div>` :
      `<div class="card mutecard muted-on"><div><b>🔕 Momentum notifications are MUTED</b><div class="muted">No pop-ups, no phone notifications. Alerts are still saved and judged below.</div></div><button id="mm">🔔 Turn on</button></div>`;
    $("#mm").onclick = () => muteMomentum(!!s.notify);
    if (!built) {
      built = true;
      $("#mset").innerHTML = `<h2>Your rules</h2><label class="row" style="margin-bottom:8px"><input type="checkbox" id="m_on" ${s.on ? "checked" : ""}> Momentum alerts on</label><label class="row" style="margin-bottom:8px"><input type="checkbox" id="m_risk_on" ${s.risk_on ? "checked" : ""}> ⚠️ Special RISK WARNING on alerts for risky-looking coins</label>` +
        F.map(([k, l]) => `<div class="row" style="justify-content:space-between;margin-bottom:6px"><span>${l}</span><input id="m_${k}" value="${s[k]}" size="8" inputmode="decimal"></div>`).join("") +
        `<label class="row" style="margin:8px 0"><input type="checkbox" id="m_inr" ${s.inr ? "checked" : ""}> Also alert on INR pairs (duplicates the USDT ones)</label><button id="m_save">Save rules</button>
        <div class="muted" style="margin-top:8px">Buying after a jump needs about another +${num(d.breakeven, 1)}% just to cover fees and TDS. Cooldown and hiding are OFF, so a coin that keeps rising alerts on every check (set a cooldown if it gets noisy). Coins that look risky (low volume, wide spread, old price, one-trade jump) are NOT hidden: their alert starts with ⚠️ RISKY and lists the reasons.</div>`;
      $("#m_save").onclick = async () => {
        const b = {on: $("#m_on").checked ? 1 : 0, inr: $("#m_inr").checked ? 1 : 0, risk_on: $("#m_risk_on").checked ? 1 : 0}; F.forEach(([k]) => b[k] = $("#m_" + k).value);
        try { await api("/api/momentum/settings", b); toast("Saved", "Your momentum rules are active."); } catch (e) { toast("Could not save", e.message); }
      };
    }
    $("#mst").innerHTML = `<table><thead><tr><th>Rule</th><th>Judged</th><th>Reached +4%</th><th>Win rate</th><th>Avg net</th></tr></thead><tbody>${d.stats.map(r => `<tr><td>${esc(r.name)}${r.pending ? ` <span class="muted">(${r.pending} waiting)</span>` : ""}</td><td>${r.judged}</td><td>${r.up}</td><td>${r.win_rate == null ? "–" : Math.round(r.win_rate * 100) + "%"}</td><td class="${cls(r.avg_net)}">${r.avg_net == null ? "–" : pct(r.avg_net * 100, 2)}</td></tr>`).join("")}</tbody></table><div class="muted" style="margin-top:8px">Avg net is after fees, GST and TDS (before tax). You need about 70% wins to come out ahead. Judge a rule only after 30 or more results.</div>`;
    const rs = d.risk_stats, line = (n, x) => `${n}: ${x.judged} judged, ${x.win_rate == null ? "–" : Math.round(x.win_rate * 100) + "% reached +4% first"}`;
    $("#mst").insertAdjacentHTML("beforeend", `<div style="margin-top:8px"><b>Risky vs normal alerts</b><div class="muted">${line("⚠️ Risky", rs.risky)}<br>${line("Normal", rs.normal)}</div></div>`);
    $("#mrc").innerHTML = `<table><thead><tr><th>Coin</th><th>Rule</th><th>Move</th><th>Price</th><th>When</th><th>Result</th></tr></thead><tbody>${d.recent.map(r => `<tr class="click" onclick="location.hash='#/coin/${esc(r.symbol)}'"><td>${coinCell(r.symbol)}${r.risky ? ` <span class="tag warn" title="${esc(r.risk_note || "")}">⚠️ risky</span>` : ""}</td><td>${esc(RULE_LABEL[r.rule] || r.rule)}</td><td class="up">+${num(r.gain, 1)}%</td><td>${pxs(r.symbol, r.entry_price)}</td><td>${ago(r.ts)}</td><td class="${r.outcome == "UP" ? "up" : r.outcome == "DOWN" ? "down" : "muted"}">${r.outcome || "waiting"}</td></tr>`).join("") || "<tr><td colspan=6 class='muted'>No momentum alerts yet. They appear when a coin matches your rules.</td></tr>"}</tbody></table>`;
  }
  await draw(); setTimer(draw, 10000);
}

async function pageHeatmap() {
  let S = {scope: "USDT", top: 100, dir: "desc", basis: "24h"}; try { S = Object.assign(S, JSON.parse(localStorage.getItem("naxis_heat") || "{}")); } catch (e) { /* defaults */ }
  $("#view").innerHTML = `<h1>Heatmap</h1><div class="sub">Every coin as a coloured tile, sorted by price change. Green = rising, red = falling, deeper colour = bigger move. Tap a tile to open the coin.</div>
    <div class="card fitgrow tcard"><div class="heatctl"><select id="hs"><option value="USDT">USDT coins</option><option value="INR">INR coins</option><option value="ALL">All coins</option></select>
    <select id="ht"><option value="30">Top 30 by volume</option><option value="60">Top 60</option><option value="100">Top 100</option><option value="200">Top 200</option><option value="0">All coins</option></select>
    <select id="hd"><option value="desc">Biggest gain first ↓</option><option value="asc">Biggest loss first ↑</option></select>
    <select id="hb"><option value="24h">24-hour change</option><option value="20m">Last 20 minutes</option></select></div>
    <div id="hsum" class="heatsum"></div><div class="heat big2" id="hm"></div></div>`;
  $("#hs").value = S.scope; $("#ht").value = String(S.top); $("#hd").value = S.dir; $("#hb").value = S.basis;
  const save = () => { S = {scope: $("#hs").value, top: +$("#ht").value, dir: $("#hd").value, basis: $("#hb").value}; try { localStorage.setItem("naxis_heat", JSON.stringify(S)); } catch (e) { /* blocked */ } draw(); };
  ["#hs", "#ht", "#hd", "#hb"].forEach(q => $(q).onchange = save);
  async function draw() {
    const d = await api("/api/market"), rate = fx.rate || 90;
    let rows = d.rows.filter(r => r.price > 0 && (S.scope == "ALL" || r.symbol.endsWith(S.scope)));
    rows.sort((a, b) => (b.volume_quote / (b.symbol.endsWith("INR") ? rate : 1)) - (a.volume_quote / (a.symbol.endsWith("INR") ? rate : 1)));
    if (S.top) rows = rows.slice(0, S.top);
    const chg = r => S.basis == "24h" ? r.change_24h : (r.spark && r.spark.length > 2 ? (r.spark[r.spark.length - 1] / r.spark[0] - 1) * 100 : null);
    const withC = rows.map(r => [r, chg(r)]).filter(x => x[1] != null && !isNaN(x[1])); withC.sort((a, b) => S.dir == "desc" ? b[1] - a[1] : a[1] - b[1]);
    const up = withC.filter(x => x[1] > 0).length, dn = withC.filter(x => x[1] < 0).length, avg = withC.length ? withC.reduce((t, x) => t + x[1], 0) / withC.length : 0;
    $("#hsum").innerHTML = `<span class="up">${up} rising</span> · <span class="down">${dn} falling</span> · average <b class="${cls(avg)}">${pct(avg, 2)}</b>` + (withC.length ? ` · best <b class="up">${esc(withC.slice().sort((a, b) => b[1] - a[1])[0][0].symbol)} ${pct(Math.max(...withC.map(x => x[1])), 1)}</b> · worst <b class="down">${esc(withC.slice().sort((a, b) => a[1] - b[1])[0][0].symbol)} ${pct(Math.min(...withC.map(x => x[1])), 1)}</b>` : "") + (S.basis == "20m" ? `<div class="muted">The 20-minute view uses prices NAXIS watched since it started, so it fills in during the first 20 minutes.</div>` : "");
    $("#hm").innerHTML = withC.map(([r, c]) => `<a class="ht2" href="#/coin/${r.symbol}" style="background:${heatColor(c)}"><b>${esc(r.symbol.replace(/(USDT|INR)$/, ""))}</b><span class="${cls(c)}">${pct(c, c > -10 && c < 10 ? 2 : 1)}</span><small>${pxs(r.symbol, r.price)}</small></a>`).join("") || "<div class='muted'>Waiting for market data...</div>";
  }
  await draw(); setTimer(draw, 10000);
}

async function pageAlarms() {
  $("#view").innerHTML = `<h1>Price alarms</h1><div class="sub">Pick a coin and a price. NAXIS alerts you (pop-up and phone notification) when the price reaches or crosses it, going up or going down. You can also set one from a coin's page or by tapping 🔔 on its chart.</div>
    <div class="card"><h2>New alarm</h2><div class="row"><input id="as" placeholder="Coin, e.g. SOLUSDT" size="14"><input id="ap" inputmode="decimal" placeholder="Price" size="10"><select id="ad"><option value="auto">Auto</option><option value="above">Rises to</option><option value="below">Falls to</option></select></div>
    <div class="row" style="margin-top:8px"><input id="an" placeholder="Note (optional)" maxlength="60" style="flex:1"><button id="ab2">Set alarm</button></div><div class="muted" id="ahint" style="margin-top:6px"></div></div>
    <div class="grid two" style="margin-top:14px"><div class="card"><h2>Active alarms</h2><div id="aa"></div></div><div class="card"><div class="row" style="justify-content:space-between"><h2>Alarm history</h2><button class="ghost" id="aclr">Clear history</button></div><div class="muted" id="asum"></div><div id="at"></div></div></div>`;
  const unit = () => { const sy = $("#as").value.trim().toUpperCase(); $("#ahint").textContent = sy ? "Price in " + (sy.endsWith("INR") || fx.mode == "INR" ? "rupees (₹)" : "USDT") + "." : "Price is in " + (fx.mode == "INR" ? "rupees (₹) for USDT coins" : "the coin's own currency (USDT or INR)") + "."; };
  $("#as").oninput = unit; unit();
  $("#ab2").onclick = async () => { const sy = $("#as").value.trim().toUpperCase(), v = parseFloat(String($("#ap").value).replace(/,/g, "")); if (!sy || !(v > 0)) return toast("Fill in the coin and the price", "");
    try { await api("/api/alarms/add", {symbol: sy, price: v / conv(sy), direction: $("#ad").value, note: $("#an").value}); toast("Alarm set", sy); $("#ap").value = ""; draw(); } catch (e) { toast("Could not set the alarm", e.message); } };
  async function draw() {
    const d = await api("/api/alarms");
    $("#aa").innerHTML = d.active.map(a => `<div class="alrow"><span><a href="#/coin/${a.symbol}"><b>${esc(a.symbol)}</b></a> ${a.direction == "above" ? "▲ rises to" : "▼ falls to"} <b>${pxs(a.symbol, a.price)}</b><div class="muted">set ${ago(a.created_ts)} at ${pxs(a.symbol, a.base_price)}${a.note ? " · " + esc(a.note) : ""}</div></span><button class="ghost" data-del="${a.id}">✕</button></div>`).join("") || "<div class='muted'>No active alarms.</div>";
    $("#aa").querySelectorAll("[data-del]").forEach(b => b.onclick = async () => { await api("/api/alarms/delete", {id: b.dataset.del}); draw(); });
    const hit = d.history.filter(a => a.status == "triggered").length; $("#asum").textContent = d.history.length ? hit + " hit · " + (d.history.length - hit) + " cancelled" : "";
    $("#at").innerHTML = d.history.map(a => a.status == "triggered" ? `<div class="alrow"><span>✅ <a href="#/coin/${a.symbol}"><b>${esc(a.symbol)}</b></a> ${a.direction == "above" ? "rose to" : "fell to"} <b>${pxs(a.symbol, a.price)}</b><div class="muted">hit ${ago(a.triggered_ts)} at ${pxs(a.symbol, a.triggered_price)} · set ${dstr(a.created_ts)}</div></span><button class="ghost" data-del="${a.id}">✕</button></div>` :
      `<div class="alrow"><span>⛔ <a href="#/coin/${a.symbol}"><b>${esc(a.symbol)}</b></a> ${a.direction == "above" ? "rise to" : "fall to"} <b>${pxs(a.symbol, a.price)}</b><div class="muted">cancelled ${ago(a.triggered_ts)} · set ${dstr(a.created_ts)}</div></span><button class="ghost" data-del="${a.id}">✕</button></div>`).join("") || "<div class='muted'>No history yet.</div>";
    $("#aclr").onclick = async () => { await api("/api/alarms/clear", {}); draw(); };
    $("#at").querySelectorAll("[data-del]").forEach(b => b.onclick = async () => { await api("/api/alarms/delete", {id: b.dataset.del}); draw(); });
  }
  await draw(); setTimer(draw, 8000);
}

// ------------------------------------------------------------------ router and alerts
const pages = {home: pageHome, market: pageMarket, positions: pagePositions, heatmap: pageHeatmap, alarms: pageAlarms, momentum: pageMomentum, predictions: pagePredictions, news: pageNews, learning: pageLearning, alerts: pageAlerts, settings: pageSettings};
async function route() {
  if (timer) clearInterval(timer);
  if (window.__obTimer) clearInterval(window.__obTimer);
  const parts = (location.hash || "#/home").slice(2).split("/"), name = parts[0] || "home";
  $("#view").className = ["home", "coin", "market", "heatmap"].includes(name) ? "fit" : "";
  document.querySelectorAll("nav a[data-r], .sheet a[data-r]").forEach(a => a.classList.toggle("on", a.dataset.r == name || (name == "coin" && a.dataset.r == "market")));
  const inMore = ["positions", "alarms", "predictions", "news", "learning", "alerts", "settings"].includes(name); const bm = $("#bm"); if (bm) bm.classList.toggle("on", inMore);
  try { name == "coin" ? await pageCoin(decodeURIComponent(parts[1] || "")) : await (pages[name] || pageHome)(); }
  catch (e) { $("#view").innerHTML = "<div class='note'>Could not load this page: " + esc(e.message) + "</div>"; }
}
async function poll() {
  try {
    const [a, h] = await Promise.all([api("/api/alerts?unacked=1"), api("/api/health")]);
    $("#bell").textContent = "🔔 " + a.rows.length; $("#bell").className = "pill" + (a.rows.length ? " hot" : "");
    const age = h.data_age_sec; $("#live").textContent = age == null ? "waiting for data" : age < 60 ? "LIVE · " + age + "s" : "STALE · " + Math.round(age / 60) + "m old"; $("#live").className = "pill " + (age != null && age < 60 ? "ok" : "bad");
    $("#foot").innerHTML = (h.counts.market_latest) + " coins<br>" + h.counts.candles + " candles<br>" + (h.memory_mb || "?") + " MB RAM";
    const fresh = a.rows.slice().reverse().filter(x => !seen.has(x.id)); fresh.forEach(x => seen.add(x.id));
    if (!firstAlerts && fresh.length) {
      const show = fresh.length > 2 ? fresh.slice(-1) : fresh;                  // many at once: one summary instead of a wall of cards
      if (fresh.length > 2) toast(fresh.length + " new alerts", "Latest: " + fresh[fresh.length - 1].title + ". Open the Alerts page to see them all.", "medium", fresh.every(x => x.kind == "momentum") ? "momentum" : "");
      else show.forEach(x => toast(x.title, atext(x), x.level, x.kind));
      beep();
      if (window.Notification && Notification.permission == "granted") new Notification(fresh[fresh.length - 1].title, {body: fresh.length > 1 ? fresh.length + " new alerts" : atext(fresh[0])});
    }
    firstAlerts = false;
  } catch (e) { $("#live").textContent = "offline"; $("#live").className = "pill bad"; }
}
$("#q").onkeydown = async e => {
  if (e.key != "Enter") return;
  const v = e.target.value.trim().toUpperCase(); if (!v) return;
  try {
    const all = (await api("/api/market")).rows.map(r => r.symbol);
    const hit = [v, v + "USDT", v + "INR"].find(s => all.includes(s));
    location.hash = hit ? "#/coin/" + hit : "#/coin/" + (/(USDT|INR)$/.test(v) ? v : v + "USDT");
  } catch (err) { location.hash = "#/coin/" + (/(USDT|INR)$/.test(v) ? v : v + "USDT"); }
};
window.addEventListener("hashchange", route); $("#me").onclick = openMe; renderMe();
$("#refresh").onclick = async () => { const b = $("#refresh"); b.classList.add("spin"); try { await Promise.all([loadRate(), poll(), route()]); } finally { setTimeout(() => b.classList.remove("spin"), 500); } };
$("#mreload").onclick = () => location.reload();
$("#zin").onclick = () => setZoom(uiZ + .1); $("#zout").onclick = () => setZoom(uiZ - .1); $("#zreset").onclick = () => setZoom(1);
setZoom(uiZ, false);
(() => { let pz = null; const dist = t => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);
  document.addEventListener("touchstart", e => { if (e.touches.length == 2 && !e.target.closest(".ch-wrap")) pz = {d0: dist(e.touches) || 1, z0: uiZ}; }, {passive: true});
  document.addEventListener("touchmove", e => { if (pz && e.touches.length == 2) { e.preventDefault(); setZoom(pz.z0 * dist(e.touches) / pz.d0, false); } }, {passive: false});
  document.addEventListener("touchend", e => { if (pz && e.touches.length < 2) { pz = null; setZoom(uiZ); } }, {passive: true}); })();
$("#cur").onclick = toggleCurrency; $("#theme").onclick = toggleTheme; $("#mtheme").onclick = toggleTheme; $("#mcur").onclick = toggleCurrency;
$("#bm").onclick = () => { $("#more").hidden = false; }; $("#mclose").onclick = () => { $("#more").hidden = true; };
$("#more").onclick = e => { if (e.target.id == "more" || e.target.closest("a")) $("#more").hidden = true; };
renderToggles(); loadRate(); setInterval(loadRate, 60000);
route(); poll(); setInterval(poll, 5000);
