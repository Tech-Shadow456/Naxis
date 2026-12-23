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
let SND = {app: "off", start: "off"}, lastChime = 0;
async function loadSound() { try { SND = (await api("/api/notif")).sound; } catch (e) { /* keep defaults: silent */ } }
// Gentle chimes made of soft sine notes. Never a sharp beep, and at most one every 30 seconds so alerts can never sound like a countdown. Off unless you choose it.
function chime(kind) {
  try { const ctx = new (window.AudioContext || window.webkitAudioContext)(), notes = kind == "start" ? [392, 523.25, 659.25] : [523.25, 659.25]; const t = ctx.currentTime;
    notes.forEach((f, i) => { const o = ctx.createOscillator(), g = ctx.createGain(), at = t + i * .17; o.type = "sine"; o.frequency.value = f; g.gain.setValueAtTime(.0001, at); g.gain.exponentialRampToValueAtTime(kind == "start" ? .05 : .035, at + .05); g.gain.exponentialRampToValueAtTime(.0001, at + .6); o.connect(g); g.connect(ctx.destination); o.start(at); o.stop(at + .65); });
    setTimeout(() => ctx.close(), 1600); } catch (e) { /* sound is optional */ }
}
function beep() { if (SND.app != "soft") return; const n = Date.now(); if (n - lastChime < 30000) return; lastChime = n; chime("alert"); }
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
async function loadRate() { try { const r = await api("/api/rate"); fx.rate = r.rate; fx.mode = r.mode; fx.buy = r.buy_cost; fx.sell = r.sell_cost; renderToggles(); } catch (e) { /* keep the last rate */ } }
async function toggleCurrency() {
  const m = fx.mode == "INR" ? "USD" : "INR";
  try { const r = await api("/api/currency", {mode: m}); fx.mode = r.mode; fx.rate = r.rate; renderToggles(); route(); } catch (e) { toast("Could not change currency", e.message); }
}
function setTheme(t, save = true) {
  document.documentElement.dataset.theme = t;
  if (save) { try { localStorage.setItem("naxis_theme", t); } catch (e) { /* blocked */ } }
  const mt = document.querySelector('meta[name="theme-color"]'); if (mt) mt.content = t == "light" ? "#e3f5ee" : "#03100c"; renderToggles();
}
const toggleTheme = () => setTheme(document.documentElement.dataset.theme == "light" ? "dark" : "light");
function renderToggles() {
  const light = document.documentElement.dataset.theme == "light", c = $("#cur"), t = $("#theme");
  if (c) { c.textContent = fx.mode == "INR" ? "₹" : "$"; c.title = fx.mode == "INR" ? "Showing rupees (USDT x " + num(fx.rate, 2) + "). Tap to show USDT" : "Showing USDT. Tap to convert prices to rupees"; c.classList.toggle("on", fx.mode == "INR"); }
  if (t) { const u = t.querySelector("use"); if (u) u.setAttribute("href", light ? "#i-sun" : "#i-moon"); }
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
const ring = v => { const n = v == null ? null : Math.max(0, Math.min(100, Math.round(v))); return `<div class="ring" style="--p:${n || 0};--rc:${n == null ? "var(--muted)" : n >= 65 ? "var(--up)" : n >= 40 ? "var(--warn)" : "var(--down)"}"><b>${n == null ? "–" : n}</b><small>SETUP</small></div>`; };
const dv = (sym, v) => fx.mode == "INR" ? (String(sym).endsWith("INR") ? v : v * (fx.rate || 0)) : (String(sym).endsWith("INR") ? v / (fx.rate || 1) : v);
const money = v => (v < 0 ? "-" : "") + (fx.mode == "INR" ? "₹" : "$") + Math.abs(v).toLocaleString(undefined, {maximumFractionDigits: 2});
const dur = s => s >= 86400 ? Math.floor(s / 86400) + "d " + Math.floor(s % 86400 / 3600) + "h" : s >= 3600 ? Math.floor(s / 3600) + "h " + Math.floor(s % 3600 / 60) + "m" : Math.max(1, Math.round(s / 60)) + "m";
const dstr = ts => ts ? new Date(ts * 1000).toLocaleString([], {day: "numeric", month: "short", year: "2-digit", hour: "2-digit", minute: "2-digit"}) : "–";

const alarmText = (sym, a) => { const k = a.kind || "level";
  if (k == "hold") return `${a.direction == "above" ? "stays above" : "stays below"} <b>${pxs(sym, a.price)}</b> for ${a.param} min`;
  if (k == "move") return `moves ±${a.param}% from <b>${pxs(sym, a.base_price)}</b>`;
  if (k == "trail") return `falls ${a.param}% from its high (triggers at <b>${pxs(sym, a.price)}</b> now)`;
  return `${a.direction == "above" ? "▲ rises to" : "▼ falls to"} <b>${pxs(sym, a.price)}</b>`; };
const LIGHT = {go: "GO", caution: "CAUTION", avoid: "AVOID"};
const KIND_ICON = {sweep: "🧲", largetrade: "🐋", wall: "🧱", scanner: "🔎", signal: "📈"};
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
  <div class="card tabcard fitgrow" id="htab"><div class="tabs"><button data-t="mom">Momentum</button><button data-t="setups">Setups</button><button data-t="act">Activity</button><button data-t="alerts">Alerts</button><button data-t="news">News</button><button data-t="over">Overview</button></div>
    <div class="tabpane" data-p="mom"><div id="hmom"></div></div><div class="tabpane" data-p="alerts"><div id="halerts"></div></div><div class="tabpane" data-p="news"><div id="hnews"></div></div>
    <div class="tabpane" data-p="setups"><div id="hsetups"></div></div><div class="tabpane" data-p="act"><div id="hact"></div></div>
    <div class="tabpane" data-p="over"><div class="grid" id="cards"></div></div></div></div>`;
  tabify($("#htab"), "home");
  async function draw() {
    const h = await api("/api/home");
    const mv = l => l.map(r => `<tr class="click" onclick="location.hash='#/coin/${r.symbol}'"><td>${coinCell(r.symbol)}</td><td>${pxs(r.symbol, r.price)}</td><td class="${cls(r.change_24h)}">${pct(r.change_24h, 1)}</td></tr>`).join("");
    $("#strip").innerHTML = h.gainers.slice(0, 8).map(r => `<a class="chipc" href="#/coin/${r.symbol}">${avatar(r.symbol, 22)}<span>${esc(r.symbol.replace(/(USDT|INR)$/, ""))}</span><b class="${cls(r.change_24h)}">${pct(r.change_24h, 1)}</b></a>`).join("");
    const pl = h.pulse, tot = pl.up + pl.down + pl.flat || 1;
    $("#pulse").innerHTML = `<div class="tile"><span>Market breadth</span><b>${pl.up} up · ${pl.down} down</b><div class="split"><i class="g" style="width:${pl.up / tot * 100}%"></i><i class="r" style="width:${pl.down / tot * 100}%"></i></div></div>
      <div class="tile"><span>24h USDT volume</span><b>$${compact(pl.usdt_volume)}</b><small>${h.coins} coins watched</small></div>
      <div class="tile"><span>Momentum alerts (1h)</span><b>${pl.momentum_1h}</b><small>${pl.risky_1h} flagged risky</small></div>
      <div class="tile"><span>Market mood</span><b class="${h.mood.regime == "risk-on" ? "up" : h.mood.regime == "risk-off" ? "down" : ""}">${esc(h.mood.regime)}</b><small>BTC 1h ${h.mood.btc_1h == null ? "–" : pct(h.mood.btc_1h, 1)}</small></div>`;
    $("#heat").innerHTML = h.heat.map(r => `<a class="ht" href="#/coin/${r.symbol}" style="background:${heatColor(r.change_24h)}"><b>${esc(r.symbol.replace(/(USDT|INR)$/, ""))}</b><span class="${cls(r.change_24h)}">${pct(r.change_24h, 1)}</span></a>`).join("") || "<span class='muted'>Waiting for market data...</span>";
    $("#hmom").innerHTML = h.momentum_recent.map(r => `<a class="mrow" href="#/coin/${r.symbol}">${avatar(r.symbol, 24)}<b>${esc(r.symbol.replace(/(USDT|INR)$/, ""))}</b><span class="up">+${num(r.gain, 1)}%</span><span class="muted">${esc(RULE_LABEL[r.rule] || r.rule)}</span>${r.risky ? '<span class="tag warn">⚠️ risky</span>' : ""}<span class="muted mr-end">${ago(r.ts)}</span><span class="${r.outcome == "UP" ? "up" : r.outcome == "DOWN" ? "down" : "muted"}">${r.outcome || "…"}</span></a>`).join("") || "<div class='muted'>No momentum alerts yet.</div>";
    api("/api/setups").then(sd => { $("#hsetups").innerHTML = sd.rows.slice(0, 15).map(r => `<a class="mrow setrow" href="#/coin/${r.symbol}">${avatar(r.symbol, 24)}<b>${esc(r.symbol.replace(/(USDT|INR)$/, ""))}</b><span class="lchip ${r.light}">${LIGHT[r.light]}</span><span class="muted setwhy">${esc(r.light == "avoid" ? (r.risk || r.why) : (r.why || ""))}</span><b class="mr-end">${r.score}</b></a>`).join("") || "<div class='muted'>Waiting for market data. NAXIS ranks the biggest coins by how many conditions line up (trend, flow, zones, spread, mood).</div>"; }).catch(() => {});
    api("/api/events").then(ev => { $("#hact").innerHTML = ev.rows.map(e => `<div class="mrow"><span>${KIND_ICON[e.kind] || "•"}</span><a href="#/coin/${e.symbol}"><b>${esc((e.symbol || "").replace(/(USDT|INR)$/, ""))}</b></a><span class="muted setwhy">${esc(e.text)}</span><span class="muted mr-end">${ago(e.ts)}</span></div>`).join("") || "<div class='muted'>Nothing unusual yet. Sweeps, large trades, pulled walls and scanner hits appear here as NAXIS sees them.</div>"; }).catch(() => {});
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
  <div class="card tabcard fitgrow" id="ctab"><div class="tabs"><button data-t="setup">Setup</button><button data-t="flow">Order flow</button><button data-t="book">Order book</button><button data-t="alarms">Alarms</button><button data-t="stats">Stats</button><button data-t="analysis">Analysis</button><button data-t="news">News</button></div>
    <div class="tabpane" data-p="setup"><div id="setuphost"><div class="muted">Reading the setup…</div></div></div><div class="tabpane" data-p="flow"><div id="flowhost"><div class="muted">Watching this coin’s trades…</div></div></div><div class="tabpane" data-p="book"><div id="obhost"></div></div><div class="tabpane" data-p="alarms"><div id="alarmhost"></div></div>
    <div class="tabpane" data-p="stats"><div class="tiles" id="tiles"></div></div><div class="tabpane" data-p="analysis"><div id="side"></div></div><div class="tabpane" data-p="news"><div id="cn"></div></div></div></div>`;
  let openTab = () => {};
  let last = null, myAlarms = [], lastSide = "", prefilled = false;
  const chart = NChart.create($("#chart"), {symbol: sym, scale: conv(sym), fit: true, onAlarm: p => { openTab("alarms"); alarmBox(p); }}); orderBookPanel($("#obhost"), sym);
  let alarmShown = false; openTab = tabify($("#ctab"), "coin", t => { if (t == "alarms" && !alarmShown) { alarmShown = true; alarmBox(); } });
  const coinLines = d => { const out = []; (d.positions || []).forEach(p => out.push({price: p.entry_price, color: "#1a8fd8", label: "buy"}, {price: p.stop_price, color: "#ef4a5b", label: "stop"}, {price: p.target_price, color: "#22b573", label: "target"}));
    myAlarms.forEach(a => out.push({price: a.price, color: "#f5a623", label: "🔔 " + (a.kind == "trail" ? "trail" : a.kind == "move" ? "±" + a.param + "%" : a.direction == "above" ? "rises to" : "falls to")}));
    return out.concat(planLines); };
  let setupD = null, planLines = [], lastIns = 0;
  const lightChip = s2 => s2 && s2.ok ? `<span class="lchip ${s2.light}">${LIGHT[s2.light]}</span>` : "";
  function renderSetup(s2) {
    const h = $("#setuphost"); if (!h) return;
    if (!s2.ok) { h.innerHTML = `<div class="note">${esc(s2.note || "No setup yet.")}</div>`; return; }
    const p = s2.plan;
    h.innerHTML = `<div class="lightrow"><div class="light ${s2.light}"><i></i><b>${LIGHT[s2.light]}</b></div><div class="lighttxt">${esc(s2.light_text)}<div class="muted">Setup score ${s2.score}/100</div></div>${ring(s2.score)}</div>
      ${s2.block.length ? `<div class="note">${s2.block.map(esc).join(" ")}</div>` : ""}
      <div class="checks">${s2.checks.map(c => `<div class="chk ${c.state}"><i>${c.state == "ok" ? "✔" : c.state == "bad" ? "✖" : "!"}</i><div><b>${esc(c.label)}</b> <span class="muted">${c.points}/${c.max}</span><div class="muted">${esc(fx.mode == "INR" ? atext({message: c.text, symbol: sym}) : c.text)}</div></div></div>`).join("")}</div>
      <div class="planbox"><h3>Plan with fees counted</h3><div class="plangrid"><span>Entry</span><b>${pxs(sym, p.entry)}</b><span>Stop</span><b class="down">${pxs(sym, p.stop)} <small>(${num(-p.risk_pct, 2)}%, ${num(p.net_stop, 2)}% net)</small></b>
      <span>Target 1</span><b class="up">${pxs(sym, p.t1)} <small>(+${num(p.net_t1, 2)}% net)</small></b><span>Target 2</span><b class="up">${pxs(sym, p.t2)} <small>(+${num(p.net_t2, 2)}% net)</small></b></div>
      <div class="muted">After target 1, moving the stop to your entry protects the trade. Fees, GST and TDS are included.</div>
      <div class="row" style="margin-top:8px"><button class="ghost" id="pshow">Show on chart</button><button class="ghost" id="puse">Use in the calculator</button></div></div>
      <div class="muted" style="margin-top:8px">A checklist of conditions, not a prediction and not advice. Test any idea in Lab, Backtest.</div>`;
    $("#pshow").onclick = () => { planLines = planLines.length ? [] : [{price: p.entry, color: "#1a8fd8", label: "entry"}, {price: p.stop, color: "#ef4a5b", label: "stop"}, {price: p.t1, color: "#22b573", label: "T1"}, {price: p.t2, color: "#22b573", label: "T2"}]; if (last) chart.setLines(coinLines(last)); };
    $("#puse").onclick = () => { openTab("analysis"); setTimeout(() => { if ($("#se")) { $("#se").value = Number(p.entry.toPrecision(7)); $("#ss").value = Number(p.stop.toPrecision(7)); $("#se").dispatchEvent(new Event("input")); } }, 60); };
  }
  function renderFlow(f, dm) {
    const h = $("#flowhost"); if (!h) return;
    const row = (t, d) => { const tot = d.buy + d.sell, b = tot > 0 ? d.buy / tot * 100 : 50; return `<div class="flrow"><span>${t}</span><div class="split"><i class="g" style="width:${b}%"></i><i class="r" style="width:${100 - b}%"></i></div><b class="${cls(d.delta)}">${tot > 0 ? (d.ratio >= 0 ? "+" : "") + Math.round(d.ratio * 100) + "%" : "–"}</b><small class="muted">buy ${vols(sym, d.buy)} · sell ${vols(sym, d.sell)} · ${d.trades} trades</small></div>`; };
    const ice = (dm && dm.icebergs) || [];
    h.innerHTML = `<h3>DeepDOM: depth over time, trades and hidden orders</h3><canvas id="domcv" class="pcv" style="height:230px"></canvas>
      <div class="muted" style="font-size:11px">Brighter green = more buyers waiting at that price, brighter red = more sellers. Dots are real trades (green = buyer started it). The bars on the right show where most trading happened. 🧊 lines mark a suspected <b>iceberg</b>: a hidden big order that keeps absorbing trades without ever showing its full size. It is an inference from public data, a clue and not proof.</div>
      ${ice.length ? ice.map(i => `<div class="mrow"><span>🧊</span><span class="setwhy" style="white-space:normal">Hidden <b>${i.side == "bid" ? "buyer" : "seller"}</b> at ${pxs(sym, i.price)}: about ${vols(sym, i.usd)} traded into it, ${i.hits} hits, it never showed more than ${vols(sym, i.visible_max)}</span></div>`).join("") : "<div class='muted'>No iceberg detected right now.</div>"}
      ` + (f.note ? `<div class="note">${esc(f.note)}</div>` : "") + `<div class="muted" style="margin:10px 0 6px">Real trades that happened, split by who started them: a <b>buy</b> means a buyer paid the sellers' price, a <b>sell</b> means a seller hit the buyers' price. Net up = buyers are in control.</div>` +
      row("Last 5 min", f.d5) + row("Last 15 min", f.d15) + row("Last 60 min", f.d60) +
      `<h3>Large trades</h3>${f.large.map(e => `<div class="mrow"><span>🐋</span><span class="setwhy">${esc(e.text)}</span><span class="muted mr-end">${ago(e.ts)}</span></div>`).join("") || "<div class='muted'>None yet.</div>"}
      <h3>Wall history ${f.fake_walls_3h ? `<span class="tag warn">${f.fake_walls_3h} pulled in 3h</span>` : ""}</h3>${f.wall_events.map(e => `<div class="mrow"><span>🧱</span><span class="setwhy">${esc(e.text)}</span><span class="muted mr-end">${ago(e.ts)}</span></div>`).join("") || "<div class='muted'>No wall has appeared or vanished yet. A wall that disappears while price stays away is often fake.</div>"}
      ${f.book ? `<h3>Order book now</h3><div class="muted">${esc(f.book.verdict)} · buyers ${Math.round(f.book.buy_share)}% · ${esc(f.book.liquidity)} · spread ${f.book.spread.toFixed(2)}%</div>` : ""}`;
    if (dm && $("#domcv")) drawDeepDom($("#domcv"), dm, conv(sym));
  }
  async function refreshInsight() {
    try {
      const [z, f, s2, dm] = await Promise.all([api("/api/zones?symbol=" + sym), api("/api/flow?symbol=" + sym), api("/api/setup?symbol=" + sym), api("/api/dom?symbol=" + sym)]);
      chart.setZones(z); chart.setFlow(f); chart.setDom(dm); setupD = s2; renderSetup(s2); renderFlow(f, dm);
    } catch (e) { /* try again on the next round */ }
  }
  async function refreshAlarms() { try { myAlarms = (await api("/api/alarms?symbol=" + encodeURIComponent(sym))).active; } catch (e) { myAlarms = []; } if (last) chart.setLines(coinLines(last)); }
  async function alarmBox(prefill) {
    await refreshAlarms(); const k = conv(sym), cur = last && last.market ? last.market.price : null, unit = fx.mode == "INR" || sym.endsWith("INR") ? "₹" : "", v0 = prefill != null ? prefill * k : cur ? cur * k : "";
    const host = $("#alarmhost");
    host.innerHTML = `<div class="card alarmcard"><h2>🔔 Price alarm for ${esc(sym)}</h2>
      <div class="muted">You get an alert when the price reaches or crosses your price, going up or going down. Price now: <b>${cur ? pxs(sym, cur) : "–"}</b></div>
      <div class="row" style="margin:8px 0"><select id="alk"><option value="level">Reaches a price</option><option value="hold">Stays beyond a price for N minutes</option><option value="move">Moves ±X% from now</option><option value="trail">Falls X% from its high (trailing)</option></select></div>
      <div class="row" style="margin:8px 0" id="alr1"><input id="alp" inputmode="decimal" placeholder="Alarm price ${unit}" value="${v0 ? Number(Number(v0).toPrecision(7)) : ""}"><select id="ald"><option value="auto">Auto direction</option><option value="above">Rises to / stays above</option><option value="below">Falls to / stays below</option></select></div>
      <div class="row" style="margin:8px 0" id="alr2" hidden><input id="alq" inputmode="decimal" placeholder="Minutes or percent"></div>
      <div class="row"><input id="aln" placeholder="Note (optional)" maxlength="60" style="flex:1"><button id="als">Set alarm</button></div><div id="allist" style="margin-top:10px"></div></div>`;
    const list = () => { $("#allist").innerHTML = myAlarms.map(a => `<div class="alrow"><span>${alarmText(sym, a)}${a.note ? ` <span class="muted">· ${esc(a.note)}</span>` : ""}</span><button class="ghost" data-del="${a.id}">✕</button></div>`).join("") || "<div class='muted'>No active alarms on this coin.</div>";
      $("#allist").querySelectorAll("[data-del]").forEach(b => b.onclick = async () => { await api("/api/alarms/delete", {id: b.dataset.del}); await refreshAlarms(); list(); }); };
    const kindUI = () => { const k = $("#alk").value; $("#alr1").hidden = k == "move" || k == "trail"; $("#alr2").hidden = k == "level"; $("#alq").placeholder = k == "hold" ? "Minutes (for example 5)" : "Percent (for example 3)"; };
    $("#alk").onchange = kindUI; kindUI();
    list(); 
    $("#als").onclick = async () => { const kd = $("#alk").value, v = parseFloat(String($("#alp").value).replace(/,/g, "")), q = parseFloat($("#alq").value); if ((kd == "level" || kd == "hold") && !(v > 0)) return toast("Enter a price", "Type the price you want the alarm at."); if (kd != "level" && !(q > 0)) return toast("Fill in the number", kd == "hold" ? "How many minutes?" : "How many percent?");
      try { const r = await api("/api/alarms/add", {symbol: sym, price: (v || 0) / k, direction: $("#ald").value, note: $("#aln").value, kind: kd, param: q || null}); toast("Alarm set", (r.direction == "above" ? "You will be alerted when " : "You will be alerted when ") + sym + (r.direction == "above" ? " rises to " : " falls to ") + pxs(sym, r.price)); await refreshAlarms(); list(); }
      catch (e) { toast("Could not set the alarm", e.message); } };
  }
  refreshAlarms();
  function calc() {
    const out = $("#sout"); if (!out) return;
    const b = parseFloat($("#sb").value), rk = parseFloat($("#sr").value), e = parseFloat($("#se").value), st = parseFloat($("#ss").value), buy = fx.buy || 0.0059, sell = fx.sell || 0.0159;
    try { localStorage.setItem("naxis_budget", JSON.stringify({b: $("#sb").value, r: $("#sr").value})); } catch (x) { /* blocked */ }
    if (!(b > 0 && rk > 0 && e > 0 && st > 0)) { out.textContent = "Fill in the budget, the risk %, the entry and the stop."; return; }
    if (st >= e) { out.innerHTML = '<span class="down">The stop must be below the entry price.</span>'; return; }
    const budget = b / conv(sym), lossPer = (e - st) + e * buy + st * sell, byRisk = budget * rk / 100 / lossPer, byBudget = budget / (e * (1 + buy)), q = Math.min(byRisk, byBudget), limited = byBudget < byRisk ? "your budget" : "your risk limit";
    const val = q * e, loss = q * lossPer, dist = (e - st) / e * 100, be = ((1 + buy) / (1 - sell) - 1) * 100;
    out.innerHTML = `Buy about <b>${num(q, q < 1 ? 6 : 4)}</b> ${esc(sym.replace(/(USDT|INR)$/, ""))} (limited by ${limited})<br>Position value <b>${money(dv(sym, val))}</b> · ${num(val / budget * 100, 1)}% of your budget<br>If the stop is hit you lose about <b class="down">${money(dv(sym, loss))}</b> (${num(loss / budget * 100, 2)}% of budget)<br>Stop is ${dist.toFixed(2)}% below the entry. Fees need about +${be.toFixed(1)}% just to break even.` + (dist < be ? '<br><span class="down">Your stop is closer than the fee break-even, so a small dip loses money before the price even moves much.</span>' : "");
    out.dataset.q = q; out.dataset.e = e; out.dataset.s = st;
  }
  function wireCalc(price) {
    ["sb", "sr", "se", "ss"].forEach(i => $("#" + i).oninput = calc);
    $("#suse").onclick = () => { const o = $("#sout"); if (!o.dataset.q) return toast("Fill in the calculator first", ""); $("#pp").value = o.dataset.e; $("#pq").value = Number(Number(o.dataset.q).toPrecision(6)); $("#ps").value = o.dataset.s; toast("Filled in", "Check the quantity below, then press Start watching."); };
    calc();
  }
  async function draw() {
    const d = await api("/api/coin?symbol=" + encodeURIComponent(sym)); last = d; const m = d.market, s = d.score;
    const closes = (d.candles || []).slice(-60).map(c => c[4] * conv(sym)), chg = m ? m.change_24h : null;
    const chips = s ? [["Trend", s.trend, s.trend == "UP" ? "up" : s.trend == "DOWN" ? "down" : ""], ["RSI", Math.round(s.rsi), s.rsi > 70 ? "down" : s.rsi < 30 ? "up" : ""], ["Volume", num(s.vol_ratio, 1) + "×", s.vol_ratio > 1.5 ? "up" : ""],
      ["Book", s.ob_ratio == null ? "–" : Math.round(s.ob_ratio * 100) + "% buy", s.ob_ratio == null ? "" : s.ob_ratio > .55 ? "up" : s.ob_ratio < .45 ? "down" : ""], ["1h", s.ret_1h == null ? "–" : pct(s.ret_1h, 1), cls(s.ret_1h)]] : [];
    $("#ch").innerHTML = `<div class="card hero"><div class="heroTop"><div class="heroL">${avatar(sym, 44)}<div><div class="hname">${esc(sym)}</div><div class="hprice">${m ? pxs(sym, m.price) : "–"} <span class="${cls(chg)}">${m ? pct(chg, 2) : ""}</span></div></div></div>
      <div class="heroM">${spark(closes, 110, 34)}</div>${ring(setupD && setupD.ok ? setupD.score : null)}
      <div class="heroB"><button class="hbtn" id="alb" title="Price alarm">🔔</button><button class="hbtn" id="wb" title="${d.watching ? "Stop watching" : "Watch this coin"}">${d.watching ? "★" : "☆"}</button></div></div>
      <div class="herochips">${lightChip(setupD)}${chips.map(([k, v, c]) => `<span class="hc"><i>${k}</i><b class="${c}">${v}</b></span>`).join("") || '<span class="muted">No scan yet for this coin.</span>'}</div></div>`;
    $("#alb").onclick = () => { openTab("alarms"); alarmBox(); }; $("#wb").onclick = async () => { await api("/api/watch", {symbol: sym, on: !d.watching}); draw(); };
    $("#lc").innerHTML = d.live_chart ? `<div class="note">${esc(d.candle_note || "Chart built from live prices (no exchange candles exist for this coin).")}</div>` : "";
    chart.setScale(conv(sym)); chart.setLive(m && m.price); chart.setLines(coinLines(d));
    if (Date.now() - lastIns > 9000) { lastIns = Date.now(); refreshInsight(); }
    const atrs = ((d.ind || {}).atr || []).filter(x => x != null), atr = atrs.length ? atrs[atrs.length - 1] : null, spr = m && m.ask > 0 && m.bid > 0 ? (m.ask - m.bid) / m.ask * 100 : null;
    $("#tiles").innerHTML = [["24h volume", m ? vols(sym, m.volume_quote) : "–", ""], ["Spread", spr == null ? "–" : spr.toFixed(2) + "%", spr > 1 ? "warn" : ""],
      ["RSI 14", s ? Math.round(s.rsi) : "–", s && (s.rsi > 70 ? "down" : s.rsi < 30 ? "up" : "")], ["Candle size (ATR)", atr && m ? (atr / m.price * 100).toFixed(2) + "%" : "–", ""],
      ["Trend", s ? s.trend : "–", s && (s.trend == "UP" ? "up" : s.trend == "DOWN" ? "down" : "")], ["Buyers in book", s && s.ob_ratio != null ? Math.round(s.ob_ratio * 100) + "%" : "–", s && s.ob_ratio != null ? (s.ob_ratio > .55 ? "up" : s.ob_ratio < .45 ? "down" : "") : ""]]
      .map(([t, v, c]) => `<div class="tile"><span>${t}</span><b class="${c}">${v}</b></div>`).join("");
    $("#cn").innerHTML = d.news.map(n => `<div style="margin-bottom:8px"><a href="${esc(n.link)}" target="_blank" rel="noopener">${esc(n.title)}</a><div class="muted">${esc(n.source)} · ${ago(n.ts)} · sentiment ${n.sentiment}</div></div>`).join("") || "<div class='muted'>No news matched this coin yet.</div>";
    const bar = (l, v, c) => `<div>${l} <b>${v == null ? "–" : Math.round(v * 100) + "%"}</b></div><div class="bar"><i style="width:${(v || 0) * 100}%;background:${c}"></i></div>`;
    const lastModel = d.predictions.find(p => p.source == "model");
    const price = m ? m.price : 0;
    const unit = fx.mode == "INR" || sym.endsWith("INR") ? "₹" : "USDT";
    const sideHtml = `<div class="card"><h2>Prediction (next 60 min)</h2>${s && s.p_up != null ? bar("UP: +4% first", s.p_up, "#26c281") + bar("DOWN: -2% first", s.p_down, "#ef4a5b") + bar("Neither", s.p_expired, "#7d889c") +
      `<div class="muted">A probability, not a promise. A +4% target needs about a 2.2% rise just to break even after fees and TDS.</div>` : `<div class="note">${d.live_chart ? "No prediction for coins that only have a live-price chart." : "No approved prediction model yet. Open the Learning page to train and approve one."}</div>`}
      ${lastModel ? `<div style="margin-top:8px"><b>Why:</b><ul>${lastModel.reasons.split(" | ").map(r => `<li>${esc(r)}</li>`).join("")}</ul></div>` : ""}
      ${s ? `<div class="muted">Score ${Math.round(s.score)}/100 · RSI ${Math.round(s.rsi)} · volume ${num(s.vol_ratio, 1)}x · buyers ${s.ob_ratio == null ? "–" : Math.round(s.ob_ratio * 100) + "%"} of order book</div>` : ""}</div>
      <div class="card" style="margin-top:14px"><h2>Second opinion (Gemini)</h2><div class="muted" style="margin-bottom:8px">Asks your own Gemini key what it makes of this coin's real numbers. Scored against the baseline on its own, separately from the prediction above &mdash; set up in Settings.</div>
      <button class="ghost" id="gemask">Ask Gemini about ${sym}</button><div id="gemres" style="margin-top:8px"></div></div>
      <div class="card" style="margin-top:14px"><h2>How much should I buy?</h2><div class="muted" style="margin-bottom:8px">Enter your budget and how much of it you accept losing if the stop is hit. NAXIS counts the fees.</div>
      <div class="row"><input id="sb" inputmode="decimal" placeholder="Budget (${unit})" size="10"><input id="sr" inputmode="decimal" placeholder="Risk %" size="6"></div>
      <div class="row" style="margin-top:8px"><input id="se" inputmode="decimal" placeholder="Entry price" size="10"><input id="ss" inputmode="decimal" placeholder="Stop price" size="10"></div>
      <div id="sout" class="calcout muted"></div><button class="ghost" id="suse" style="margin-top:8px">Use this in the form below</button></div>
      <div class="card" style="margin-top:14px"><h2>Track this coin (stop-loss guard)</h2><div class="muted" style="margin-bottom:8px">Enter what you bought. NAXIS only watches; it never trades.</div>
      <div class="row"><input id="pp" placeholder="Buy price" size="10"><input id="pq" placeholder="Quantity" size="8"></div>
      <div class="row" style="margin-top:8px"><input id="ps" placeholder="Stop (default -2%)" size="12"><input id="pt" placeholder="Target (default +4%)" size="12"></div>
      <div style="margin-top:8px"><button id="pa">Start watching</button></div>
      ${d.positions.map(p => `<div class="note" style="margin-top:10px">Open: bought ${p.entry_price} x ${p.qty}, stop ${num(p.stop_price, 6)}, target ${num(p.target_price, 6)} <span class="tag">${p.level || "ok"}</span></div>`).join("")}</div>`;
    const keep = ["pp", "pq", "ps", "pt", "sb", "sr", "se", "ss"].map(i => [i, $("#" + i) ? $("#" + i).value : null]);
    if (sideHtml !== lastSide) { lastSide = sideHtml; $("#side").innerHTML = sideHtml; keep.forEach(([i, v]) => { if (v != null && $("#" + i)) $("#" + i).value = v; }); wireCalc(price); }
    if (!prefilled && price) { prefilled = true; $("#pp").value = price; $("#se").value = price; $("#ss").value = Number((price * 0.98).toPrecision(6)); try { const bd = JSON.parse(localStorage.getItem("naxis_budget") || "{}"); $("#sb").value = bd.b || ""; $("#sr").value = bd.r || 1; } catch (e) { $("#sr").value = 1; } calc(); }
    $("#pa").onclick = async () => { try { await api("/api/positions/add", {symbol: sym, price: $("#pp").value, qty: $("#pq").value, stop: $("#ps").value, target: $("#pt").value}); toast("Position added", "The guard is watching " + sym + " every 5 seconds."); draw(); } catch (e) { toast("Could not add", e.message); } };
    if ($("#gemask")) $("#gemask").onclick = async () => {
      const btn = $("#gemask"), out = $("#gemres");
      btn.disabled = true; btn.textContent = "Asking Gemini\u2026"; out.innerHTML = "";
      try {
        const r = await api("/api/gemini/opinion", {symbol: sym});
        const chip = r.opinion == "UP" ? "go" : r.opinion == "DOWN" ? "avoid" : "caution";
        out.innerHTML = `<span class="lchip ${chip}">${r.opinion}</span> <span>${esc(r.text)}</span>`;
      } catch (e) { out.innerHTML = `<div class="muted">${esc(e.message)}</div>`; }
      finally { btn.disabled = false; btn.textContent = "Ask Gemini about " + sym; }
    };
  }
  await draw(); setTimer(draw, 5000);
}

async function pagePositions() {
  let filter = "all", rows = [];
  $("#view").innerHTML = `<h1>Portfolio</h1><div class="sub">Enter what you bought. NAXIS keeps the history and shows your profit or loss after fees, GST and TDS (before 30% tax). Amounts follow the ₹ / $ button. NAXIS never places orders.</div>
  <div id="pguard"></div><div class="tiles" id="psum"></div>
  <div class="grid two"><div class="card"><h2>Profit and loss history</h2><canvas id="pcv" class="pcv"></canvas><div class="muted" id="pnote"></div></div><div class="card"><h2>By asset</h2><div class="assets" id="passets"></div></div></div>
  <div class="card" style="margin-top:14px"><h2>What works for you (from your journal)</h2><div id="pjs" class="muted">Tag your closed trades with 📝 to see which kind of trade wins for you.</div></div>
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
    $("#pt").innerHTML = r.map(p => `<tr><td><a href="#/coin/${p.symbol}">${esc(p.symbol)}</a>${p.note ? `<div class="muted">${esc(p.note)}</div>` : ""}${(jd.entries[p.id] || {}).tag ? `<span class="tag">${esc(jd.entries[p.id].tag)}</span>` : ""}</td><td>${p.status}${p.level && p.status == "open" ? ' <span class="tag">' + p.level + "</span>" : ""}</td><td>${pxs(p.symbol, p.entry_price)}</td><td>${pxs(p.symbol, p.price)}</td><td>${num(p.qty, 6)}</td>
      <td class="${cls(p.pnl)}">${money(dv(p.symbol, p.pnl))}<div>${pct(p.pnl_pct, 2)}</div></td><td>${dstr(p.opened_ts)}${p.closed_ts ? `<div class="muted">sold ${dstr(p.closed_ts)}</div>` : ""}</td><td>${dur((p.closed_ts || Date.now() / 1000) - p.opened_ts)}</td>
      <td class="nowrap" data-row="${p.id}">${p.status == "open" ? `<button class="ghost" data-sell="${p.id}" data-px="${p.price}">Sell</button> ` : ""}${p.status == "closed" ? `<button class="ghost" data-jn="${p.id}" title="Journal">📝</button> ` : ""}<button class="ghost" data-del="${p.id}">🗑</button></td></tr>`).join("") || "<tr><td colspan=9 class='muted'>Nothing here yet.</td></tr>";
    $("#pt").querySelectorAll("[data-sell]").forEach(b => b.onclick = () => { const cell = b.parentElement; cell.innerHTML = `<input class="sellin" inputmode="decimal" value="${Number(b.dataset.px)}" size="9"><button data-ok>OK</button><button class="ghost" data-no>✕</button>`;
      cell.querySelector("[data-no]").onclick = () => table();
      cell.querySelector("[data-ok]").onclick = async () => { try { const r2 = await api("/api/positions/close", {id: b.dataset.sell, price: cell.querySelector("input").value}); toast("Closed", "Result " + money(dv(rows.find(x => x.id == b.dataset.sell).symbol, r2.pnl)) + " (" + pct(r2.pct, 2) + ")"); draw(); } catch (e) { toast("Could not close", e.message); } }; });
    $("#pt").querySelectorAll("[data-del]").forEach(b => b.onclick = async () => { if (b.dataset.arm) { await api("/api/positions/delete", {id: b.dataset.del}); draw(); } else { b.dataset.arm = 1; b.textContent = "Sure?"; setTimeout(() => { if (b.isConnected) { delete b.dataset.arm; b.textContent = "🗑"; } }, 3000); } });
  }
  let jd = {entries: {}, tags: [], by_tag: []};
  function journalBlock() {
    $("#pjs").innerHTML = jd.by_tag.length ? `<table><thead><tr><th>Kind of trade</th><th>Trades</th><th>Win rate</th><th>Average result</th></tr></thead><tbody>${jd.by_tag.map(t => `<tr><td>${esc(t.tag)}</td><td>${t.n}</td><td>${Math.round(t.win_rate * 100)}%</td><td class="${cls(t.avg_pct)}">${pct(t.avg_pct, 2)}</td></tr>`).join("")}</tbody></table><div class="muted" style="margin-top:6px">Judge a kind of trade only after about 20 of them.</div>` : "Tag your closed trades with 📝 to see which kind of trade wins for you.";
    $("#pt").querySelectorAll("[data-jn]").forEach(b => b.onclick = () => { const id = b.dataset.jn, e = jd.entries[id] || {}, cell = b.closest("tr");
      if (cell.nextElementSibling && cell.nextElementSibling.classList.contains("jrow")) { cell.nextElementSibling.remove(); return; }
      const tr = document.createElement("tr"); tr.className = "jrow"; tr.innerHTML = `<td colspan="9"><div class="row"><select id="jt${id}"><option value="">Kind of trade…</option>${jd.tags.map(t => `<option ${e.tag == t ? "selected" : ""}>${t}</option>`).join("")}</select><input id="jx${id}" style="flex:1" placeholder="What did you learn?" maxlength="300" value="${esc(e.note || "")}"><button id="jb${id}">Save</button></div></td>`; cell.after(tr);
      $("#jb" + id).onclick = async () => { try { await api("/api/journal/set", {id, tag: $("#jt" + id).value, note: $("#jx" + id).value}); toast("Saved", "Journal updated."); draw(); } catch (x) { toast("Could not save", x.message); } }; });
  }
  async function draw() { rows = (await api("/api/positions")).rows; jd = await api("/api/journal"); const gd = await api("/api/guard");
    $("#pguard").innerHTML = gd.blocked ? `<div class="note" style="margin-bottom:10px">🛑 ${gd.reasons.map(esc).join(" ")} NAXIS shows AVOID until this clears.</div>` : (gd.settings.loss_limit_inr > 0 || gd.settings.max_open > 0 ? `<div class="muted" style="margin-bottom:8px">Risk guard: ${gd.open}${gd.settings.max_open ? "/" + gd.settings.max_open : ""} open · today ${gd.pnl_today_inr >= 0 ? "+" : "-"}₹${Math.abs(Math.round(gd.pnl_today_inr)).toLocaleString()}${gd.settings.loss_limit_inr ? " of -₹" + Math.round(gd.settings.loss_limit_inr).toLocaleString() + " limit" : ""}</div>` : "");
    summary(); if (!document.querySelector(".sellin") && !document.querySelector(".jrow")) { table(); journalBlock(); } }
  await draw(); setTimer(draw, 6000);
}

// ------------------------------------------------------------------ drawing helper for several lines
function drawLines(cv, series, opts = {}) {
  const k = cv.getBoundingClientRect().width / (cv.clientWidth || 1) || 1, dpr = (window.devicePixelRatio || 1) * k, W = cv.clientWidth, H = cv.clientHeight; cv.width = W * dpr; cv.height = H * dpr;
  const c = cv.getContext("2d"); c.setTransform(dpr, 0, 0, dpr, 0, 0); c.clearRect(0, 0, W, H); c.font = "11px system-ui,sans-serif";
  const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim(), all = series.flatMap(s => s.pts);
  if (all.length < 2) { c.fillStyle = css("--chart-txt"); c.fillText(opts.empty || "Not enough data yet.", 12, 24); return; }
  const xs = all.map(p => p[0]), ys = all.map(p => p[1]), x0 = Math.min(...xs), x1 = Math.max(...xs), lo = Math.min(0, ...ys), hi = Math.max(0, ...ys), pad = (hi - lo) * .1 || 1;
  const x = t => 8 + (t - x0) / ((x1 - x0) || 1) * (W - 66), y = v => H - 18 - (v - lo + pad) / (hi - lo + 2 * pad) * (H - 30);
  c.strokeStyle = css("--chart-grid"); c.beginPath(); c.moveTo(0, y(0)); c.lineTo(W - 56, y(0)); c.stroke();
  series.forEach(s => { if (s.pts.length < 2) return; c.beginPath(); s.pts.forEach((p, i) => i ? c.lineTo(x(p[0]), y(p[1])) : c.moveTo(x(p[0]), y(p[1]))); c.strokeStyle = s.color; c.lineWidth = 2; c.stroke(); c.lineWidth = 1;
    const l = s.pts[s.pts.length - 1]; c.fillStyle = s.color; c.fillText((opts.fmt || (v => v.toFixed(1) + "%"))(l[1]), W - 54, y(l[1]) + 4); });
  c.fillStyle = css("--chart-txt"); c.fillText(new Date(x0 * 1000).toLocaleDateString([], {day: "numeric", month: "short"}), 8, H - 3); c.fillText(new Date(x1 * 1000).toLocaleDateString([], {day: "numeric", month: "short"}), W - 118, H - 3);
}
const SERIES_COL = ["#1a8fd8", "#f5a623", "#8e5cf0", "#22b573"];

async function pageScanner() {
  const OPS = [[">=", "at least"], ["<=", "at most"], ["==", "is"]];
  let F = {}, conds = [{field: "change_24h", op: ">=", value: "3"}];
  const PRE = {"Oversold bounce": [["rsi", "<=", "35"], ["vol_ratio", ">=", "1.5"]], "Strong momentum": [["gain_5m", ">=", "1"], ["ob_ratio", ">=", "0.55"], ["spread", "<=", "0.5"]], "High volume movers": [["volume_usd", ">=", "1000000"], ["change_24h", ">=", "5"]], "Quiet and tight": [["spread", "<=", "0.2"], ["volume_usd", ">=", "500000"]]};
  $("#view").innerHTML = `<h1>Scanner</h1><div class="sub">Pick conditions and see which coins match right now. Save a filter and NAXIS alerts you when a new coin starts matching.</div>
  <div class="card"><div class="row" id="spre"></div><div id="sconds" style="margin-top:10px"></div><div class="row" style="margin-top:8px"><button class="ghost" id="sadd">＋ Condition</button><button id="srun">Run scanner</button></div>
  <div class="row" style="margin-top:10px"><input id="sname" placeholder="Name this filter" size="18"><label class="muted"><input type="checkbox" id="salert" checked> Alert me on new matches</label><button class="ghost" id="ssave">Save filter</button></div></div>
  <div class="grid two" style="margin-top:14px"><div class="card"><h2>Matches <span class="muted" id="scount"></span></h2><div class="tablewrap" style="max-height:50vh"><table><thead><tr><th>Coin</th><th>Price</th><th>24h</th><th>Volume</th><th>Spread</th><th>RSI</th><th>Score</th></tr></thead><tbody id="srows"></tbody></table></div></div>
  <div class="card"><h2>Saved filters</h2><div id="sfil"></div></div></div>`;
  const conds2 = () => conds.map(c => ({field: c.field, op: c.op, value: c.field == "trend" ? String(c.value).toUpperCase() : c.value}));
  function drawConds() {
    $("#sconds").innerHTML = conds.map((c, i) => `<div class="row" style="margin-bottom:6px"><select data-f="${i}">${Object.entries(F).map(([k, l]) => `<option value="${k}" ${c.field == k ? "selected" : ""}>${l}</option>`).join("")}</select><select data-o="${i}">${OPS.map(([o, l]) => `<option value="${o}" ${c.op == o ? "selected" : ""}>${l}</option>`).join("")}</select><input data-v="${i}" size="9" inputmode="decimal" value="${esc(c.value)}"><button class="ghost" data-x="${i}">✕</button></div>`).join("");
    $("#sconds").querySelectorAll("[data-f]").forEach(e => e.onchange = () => { conds[+e.dataset.f].field = e.value; }); $("#sconds").querySelectorAll("[data-o]").forEach(e => e.onchange = () => { conds[+e.dataset.o].op = e.value; });
    $("#sconds").querySelectorAll("[data-v]").forEach(e => e.oninput = () => { conds[+e.dataset.v].value = e.value; }); $("#sconds").querySelectorAll("[data-x]").forEach(e => e.onclick = () => { conds.splice(+e.dataset.x, 1); drawConds(); });
  }
  async function run() { try { const d = await api("/api/scan?conds=" + encodeURIComponent(JSON.stringify(conds2()))); $("#scount").textContent = d.rows.length + " coins";
    $("#srows").innerHTML = d.rows.map(r => `<tr class="click" onclick="location.hash='#/coin/${r.symbol}'"><td>${coinCell(r.symbol)}</td><td>${pxs(r.symbol, r.price)}</td><td class="${cls(r.change_24h)}">${pct(r.change_24h, 1)}</td><td>${vols(r.symbol, r.volume_usd * (r.symbol.endsWith("INR") ? (fx.rate || 1) : 1))}</td><td>${r.spread == null ? "–" : r.spread.toFixed(2) + "%"}</td><td>${r.rsi == null ? "–" : Math.round(r.rsi)}</td><td>${r.score == null ? "–" : Math.round(r.score)}</td></tr>`).join("") || "<tr><td colspan=7 class='muted'>Nothing matches right now.</td></tr>"; } catch (e) { toast("Check the filter", e.message); } }
  async function filters() { const d = await api("/api/filters"); $("#sfil").innerHTML = d.rows.map(f => `<div class="alrow"><span><b>${esc(f.name)}</b><div class="muted">${f.conds.map(c => esc((F[c.field] || c.field) + " " + c.op + " " + c.value)).join(" · ")}</div></span><span class="row"><button class="ghost" data-run="${f.id}">Run</button><button class="ghost ${f.alert ? "on" : ""}" data-al="${f.id}" data-on="${f.alert}">${f.alert ? "🔔 on" : "🔕 off"}</button><button class="ghost" data-del="${f.id}">✕</button></span></div>`).join("") || "<div class='muted'>No saved filters yet.</div>";
    $("#sfil").querySelectorAll("[data-run]").forEach(b => b.onclick = () => { conds = d.rows.find(f => f.id == b.dataset.run).conds.map(c => Object.assign({}, c)); drawConds(); run(); });
    $("#sfil").querySelectorAll("[data-al]").forEach(b => b.onclick = async () => { await api("/api/filters/alert", {id: b.dataset.al, on: b.dataset.on == "1" ? 0 : 1}); filters(); });
    $("#sfil").querySelectorAll("[data-del]").forEach(b => b.onclick = async () => { await api("/api/filters/delete", {id: b.dataset.del}); filters(); }); }
  const d0 = await api("/api/filters"); F = d0.fields;
  $("#spre").innerHTML = Object.keys(PRE).map(n => `<button class="chip" data-p="${n}">${n}</button>`).join("");
  $("#spre").querySelectorAll("[data-p]").forEach(b => b.onclick = () => { conds = PRE[b.dataset.p].map(([f, o, v]) => ({field: f, op: o, value: v})); drawConds(); run(); });
  $("#sadd").onclick = () => { conds.push({field: "rsi", op: "<=", value: "35"}); drawConds(); }; $("#srun").onclick = run;
  $("#ssave").onclick = async () => { try { await api("/api/filters/add", {name: $("#sname").value || "My filter", conds: conds2(), alert: $("#salert").checked}); toast("Saved", "The filter is saved."); filters(); } catch (e) { toast("Could not save", e.message); } };
  drawConds(); filters(); run(); setTimer(run, 15000);
}

async function pageCompare() {
  let list = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]; try { list = JSON.parse(localStorage.getItem("naxis_cmp") || "null") || list; } catch (e) { /* defaults */ }
  $("#view").innerHTML = `<h1>Compare coins</h1><div class="sub">Each coin's price change over the last 24 hours on one chart, so you can see which is stronger. Correlation shows how closely a coin follows Bitcoin (1 = moves the same way, 0 = independent).</div>
  <div class="card"><div class="row"><input id="c1" size="11"><input id="c2" size="11"><input id="c3" size="11"><input id="c4" size="11" placeholder="optional"><button id="cgo">Compare</button></div><canvas id="ccv" class="pcv" style="height:260px;margin-top:10px"></canvas><div id="cleg" class="row" style="margin-top:8px"></div></div>`;
  list.forEach((v, i) => { $("#c" + (i + 1)).value = v; });
  async function go() { const syms = [1, 2, 3, 4].map(i => $("#c" + i).value.trim().toUpperCase()).filter(Boolean); try { localStorage.setItem("naxis_cmp", JSON.stringify(syms)); } catch (e) { /* blocked */ }
    const d = await api("/api/compare?symbols=" + encodeURIComponent(syms.join(","))); drawLines($("#ccv"), d.rows.map((r, i) => ({pts: r.series, color: SERIES_COL[i % 4]})), {empty: "Not enough candles for these coins yet."});
    $("#cleg").innerHTML = d.rows.map((r, i) => `<span class="hc"><i style="color:${SERIES_COL[i % 4]}">●</i><b>${esc(r.symbol)}</b><b class="${cls(r.change)}">${r.change == null ? "–" : pct(r.change, 2)}</b><i>vs BTC</i><b>${r.corr_btc == null ? "–" : r.corr_btc.toFixed(2)}</b></span>`).join(""); }
  $("#cgo").onclick = go; await go(); setTimer(go, 30000);
}

async function pageTrader() {
  const inr = v => (v < 0 ? "-" : "") + "₹" + Math.abs(v).toLocaleString(undefined, {maximumFractionDigits: 0});
  $("#view").innerHTML = `<h1>NAXIS Trader</h1><div class="sub">An AI that practises on paper all day, learns what really worked, and takes an exam you set. Only if it passes and you approve does it tell you what to buy and sell. It never trades your money: you follow its signals by hand.</div><div id="tr"></div>`;
  let editing = false;
  async function draw() {
    const d = await api("/api/agent"), ex = d.exam, st = d.settings, m = ex.metrics;
    const TXT = {collecting: `Collecting data. It needs about 300 judged observations before it can learn anything (${ex.labeled} so far). It watches the top coins every 10 minutes and follows each one to see what happened.`, learning: "Learning and practising on paper. It has not passed your exam yet.", ready: "🎓 It passed your exam! Review the results below. If you approve, it starts sending setup and exit awareness alerts.", live: "Awareness alerts are ON. You get a setup alert when it opens a paper position, and an exit alert when it closes. You decide whether to act.", paused: "⏸ Paused: " + (st.pause_reason || "") };
    const BADGE = {collecting: "COLLECTING", learning: "LEARNING", ready: "PASSED", live: "LIVE SIGNALS", paused: "PAUSED"};
    const nowTrade = d.open.length ? d.open.map(t => `<div class="mrow"><b>${esc(t.symbol)}</b><span class="muted">in at ${pxs(t.symbol, t.entry)} · stop ${pxs(t.symbol, t.stop)} · target ${pxs(t.symbol, t.target)}</span><span class="lchip caution">HOLD / WAIT</span><span class="muted mr-end">${ago(t.ts)}</span></div>`).join("") : `<div class="mrow"><span class="lchip caution">WAIT</span><span class="muted">${ex.rules ? "No coin matches a trusted rule right now." : "No trusted rule yet, so it is not trading."}</span></div>`;
    $("#tr").innerHTML = `<div class="card trhead ${ex.state}"><div class="row" style="justify-content:space-between;align-items:center"><div><span class="trbadge ${ex.state}">${BADGE[ex.state]}</span><div style="margin-top:8px">${esc(TXT[ex.state])}</div></div>
      <div class="row">${ex.state == "ready" ? '<button id="tap">Approve signals</button>' : ""}${ex.state == "paused" ? '<button id="tres">Resume</button>' : ""}${(ex.state == "live" || ex.state == "paused") ? '<button class="ghost" id="trev">Turn signals off</button>' : ""}</div></div>
      ${d.stale ? '<div class="note" style="margin-top:8px">Prices look stale, so it is not opening new trades.</div>' : ""}</div>
    <div class="grid two" style="margin-top:14px"><div class="card"><h2>The exam (pass marks are yours)</h2>${ex.criteria.map(c => `<div class="chk ${c.ok ? "ok" : "bad"}"><i>${c.ok ? "✔" : "✖"}</i><div><b>${esc(c.label)}</b><div class="muted">now ${c.value == null ? "–" : c.value} · needs ${esc(c.need)}</div></div></div>`).join("")}
      <div class="muted" style="margin-top:8px">All of them must pass. Random entries win about ${Math.round(d.obs.judged ? d.obs.up_a / d.obs.judged * 100 : 0)}% on the 1-hour style; you need about ${Math.round(d.breakeven_a)}% just to cover fees, GST and TDS.</div></div>
    <div class="card"><h2>Right now</h2>${nowTrade}<h2 style="margin-top:14px">Paper wallet</h2><div class="tiles">${[["Equity", inr(d.equity), cls(d.equity - st.wallet)], ["Return", pct(m.ret, 2), cls(m.ret)], ["Trades", m.n, ""], ["Win rate", m.win == null ? "–" : Math.round(m.win * 100) + "%", ""], ["Profit factor", m.pf == null ? "–" : m.pf.toFixed(2), ""], ["Worst drop", m.dd.toFixed(1) + "%", ""]].map(([t, v, c]) => `<div class="tile"><span>${t}</span><b class="${c}">${v}</b></div>`).join("")}</div><canvas id="trcv" class="pcv" style="margin-top:10px"></canvas></div></div>
    <div class="card" style="margin-top:14px"><h2>What it has learned</h2><div class="muted">${d.obs.total} observations, ${d.obs.judged} judged, ${d.rules.length} trusted rule${d.rules.length == 1 ? "" : "s"}, ${d.probation.length} on probation, ${d.dropped} dropped. A rule is trusted only if it was profitable on older data and still on newer data it never used to find the rule.</div>
      ${d.probation.map(r => `<div class="chk warn"><i>⏳</i><div><b>${esc(r.text)}</b><div class="muted">On probation: ${r.fwd_n || 0} of ${d.fwd_min} new cases seen so far${r.fwd_avg == null ? "" : ", average " + pct(r.fwd_avg * 100, 2)}. It may only trade after it wins on new cases it never saw. Found earlier: ${r.n} separate cases, ${Math.round(r.win_rate * 100)}% won.</div></div></div>`).join("")}${d.rules.map(r => `<div class="chk ok"><i>✔</i><div><b>${esc(r.text)}</b><div class="muted">${esc(d.configs[r.cfg].label)} · found in ${r.n} separate cases: ${Math.round(r.win_rate * 100)}% won, average ${pct(r.avg_net * 100, 2)} · on newer data ${r.val_n} cases, ${Math.round(r.val_win * 100)}% won, average ${pct(r.val_avg * 100, 2)}</div></div></div>`).join("") || "<div class='muted' style='margin-top:8px'>Nothing has passed yet. That is a normal and honest answer: most patterns are luck, and fees (about 2.2%) make small edges disappear.</div>"}</div>
    <div class="card" style="margin-top:14px"><h2>Awareness alerts</h2>${d.signals.map(s => `<div class="mrow"><span class="lchip ${s.action == "BUY" ? "go" : s.action == "SELL" ? "avoid" : "caution"}">${s.action == "BUY" ? "Setup" : s.action == "SELL" ? "Exit" : s.action}</span><span class="setwhy" style="white-space:normal">${esc(fx.mode == "INR" ? atext({message: s.text, symbol: s.symbol}) : s.text)}</span><span class="muted mr-end">${ago(s.ts)}</span>${s.action == "BUY" && !s.followed ? `<button class="ghost" data-fol="${s.id}">I acted on this</button>` : s.followed ? '<span class="muted">acted on</span>' : ""}</div>`).join("") || "<div class='muted'>No awareness alerts yet. These appear only after you approve the Trader.</div>"}</div>
    <div class="card" style="margin-top:14px"><div class="row" style="justify-content:space-between"><h2>Settings</h2><button class="ghost" id="tset">${editing ? "Hide" : "Show"}</button></div>${editing ? `<div class="muted" style="margin-bottom:8px">Your own money for sizing the signals (rupees) and how much of it you accept losing on one trade. The paper wallet and pass marks are below.</div>
      <div class="row"><label class="muted">Your budget ₹ <input id="u1" size="9" value="${st.user_budget}"></label><label class="muted">Risk % per trade <input id="u2" size="4" value="${st.user_risk}"></label><label class="muted">Paper wallet ₹ <input id="u3" size="9" value="${st.wallet}"></label><label class="muted">Max open <input id="u4" size="3" value="${st.max_open}"></label></div>
      <div class="row" style="margin-top:8px"><label class="muted">Min trades <input id="e1" size="4" value="${st.min_trades}"></label><label class="muted">Min days <input id="e2" size="3" value="${st.min_days}"></label><label class="muted">Min profit factor <input id="e3" size="4" value="${st.min_pf}"></label><label class="muted">Max drop % <input id="e4" size="4" value="${st.max_dd}"></label><label class="muted">Min edge % <input id="e5" size="4" value="${st.min_edge}"></label><label class="muted">Moods <input id="e6" size="3" value="${st.min_moods}"></label></div>
      <div class="row" style="margin-top:8px"><label class="row"><input type="checkbox" id="u5" ${st.on ? "checked" : ""}> Paper trading on</label><button id="tsave">Save</button></div>` : ""}</div>
    <div class="muted" style="margin:10px 4px">NAXIS Trader is a statistics engine, not magic. Learning from the past can find patterns that do not repeat, and trading always risks loss. Signals are not advice. NAXIS never places orders and never touches your money. Start small if you follow it.</div>`;
    drawLines($("#trcv"), [{pts: d.curve.map((p, i) => [p[0] || (d.curve[1] ? d.curve[1][0] - 60 : 0), p[1]]), color: d.equity >= st.wallet ? "#22b573" : "#ef4a5b"}], {empty: "The wallet curve starts after its first closed trade.", fmt: v => "₹" + Math.round(v).toLocaleString()});
    const act = (id, url, msg) => { const b = $(id); if (b) b.onclick = async () => { try { await api(url, {}); toast(msg, ""); draw(); } catch (e) { toast("Not possible", e.message); } }; };
    act("#tap", "/api/agent/approve", "Approved: signals are on"); act("#tres", "/api/agent/resume", "Resumed"); act("#trev", "/api/agent/revoke", "Signals are off");
    $("#tset").onclick = () => { editing = !editing; draw(); };
    if ($("#tsave")) $("#tsave").onclick = async () => { try { await api("/api/agent/settings", {user_budget: $("#u1").value, user_risk: $("#u2").value, wallet: $("#u3").value, max_open: $("#u4").value, min_trades: $("#e1").value, min_days: $("#e2").value, min_pf: $("#e3").value, max_dd: $("#e4").value, min_edge: $("#e5").value, min_moods: $("#e6").value, on: $("#u5").checked ? 1 : 0}); toast("Saved", ""); editing = false; draw(); } catch (e) { toast("Could not save", e.message); } };
    document.querySelectorAll("[data-fol]").forEach(b => b.onclick = async () => { try { await api("/api/agent/followed", {id: b.dataset.fol}); toast("Added to Portfolio", "Your real result will be compared with the paper trader."); draw(); } catch (e) { toast("Set your budget first", e.message); } });
  }
  await draw(); setTimer(() => { if (!editing) draw(); }, 15000);
}

async function pageLab() {
  $("#view").innerHTML = `<h1>Lab: test and practise</h1><div class="sub">Find out what works before it costs you anything. Backtest replays a rule on saved history, the auto paper account practises with pretend money, and calibration checks whether NAXIS's percentages can be trusted.</div>
  <div class="card tabcard labcard" id="ltab"><div class="tabs"><button data-t="bt">Backtest</button><button data-t="auto">Auto paper account</button><button data-t="cal">Calibration</button></div>
  <div class="tabpane" data-p="bt"><div class="row"><select id="bs"><option value="momentum">Momentum rule (your alerts)</option><option value="sweep">Liquidity sweep reclaim</option><option value="oversold">Oversold bounce (RSI)</option></select><label class="muted">Gain % <input id="bg" size="4" value="2"></label><label class="muted">in minutes <select id="bw"><option>5</option><option>10</option><option>15</option></select></label><label class="muted">Coins <select id="bc"><option>10</option><option selected>30</option><option>60</option></select></label><button id="brun">Run backtest</button></div>
    <div class="muted" style="margin:6px 0">Uses the 5-minute candles saved in NAXIS (Learning, Download history loads more). Every signal is judged: +4% before -2% within 60 minutes, fees counted.</div><div id="bres"></div></div>
  <div class="tabpane" data-p="auto"><div id="ares"></div></div>
  <div class="tabpane" data-p="cal"><div class="row"><select id="cs2"><option value="model">Model</option><option value="flow">Flow</option><option value="baseline">Baseline</option></select></div><div id="cres" style="margin-top:8px"></div></div></div>`;
  tabify($("#ltab"), "lab");
  const inr = v => (v < 0 ? "-" : "") + "₹" + Math.abs(v).toLocaleString(undefined, {maximumFractionDigits: 0});
  $("#brun").onclick = async () => { const b = $("#brun"); b.disabled = true; b.textContent = "Running…"; $("#bres").innerHTML = "<div class='skel' style='height:80px'></div>";
    try { const r = await api(`/api/backtest?strategy=${$("#bs").value}&gain=${$("#bg").value}&window=${$("#bw").value}&coins=${$("#bc").value}`);
      $("#bres").innerHTML = `<div class="tiles">${[["Trades", r.trades, ""], ["Win rate", r.win_rate == null ? "–" : Math.round(r.win_rate * 100) + "%", ""], ["Average per trade", r.avg_net_pct == null ? "–" : pct(r.avg_net_pct, 2), cls(r.avg_net_pct)], ["Profit factor", r.profit_factor == null ? "–" : r.profit_factor.toFixed(2), ""], ["Longest losing run", r.max_losing_streak, ""], ["Hit / stop / timeout", r.up + " / " + r.down + " / " + r.expired, ""]].map(([t, v, c]) => `<div class="tile"><span>${t}</span><b class="${c}">${v}</b></div>`).join("")}</div>
        <canvas id="bcv" class="pcv" style="margin-top:10px"></canvas><div class="muted">Cumulative result of every trade in order, in percent after fees.</div>${r.warnings.map(w => `<div class="note" style="margin-top:8px">${esc(w)}</div>`).join("")}
        ${r.best.length ? `<div class="muted" style="margin-top:8px">Best coins: ${r.best.map(x => esc(x.symbol) + " " + pct(x.avg, 1) + " (" + x.n + ")").join(", ")}${r.worst.length ? " · Worst: " + r.worst.map(x => esc(x.symbol) + " " + pct(x.avg, 1) + " (" + x.n + ")").join(", ") : ""}</div>` : ""}`;
      drawLines($("#bcv"), [{pts: r.curve, color: r.avg_net_pct >= 0 ? "#22b573" : "#ef4a5b"}], {empty: "No trades were found for this rule.", fmt: v => v.toFixed(0) + "%"});
    } catch (e) { $("#bres").innerHTML = `<div class="note">${esc(e.message)}</div>`; } b.disabled = false; b.textContent = "Run backtest"; };
  async function auto() { const a = await api("/api/auto"), st = a.settings;
    $("#ares").innerHTML = `<div class="muted" style="margin-bottom:8px">A pretend wallet that follows the signals you choose, sizes each trade by your risk %, and counts fees. Nothing touches an exchange. Judge a rule here for weeks before trusting it with real money.</div>
      <div class="row"><label class="row"><input type="checkbox" id="aon" ${st.on ? "checked" : ""}> Account on</label><label class="muted">Start ₹ <input id="ast" size="8" value="${st.start}"></label><label class="muted">Risk % per trade <input id="arp" size="4" value="${st.risk_pct}"></label><label class="muted">Follow <select id="aso"><option value="momentum">Momentum alerts</option><option value="setups">GO setups</option><option value="both">Both</option></select></label>
      <label class="muted">Stop % <input id="asp" size="4" value="${st.stop_pct}"></label><label class="muted">Target % <input id="atp" size="4" value="${st.target_pct}"></label><button id="asv">Save</button></div>
      <div class="tiles" style="margin-top:10px">${[["Equity", inr(a.equity), cls(a.equity - a.start)], ["Return", pct(a.return_pct, 2), cls(a.return_pct)], ["Closed trades", a.trades, ""], ["Win rate", a.win_rate == null ? "–" : Math.round(a.win_rate * 100) + "%", ""], ["Average trade", a.avg_pnl == null ? "–" : inr(a.avg_pnl), cls(a.avg_pnl)], ["Open now", a.open.length, ""]].map(([t, v, c]) => `<div class="tile"><span>${t}</span><b class="${c}">${v}</b></div>`).join("")}</div>
      <canvas id="acv" class="pcv" style="margin-top:10px"></canvas>
      <h3>Open trades</h3>${a.open.map(t => `<div class="mrow"><b>${esc(t.symbol)}</b><span class="muted">in at ${pxs(t.symbol, t.entry)} · stop ${pxs(t.symbol, t.stop)} · target ${pxs(t.symbol, t.target)}</span><span class="muted mr-end">${ago(t.ts)}</span></div>`).join("") || "<div class='muted'>None.</div>"}
      <h3>Recent trades</h3>${a.recent.map(t => `<div class="mrow"><b>${esc(t.symbol)}</b><span class="${cls(t.pnl)}">${inr(t.pnl)}</span><span class="muted">${esc(t.source)}</span><span class="muted mr-end">${ago(t.exit_ts)}</span></div>`).join("") || "<div class='muted'>No closed trades yet.</div>"}`;
    $("#aso").value = st.source; drawLines($("#acv"), [{pts: a.curve.map(p => [p[0] || (a.curve[1] ? a.curve[1][0] - 60 : 0), p[1]]), color: a.equity >= a.start ? "#22b573" : "#ef4a5b"}], {empty: "The equity curve starts after the first closed trade.", fmt: v => "₹" + Math.round(v).toLocaleString()});
    $("#asv").onclick = async () => { try { await api("/api/auto/settings", {on: $("#aon").checked ? 1 : 0, start: $("#ast").value, risk_pct: $("#arp").value, source: $("#aso").value, stop_pct: $("#asp").value, target_pct: $("#atp").value}); toast("Saved", "Auto paper account updated."); auto(); } catch (e) { toast("Could not save", e.message); } }; }
  async function cal() { const c = await api("/api/calibration?source=" + $("#cs2").value);
    $("#cres").innerHTML = `<div class="muted">${c.n} judged predictions. ${esc(c.verdict)}${c.brier != null ? " Brier score " + c.brier.toFixed(3) + " (lower is better, 0.25 is a coin toss)." : ""}</div><table style="margin-top:8px"><thead><tr><th>NAXIS said</th><th>Predictions</th><th>Really reached +4% first</th><th></th></tr></thead><tbody>${c.bins.filter(b => b.n).map(b => `<tr><td>${Math.round(b.lo * 100)}-${Math.round(b.hi * 100)}%</td><td>${b.n}</td><td>${Math.round(b.actual * 100)}%</td><td><div class="split" style="width:120px"><i class="${b.actual >= b.pred ? "g" : "r"}" style="width:${Math.round(b.actual * 100)}%"></i></div></td></tr>`).join("") || "<tr><td colspan=4 class='muted'>No judged predictions yet.</td></tr>"}</tbody></table><div class="muted" style="margin-top:8px">If the middle column is close to what NAXIS said, the percentages are honest. Far apart means they are not.</div>`; }
  $("#cs2").onchange = cal; auto(); cal();
}

async function pageNotif() {
  $("#view").innerHTML = `<h1>Notifications</h1><div class="sub">You decide how every kind of alert behaves. <b>Loud</b> = pop-up and phone notification. <b>Silent</b> = saved in Alerts, with no pop-up and no sound. <b>Off</b> = not created at all.</div><div id="nf"></div>`;
  const save = async b => { try { await api("/api/notif", b); } catch (e) { toast("Could not save", e.message); } draw(); await loadSound(); };
  async function draw() {
    const n = await api("/api/notif"), snd = n.sound;
    $("#nf").innerHTML = `<div class="card"><h2>Sound (no beeping, ever)</h2><div class="muted" style="margin-bottom:8px">Alerts never use a sharp beep. At most one soft sound or buzz is played every 30 seconds, even when many alerts arrive together.</div>
      <div class="row"><label class="muted">Phone notification <select id="sp"><option value="soft">Soft (your phone's own tone)</option><option value="vibrate">Vibrate only</option><option value="silent">Silent</option></select></label>
      <label class="muted">Sound inside the app <select id="sa"><option value="off">Off</option><option value="soft">Soft chime</option></select></label>
      <label class="muted">Opening sound <select id="ss"><option value="off">Off</option><option value="soft">Gentle chime</option></select></label></div>
      <div class="muted" style="margin-top:6px">To pick a different phone tone: Android Settings, Apps, NAXIS, Notifications.</div><div class="row" style="margin-top:8px"><button class="ghost" id="ntest">Send a test notification</button></div></div>
    <div class="card" style="margin-top:14px"><h2>Focus mode</h2><label class="row"><input type="checkbox" id="nfo" ${n.focus ? "checked" : ""}> Only make noise for the coins I hold, watch or set alarms on. Everything else becomes silent (still saved in Alerts).</label>
      <div class="muted" style="margin:8px 0">Right now these coins make noise: <b>${n.focus_symbols.length ? n.focus_symbols.map(esc).join(", ") : "none yet (buy a coin in Portfolio, set an alarm, or watch a coin)"}</b>. Price alarms, the risk guard, the daily summary and Trader signals are never muted by focus mode.</div>
      <div class="row"><input id="npin" style="flex:1" placeholder="Extra coins to always hear about, e.g. SOLUSDT, BTCUSDT" value="${esc(n.pins)}"><button class="ghost" id="npsv">Save</button></div>
      <div class="row" style="margin-top:8px"><button class="ghost" id="pall">Everything loud</button><button class="ghost" id="pfoc">Only my coins</button><button class="ghost" id="psil">Everything silent</button></div></div>
    ${n.groups.map(g => `<div class="card" style="margin-top:14px"><h2>${esc(g.name)}</h2>${g.items.map(it => `<div class="nrow"><div><b>${esc(it.label)}</b><div class="muted">${esc(it.desc)}</div></div><div class="seg" data-k="${it.kind}">${[["on", "Loud"], ["silent", "Silent"], ["off", "Off"]].map(([m, l]) => `<button class="${it.mode == m ? "on" : ""}" data-m="${m}">${l}</button>`).join("")}</div></div>`).join("")}</div>`).join("")}
    <div class="muted" style="margin:10px 4px">Quiet hours, muted coins and the daily summary time are in Settings. Turning off an alarm or the risk guard means you will not be warned about your positions.</div>`;
    $("#sp").value = snd.phone; $("#sa").value = snd.app; $("#ss").value = snd.start;
    $("#sp").onchange = () => save({sound_phone: $("#sp").value}); $("#sa").onchange = () => { save({sound_app: $("#sa").value}); if ($("#sa").value == "soft") chime("alert"); }; $("#ss").onchange = () => { save({sound_start: $("#ss").value}); if ($("#ss").value == "soft") chime("start"); };
    $("#ntest").onclick = async () => { await api("/api/notif/test", {}); toast("Sent", "A test notification was created."); };
    $("#nfo").onchange = () => save({focus: $("#nfo").checked}); $("#npsv").onclick = () => save({pins: $("#npin").value});
    const all = m => { const modes = {}; n.groups.forEach(g => g.items.forEach(it => modes[it.kind] = m)); return modes; };
    $("#pall").onclick = () => save({modes: all("on"), focus: false}); $("#psil").onclick = () => save({modes: all("silent")}); $("#pfoc").onclick = () => save({modes: all("on"), focus: true});
    document.querySelectorAll(".seg").forEach(sg => sg.querySelectorAll("button").forEach(b => b.onclick = () => save({modes: {[sg.dataset.k]: b.dataset.m}})));
  }
  await draw();
}

async function pageTax() {
  let fy = "";
  $("#view").innerHTML = `<h1>Tax report (India)</h1><div class="sub">An estimate built from your closed positions in Portfolio. It is not tax advice: check it with a tax professional before filing. Amounts here are always in rupees.</div>
  <div class="row" style="margin-bottom:10px"><label class="muted">Financial year <select id="tfy"></select></label></div><div class="tiles" id="tsum"></div>
  <div class="card" style="margin-top:14px"><h2>Rules used (you can edit them)</h2><div class="row"><label class="muted">Tax % <input id="tr" size="5" inputmode="decimal"></label><label class="muted">Cess % <input id="tc" size="5" inputmode="decimal"></label><label class="muted">TDS % <input id="tdsr" size="5" inputmode="decimal"></label><button id="tsv">Save</button></div>
  <ul class="muted" style="margin:8px 0 0 18px;padding:0"><li>Each sale is taxed on its own gain at a flat rate, plus cess. Only the price you paid is deducted: fees and GST are not.</li><li>A loss on one sale cannot be set against gains from other sales or other income, and cannot be carried forward. So losses add nothing here.</li><li>The exchange deducts TDS on the sale value. It counts as tax already paid, so what you still owe is tax minus TDS (a negative number means TDS exceeded the tax).</li><li>Checked against India's rules for 2026 (30%, 1% TDS, unchanged by Budget 2026-27). Surcharge is not included. Edit the numbers above if the rules change.</li></ul></div>
  <div class="card" style="margin-top:14px"><h2>Sales in this year</h2><div class="tablewrap"><table><thead><tr><th>Sold on</th><th>Coin</th><th>Quantity</th><th>Cost ₹</th><th>Sale ₹</th><th>Gain ₹</th><th>Tax ₹</th></tr></thead><tbody id="trw"></tbody></table></div></div>
  <div class="card" style="margin-top:14px"><div class="row" style="justify-content:space-between"><h2>For your accountant</h2><button class="ghost" id="tcp">Copy</button></div><textarea id="tcsv" readonly rows="6" style="width:100%"></textarea></div>`;
  const inr = v => (v < 0 ? "-" : "") + "₹" + Math.abs(v).toLocaleString(undefined, {maximumFractionDigits: 2});
  async function draw() {
    const d = await api("/api/tax" + (fy ? "?fy=" + fy : "")), sm = d.summary; fy = d.fy;
    $("#tfy").innerHTML = (d.years.length ? d.years : [d.fy]).map(y => `<option ${y == d.fy ? "selected" : ""}>${y}</option>`).join("");
    $("#tsum").innerHTML = [["Sales value", inr(sm.sales), ""], ["Gains (taxable)", inr(sm.gains), "up"], ["Losses (not deductible)", inr(sm.losses), sm.losses < 0 ? "down" : ""], ["Tax incl. cess", inr(sm.tax), ""], ["TDS already deducted", inr(sm.tds), ""], [sm.net >= 0 ? "Still to pay" : "TDS above tax", inr(Math.abs(sm.net)), sm.net > 0 ? "down" : "up"]].map(([t, v, c]) => `<div class="tile"><span>${t}</span><b class="${c}">${v}</b></div>`).join("");
    if (!$("#tr").dataset.set) { $("#tr").value = d.settings.rate; $("#tc").value = d.settings.cess; $("#tdsr").value = d.settings.tds; $("#tr").dataset.set = 1; }
    $("#trw").innerHTML = d.rows.map(r => `<tr><td>${dstr(r.closed_ts)}</td><td>${esc(r.symbol)}${r.estimated ? ' <span class="tag warn" title="No saved USDT/INR rate for this trade, today\'s rate was used">est.</span>' : ""}</td><td>${num(r.qty, 6)}</td><td>${inr(r.buy_inr)}</td><td>${inr(r.sell_inr)}</td><td class="${cls(r.gain_inr)}">${inr(r.gain_inr)}</td><td>${inr(r.tax_inr)}</td></tr>`).join("") || "<tr><td colspan=7 class='muted'>No closed positions in this year yet. Sell a position in Portfolio to see it here.</td></tr>";
    const q = v => '"' + String(v).replace(/"/g, '""') + '"', iso = t => new Date(t * 1000).toISOString().slice(0, 10);
    $("#tcsv").value = "Date sold,Coin,Quantity,Date bought,Cost (INR),Sale value (INR),Gain (INR),Tax incl. cess (INR),TDS (INR),Rate saved at trade\n" + d.rows.map(r => [iso(r.closed_ts), q(r.symbol), r.qty, iso(r.opened_ts), r.buy_inr.toFixed(2), r.sell_inr.toFixed(2), r.gain_inr.toFixed(2), r.tax_inr.toFixed(2), r.tds_inr.toFixed(2), r.estimated ? "estimated" : "saved"].join(",")).join("\n");
    $("#tfy").onchange = () => { fy = $("#tfy").value; draw(); };
  }
  $("#tsv").onclick = async () => { try { await api("/api/tax/settings", {rate: $("#tr").value, cess: $("#tc").value, tds: $("#tdsr").value}); toast("Saved", "Tax rules updated."); draw(); } catch (e) { toast("Could not save", e.message); } };
  $("#tcp").onclick = async () => { const t = $("#tcsv"); try { await navigator.clipboard.writeText(t.value); } catch (e) { t.select(); document.execCommand("copy"); } toast("Copied", "Paste it into a spreadsheet or send it to your accountant."); };
  await draw(); setTimer(draw, 20000);
}

async function pagePredictions() {
  $("#view").innerHTML = `<h1>Predictions</h1><div class="sub">Every prediction is saved, then judged against what really happened. Judging takes up to 60 minutes.</div><div class="grid" id="ac"></div><div class="card" style="margin-top:14px"><h2>Calibration of the model (does 20% really mean 20%?)</h2><div id="cal"></div></div><div class="card" style="margin-top:14px"><h2>Recent predictions</h2><div class="tablewrap"><table><thead><tr><th>Time</th><th>Coin</th><th>Source</th><th>UP</th><th>DOWN</th><th>Neither</th><th>Said</th><th>Happened</th></tr></thead><tbody id="pr"></tbody></table></div></div>`;
  async function draw() {
    const a = await api("/api/accuracy");
    const card = (t, r) => `<div class="card"><h2>${t}</h2><div class="big">${r.n}</div><div class="muted">judged · ${r.pending} waiting<br>exact-label accuracy ${r.accuracy == null ? "–" : Math.round(r.accuracy * 100) + "%"}<br>strong UP signals ${r.up_signals}, right ${r.up_precision == null ? "–" : Math.round(r.up_precision * 100) + "%"}<br>avg net result per UP signal ${r.ev_net == null ? "–" : pct(r.ev_net * 100)}</div></div>`;
    $("#ac").innerHTML = card("Model", a.model) + card("Flow: model + order book + momentum", a.flow) + card("Baseline (no skill)", a.baseline);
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
  $("#view").innerHTML = `<h1>Settings and health</h1><div class="sub">Everything runs on this PC. Nothing leaves it except public market and news requests.</div><div class="grid" id="sprefs"></div><div class="grid" id="sg" style="margin-top:14px"></div>`;
  (async () => {
    const [p, g] = await Promise.all([api("/api/prefs"), api("/api/guard")]);
    if (!$("#sprefs")) return;
    $("#sprefs").innerHTML = `<div class="card"><h2>Quiet hours and mute</h2><div class="muted" style="margin-bottom:8px">During quiet hours and for muted coins, alerts are saved silently. Price alarms, stop-losses and risk guards always stay loud.</div>
      <div class="row"><label class="muted">Quiet from <input id="qs" type="time" value="${esc(p.quiet_start || "")}"></label><label class="muted">to <input id="qe" type="time" value="${esc(p.quiet_end || "")}"></label></div>
      <div class="row" style="margin-top:8px"><input id="mc" style="flex:1" placeholder="Muted coins, e.g. DOGEUSDT, SHIBUSDT" value="${esc(p.muted_coins || "")}"></div>
      <div class="row" style="margin-top:8px"><label class="muted">Daily summary at <input id="sm" type="time" value="${esc(p.summary_time || "")}"></label><button id="qsv">Save</button></div>${p.quiet_now ? '<div class="muted" style="margin-top:6px">Quiet hours are on right now.</div>' : ""}</div>
      <div class="card"><h2>Safe play (risk guard)</h2><div class="muted" style="margin-bottom:8px">NAXIS shows AVOID and warns when you reach these. 0 switches a limit off.</div>
      <div class="row"><label class="muted">Max open positions <input id="gm" size="4" value="${g.settings.max_open}"></label><label class="muted">Daily loss limit ₹ <input id="gl" size="8" value="${g.settings.loss_limit_inr}"></label><button id="gsv">Save</button></div>
      <div class="muted" style="margin-top:6px">Today: ${g.open} open, result ${g.pnl_today_inr >= 0 ? "+" : "-"}₹${Math.abs(Math.round(g.pnl_today_inr)).toLocaleString()}.${g.blocked ? " <b class='down'>" + esc(g.reasons.join(" ")) + "</b>" : ""}</div></div>
      <div class="card"><h2>Telegram (optional)</h2><div class="muted" style="margin-bottom:8px">Send important alerts to Telegram too. Make a bot with @BotFather, paste its token and your chat id. The token stays on this device.</div>
      <div class="row"><input id="tt" size="22" placeholder="${p.tg_has_token ? "Token saved (type to replace)" : "Bot token"}" type="password"><input id="tc2" size="12" placeholder="Chat id" value="${esc(p.tg_chat || "")}"></div>
      <div class="row" style="margin-top:8px"><button id="tsv2">Save</button><button class="ghost" id="ttest">Send test</button></div>${p.tg_error ? `<div class="note" style="margin-top:8px">Last error: ${esc(p.tg_error)}</div>` : ""}</div>
      <div class="card"><h2>Privacy</h2><label class="row"><input type="checkbox" id="phide" ${document.documentElement.classList.contains("hide-money") ? "checked" : ""}> Hide amounts (blurs profit, loss and values; also the 👁 button at the top)</label>
      <div class="row" style="margin-top:10px"><input id="pn" type="password" inputmode="numeric" placeholder="New PIN (4 to 8 digits)" size="16"><button id="pnset">${hasPin() ? "Change PIN" : "Set PIN"}</button>${hasPin() ? '<button class="ghost" id="pnoff">Remove PIN</button>' : ""}</div>
      <div class="muted" style="margin-top:6px">A PIN keeps casual viewers out of the app on this device. It is a convenience lock, not strong security.</div></div>`;
    $("#qsv").onclick = async () => { try { await api("/api/prefs", {quiet_start: $("#qs").value, quiet_end: $("#qe").value, muted_coins: $("#mc").value, summary_time: $("#sm").value}); toast("Saved", "Alert preferences saved."); } catch (e) { toast("Could not save", e.message); } };
    $("#gsv").onclick = async () => { try { await api("/api/guard/settings", {max_open: $("#gm").value, loss_limit_inr: $("#gl").value}); toast("Saved", "Risk guard updated."); } catch (e) { toast("Could not save", e.message); } };
    $("#tsv2").onclick = async () => { try { await api("/api/prefs", {tg_token: $("#tt").value, tg_chat: $("#tc2").value}); toast("Saved", "Telegram details saved."); } catch (e) { toast("Could not save", e.message); } };
    $("#ttest").onclick = async () => { try { await api("/api/telegram/test", {}); toast("Sent", "Check Telegram."); } catch (e) { toast("Telegram", e.message); } };
    $("#phide").onchange = e => setHide(e.target.checked);
    $("#pnset").onclick = async () => { const v = $("#pn").value.trim(); if (!/^\d{4,8}$/.test(v)) return toast("PIN", "Use 4 to 8 digits."); await setPin(v); toast("PIN set", "NAXIS will ask for it when it opens."); };
    if ($("#pnoff")) $("#pnoff").onclick = () => { try { localStorage.removeItem("naxis_pin"); } catch (e) { /* blocked */ } toast("PIN removed", ""); };
  })();
  async function draw() {
    const [h, s, lic, gem] = await Promise.all([api("/api/health"), api("/api/settings"), api("/api/license"), api("/api/gemini")]);
    const jobs = Object.entries(h.jobs).map(([k, v]) => `<tr><td>${k}</td><td class="${v.ok ? "up" : "down"}">${v.ok ? "ok" : "failing"}</td><td>${ago(v.ts)}</td><td class="muted">${esc(v.error || "")}</td></tr>`).join("") || "<tr><td colspan=4 class='muted'>Monitor not running (started with --no-monitor).</td></tr>";
    $("#sg").innerHTML = `<div class="card"><h2>Background jobs</h2><table><tbody>${jobs}</tbody></table></div>
    <div class="card"><h2>Data health</h2><div>Market data age: <b class="${h.data_age_sec != null && h.data_age_sec < 60 ? "up" : "down"}">${h.data_age_sec == null ? "no data" : h.data_age_sec + "s"}</b></div><div>Invalid rows rejected: ${h.rejected_rows}</div><div>Database: ${h.db_mb} MB · NAXIS memory: ${h.memory_mb} MB</div><div>Active model: ${h.active_model || "none"} · alert level ${h.alert_p_up == null ? "none" : h.alert_p_up}</div><h2 style="margin-top:12px">Recent problems</h2>${h.issues.map(i => `<div class="muted">${ago(i.ts)} ${esc(i.source)}: ${esc(i.detail)}</div>`).join("") || "<div class='muted'>None</div>"}</div>
    <div class="card"><h2>Watchlist</h2><div>${s.watchlist.map(w => `<span class="tag">${esc(w)}</span> `).join("") || "<span class='muted'>Empty. Use Watch on a coin page.</span>"}</div></div>
    <div class="card"><h2>Backups</h2><button id="bk">Back up the database now</button><div class="muted" style="margin-top:8px">${s.backups.map(esc).join("<br>") || "No backups yet. NAXIS makes one daily while running."}</div></div>
    <div class="card"><h2>License</h2>
      <div class="muted" style="margin-bottom:6px">This device's ID (send this to get a license key):</div>
      <div class="row"><code id="licdid" style="user-select:all;font-size:13px">${esc(lic.device_id)}</code><button class="ghost" id="liccopy">Copy</button></div>
      <div style="margin-top:10px">${lic.licensed ? '<span class="lchip go">Pro: licensed on this device</span>' : lic.trial_seconds_left > 0 ? `<span class="lchip caution">Free trial: ${Math.floor(lic.trial_seconds_left / 3600)}h ${Math.floor((lic.trial_seconds_left % 3600) / 60)}m left</span>` : '<span class="lchip avoid">Trial ended \u2014 paste a license key below</span>'}</div>
      ${lic.licensed ? '<div class="row" style="margin-top:10px"><button class="ghost" id="licoff">Remove license from this device</button></div>' : `<div class="row" style="margin-top:10px"><input id="lickey" style="flex:1" placeholder="Paste your license key"><button id="licon">Unlock</button></div>`}
    </div>
    <div class="card"><h2>Gemini second opinion</h2>
      <div class="muted" style="margin-bottom:8px">Optional. Bring your own free API key from aistudio.google.com &mdash; NAXIS never pays for or ships one, and every opinion it gives is scored against the baseline, same as everything else, on each coin's Analysis tab.</div>
      <div style="margin-bottom:8px">${gem.has_key ? '<span class="lchip go">Key saved</span>' : '<span class="lchip avoid">No key yet</span>'} <span class="muted">model: ${esc(gem.model)}</span></div>
      <div class="row"><input id="gemkey" style="flex:1" type="password" placeholder="${gem.has_key ? "Paste a new key to replace it" : "Paste your Gemini API key"}"><button class="ghost" id="gemsave">Save</button></div>
      <div class="row" style="margin-top:8px"><input id="gemmodel" style="flex:1" placeholder="Model name" value="${esc(gem.model)}"></div>
    </div>`;
    $("#bk").onclick = async () => { const r = await api("/api/backup", {}); toast("Backup saved", r.file); draw(); };
    $("#liccopy").onclick = () => { navigator.clipboard?.writeText(lic.device_id); toast("Copied", "Device ID copied."); };
    if ($("#licon")) $("#licon").onclick = async () => { try { await api("/api/license/activate", {key: $("#lickey").value}); toast("Unlocked", "License activated on this device."); draw(); } catch (e) { toast("Could not activate", e.message); } };
    if ($("#licoff")) $("#licoff").onclick = async () => { await api("/api/license/deactivate", {}); toast("Removed", "License removed from this device."); draw(); };
    $("#gemsave").onclick = async () => {
      try { await api("/api/gemini/key", {key: $("#gemkey").value, model: $("#gemmodel").value}); toast("Saved", "Gemini settings updated."); draw(); }
      catch (e) { toast("Could not save", e.message); }
    };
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
    $("#aa").innerHTML = d.active.map(a => `<div class="alrow"><span><a href="#/coin/${a.symbol}"><b>${esc(a.symbol)}</b></a> ${alarmText(a.symbol, a)}<div class="muted">set ${ago(a.created_ts)} at ${pxs(a.symbol, a.base_price)}${a.note ? " · " + esc(a.note) : ""}</div></span><button class="ghost" data-del="${a.id}">✕</button></div>`).join("") || "<div class='muted'>No active alarms.</div>";
    $("#aa").querySelectorAll("[data-del]").forEach(b => b.onclick = async () => { await api("/api/alarms/delete", {id: b.dataset.del}); draw(); });
    const hit = d.history.filter(a => a.status == "triggered").length; $("#asum").textContent = d.history.length ? hit + " hit · " + (d.history.length - hit) + " cancelled" : "";
    $("#at").innerHTML = d.history.map(a => a.status == "triggered" ? `<div class="alrow"><span>✅ <a href="#/coin/${a.symbol}"><b>${esc(a.symbol)}</b></a> ${(a.kind && a.kind != "level") ? alarmText(a.symbol, a) : (a.direction == "above" ? "rose to" : "fell to") + " <b>" + pxs(a.symbol, a.price) + "</b>"}<div class="muted">hit ${ago(a.triggered_ts)} at ${pxs(a.symbol, a.triggered_price)} · set ${dstr(a.created_ts)}</div></span><button class="ghost" data-del="${a.id}">✕</button></div>` :
      `<div class="alrow"><span>⛔ <a href="#/coin/${a.symbol}"><b>${esc(a.symbol)}</b></a> ${(a.kind && a.kind != "level") ? alarmText(a.symbol, a) : (a.direction == "above" ? "rise to" : "fall to") + " <b>" + pxs(a.symbol, a.price) + "</b>"}<div class="muted">cancelled ${ago(a.triggered_ts)} · set ${dstr(a.created_ts)}</div></span><button class="ghost" data-del="${a.id}">✕</button></div>`).join("") || "<div class='muted'>No history yet.</div>";
    $("#aclr").onclick = async () => { await api("/api/alarms/clear", {}); draw(); };
    $("#at").querySelectorAll("[data-del]").forEach(b => b.onclick = async () => { await api("/api/alarms/delete", {id: b.dataset.del}); draw(); });
  }
  await draw(); setTimer(draw, 8000);
}

// ------------------------------------------------------------------ privacy: hide amounts and PIN lock
function setHide(on) { document.documentElement.classList.toggle("hide-money", !!on); try { localStorage.setItem("naxis_hide", on ? "1" : "0"); } catch (e) { /* blocked */ } const e = $("#eye"); if (e) e.classList.toggle("on", !!on); const c = $("#phide"); if (c) c.checked = !!on; }
const hasPin = () => { try { return !!localStorage.getItem("naxis_pin"); } catch (e) { return false; } };
async function pinHash(t) { try { const b = new TextEncoder().encode("naxis:" + t), h = await crypto.subtle.digest("SHA-256", b); return [...new Uint8Array(h)].map(x => x.toString(16).padStart(2, "0")).join(""); } catch (e) { let h = 5381; for (const ch of "naxis:" + t) h = ((h << 5) + h + ch.charCodeAt(0)) >>> 0; return "x" + h; } }
async function setPin(v) { try { localStorage.setItem("naxis_pin", await pinHash(v)); } catch (e) { toast("Could not save the PIN", "This browser blocks storage."); } }
function lockNow() { if (!hasPin()) return; $("#lock").hidden = false; $("#lockin").value = ""; $("#lockmsg").textContent = ""; setTimeout(() => $("#lockin").focus(), 50); }
async function tryUnlock() { const h = await pinHash($("#lockin").value.trim()); let ok = false; try { ok = h === localStorage.getItem("naxis_pin"); } catch (e) { /* blocked */ } if (ok) { $("#lock").hidden = true; } else { $("#lockmsg").textContent = "Wrong PIN"; $("#lockin").value = ""; $("#lock .lockbox").classList.add("shake"); setTimeout(() => $("#lock .lockbox").classList.remove("shake"), 400); } }
let hiddenAt = 0; document.addEventListener("visibilitychange", () => { if (document.hidden) hiddenAt = Date.now(); else if (hiddenAt && Date.now() - hiddenAt > 120000) lockNow(); });
// ------------------------------------------------------------------ license: trial ended -> full-screen lock until a key is entered
async function checkLicense() {
  try {
    // The trial only spends time while this tab is actually visible -- a heartbeat IS the time being spent,
    // so this only fires when the person can see the app, never while it's backgrounded or just installed and idle.
    const lic = await api(document.visibilityState == "visible" ? "/api/license/heartbeat" : "/api/license");
    $("#plock").hidden = !!lic.pro;
    if (!lic.pro) $("#plockdid").textContent = lic.device_id;
  } catch (e) { /* if NAXIS itself is unreachable, poll() already shows that; don't also paywall-lock on a network hiccup */ }
}
$("#plockcopy").onclick = () => { navigator.clipboard?.writeText($("#plockdid").textContent); toast("Copied", "Device ID copied."); };
async function tryUnlockLicense() {
  $("#plockmsg").textContent = "Checking\u2026";
  try { await api("/api/license/activate", {key: $("#plockkey").value}); $("#plock").hidden = true; toast("Unlocked", "Thanks \u2014 NAXIS is licensed on this device."); }
  catch (e) { $("#plockmsg").textContent = e.message; $("#plock .lockbox").classList.add("shake"); setTimeout(() => $("#plock .lockbox").classList.remove("shake"), 400); }
}
$("#plockbtn").onclick = tryUnlockLicense; $("#plockkey").onkeydown = e => { if (e.key == "Enter") tryUnlockLicense(); };
// ------------------------------------------------------------------ ticker tape
async function loadTape() { try { const h = await api("/api/home"), items = h.gainers.slice(0, 6).concat(h.losers.slice(0, 6)); if (!items.length) return; const one = items.map(r => `<span class="tp"><b>${esc(r.symbol.replace(/(USDT|INR)$/, ""))}</b> ${pxs(r.symbol, r.price)} <i class="${cls(r.change_24h)}">${pct(r.change_24h, 1)}</i></span>`).join("");
  $("#tapein").innerHTML = `<span class="tp mood ${h.mood.regime}">${esc(h.mood.regime.toUpperCase())}</span>` + one + one; $("#tape").hidden = false; } catch (e) { /* tape is decoration */ } }
// ------------------------------------------------------------------ router and alerts
const pages = {home: pageHome, market: pageMarket, positions: pagePositions, heatmap: pageHeatmap, alarms: pageAlarms, momentum: pageMomentum, tax: pageTax, notif: pageNotif, scanner: pageScanner, trader: pageTrader, lab: pageLab, compare: pageCompare, predictions: pagePredictions, news: pageNews, learning: pageLearning, alerts: pageAlerts, settings: pageSettings};
async function route() {
  if (timer) clearInterval(timer);
  if (window.__obTimer) clearInterval(window.__obTimer);
  const parts = (location.hash || "#/home").slice(2).split("/"), name = parts[0] || "home";
  $("#view").className = ["home", "coin", "market", "heatmap"].includes(name) ? "fit" : "";
  document.querySelectorAll("nav a[data-r], .sheet a[data-r]").forEach(a => a.classList.toggle("on", a.dataset.r == name || (name == "coin" && a.dataset.r == "market")));
  const inMore = ["positions", "alarms", "tax", "notif", "scanner", "trader", "lab", "compare", "predictions", "news", "learning", "alerts", "settings"].includes(name); const bm = $("#bm"); if (bm) bm.classList.toggle("on", inMore);
  try { name == "coin" ? await pageCoin(decodeURIComponent(parts[1] || "")) : await (pages[name] || pageHome)(); }
  catch (e) { $("#view").innerHTML = "<div class='note'>Could not load this page: " + esc(e.message) + "</div>"; }
}
async function poll() {
  try {
    const [a, h] = await Promise.all([api("/api/alerts?unacked=1"), api("/api/health")]);
    { const bc = $("#bellcount"); if (bc) bc.textContent = a.rows.length; } $("#bell").className = "pill" + (a.rows.length ? " hot" : "");
    const age = h.data_age_sec; { const st = $("#stale"); if (st) { const bad = age == null || age >= 90; st.hidden = !bad; if (bad) st.textContent = age == null ? "⚠ No fresh prices yet. Alerts may be late." : "⚠ Prices are " + Math.round(age / 60) + " min old. Alerts and setups may be wrong until data returns."; } }
    $("#live").textContent = age == null ? "waiting for data" : age < 60 ? "LIVE · " + age + "s" : "STALE · " + Math.round(age / 60) + "m old"; $("#live").className = "pill " + (age != null && age < 60 ? "ok" : "bad");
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
  } catch (e) { $("#live").textContent = "offline"; $("#live").className = "pill bad"; const st = $("#stale"); if (st) { st.hidden = false; st.textContent = "⚠ Cannot reach NAXIS. Is it running? Alerts are paused."; } }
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
$("#eye").onclick = () => setHide(!document.documentElement.classList.contains("hide-money")); setHide(document.documentElement.classList.contains("hide-money"));
$("#lockbtn").onclick = tryUnlock; $("#lockin").onkeydown = e => { if (e.key == "Enter") tryUnlock(); }; $("#mlock").onclick = () => { $("#more").hidden = true; if (hasPin()) lockNow(); else toast("No PIN yet", "Set one in Settings, Privacy."); };
if (hasPin()) lockNow();
loadTape(); setInterval(loadTape, 30000);
loadSound().then(() => { if (SND.start == "soft") chime("start"); });
setTimeout(() => { const sp = $("#splash"); if (sp) { sp.classList.add("hide"); setTimeout(() => sp.remove(), 700); } }, 1700);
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
checkLicense(); setInterval(checkLicense, 60000);
route(); poll(); setInterval(poll, 5000);
