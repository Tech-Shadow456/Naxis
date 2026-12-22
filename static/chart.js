// NAXIS chart v2: every time frame, chart types, indicators, drawing tools (trend line, horizontal / vertical line, rectangle,
// Fibonacci, text, measure), price-alarm tool, full screen, pinch zoom, light and dark theme.
// Gestures: two fingers left-right = zoom candles, two fingers up-down = chart height, one finger = move (or draw when a tool is picked),
// tap = crosshair / select, double tap = reset. Mouse: drag, wheel = zoom, hover = crosshair, Delete key removes the selected drawing.
const NChart = (() => {
  const TFS = [["1m", "1m"], ["5m", "5m"], ["15m", "15m"], ["30m", "30m"], ["1h", "1h"], ["4h", "4h"], ["1d", "1D"], ["1w", "1W"]];
  const TF_SEC = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "4h": 14400, "1d": 86400, "1w": 604800};
  const TYPES = [["candle", "Candles"], ["ha", "Heikin Ashi"], ["bar", "Bars"], ["line", "Line"], ["area", "Area"]];
  const TOOLS = [["cursor", "↖", "Select / move"], ["trend", "╱", "Trend line"], ["hline", "━", "Horizontal line"], ["vline", "┃", "Vertical line"],
    ["rect", "▭", "Rectangle"], ["fib", "Fib", "Fibonacci retracement"], ["text", "T", "Text note"], ["measure", "↔", "Measure"], ["alarm", "🔔", "Tap a price to set an alarm"]];
  const COLORS = ["#f5a623", "#1a8fd8", "#8e5cf0", "#22b573", "#ef4a5b", "#64748b"];
  const INDS = [["dom", "DeepDOM ladder + icebergs"], ["zones", "Liquidity zones + sweeps"], ["vol", "Volume"], ["ema", "EMA 9 / 21 / 50"], ["vwap", "VWAP"], ["bb", "Bollinger Bands"], ["rsi", "RSI 14"], ["macd", "MACD"], ["atr", "ATR 14"], ["cvd", "Volume delta (CVD)"]];
  const IC = {ema9: "#e0a000", ema21: "#8e5cf0", ema50: "#1a8fd8", vwap: "#f07f1a", bb: "#7a88a8", rsi: "#1a8fd8", macd: "#1a8fd8", sig: "#f07f1a", atr: "#a45fd0"};
  const FIB = [0, .236, .382, .5, .618, .786, 1];
  const R = 64, SUB_H = 96;
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const cssv = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const theme = () => ({up: cssv("--up") || "#2ee59d", dn: cssv("--down") || "#ff5470", grid: cssv("--chart-grid") || "rgba(255,255,255,.06)",
    txt: cssv("--chart-txt") || "#8b96ad", tag: cssv("--chart-tag") || "#04120b", cross: cssv("--chart-cross") || "rgba(255,255,255,.4)", bg: cssv("--chart-bg") || "#0b0f1a"});
  const fmt = p => p == null || isNaN(p) ? "–" : (Math.abs(p) < 1 ? p.toFixed(6) : Math.abs(p) < 100 ? p.toFixed(3) : Math.abs(p) < 100000 ? p.toFixed(2) : Math.round(p).toLocaleString());
  const rgba = (hex, a) => { const n = parseInt(hex.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; };
  const ls = (k, d) => { try { return JSON.parse(localStorage.getItem(k) || "null") || d; } catch (e) { return d; } };
  const lsSet = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* blocked */ } };
  const uid = () => Math.random().toString(36).slice(2, 9);
  const dur = s => s >= 86400 ? (s / 86400).toFixed(s % 86400 ? 1 : 0) + "d" : s >= 3600 ? (s / 3600).toFixed(s % 3600 ? 1 : 0) + "h" : Math.round(s / 60) + "m";

  function create(host, opts) {
    const sym = opts.symbol;
    const st = Object.assign({tf: "5m", type: "candle", h: 340, grid: 1, col: COLORS[0]}, ls("naxis_chart2", {}));
    if (st.tools === undefined) st.tools = window.innerWidth >= 700 ? 1 : 0;
    st.ind = Object.assign({dom: 1, zones: 1, vol: 1, ema: 0, vwap: 0, bb: 0, rsi: 0, macd: 0, atr: 0, cvd: 0}, st.ind || {});
    const save = () => lsSet("naxis_chart2", st);
    let DM = null, ZN = null, FL = null, D = null, raw = null, L = null, raf = 0, tool = "cursor", sel = null, draft = null, scale = opts.scale || 1, live = null, lines = [], seq = 0, g = null, lastTap = 0, ptr = null, timer = 0;
    let dr = ls("naxis_draw:" + sym, []), temp = [], undo = [];
    const view = {count: 90, off: 0, cur: null, curY: null};
    host.innerHTML = `<div class="ch-tf"><div class="ch-scroll" data-tfs></div><select class="chsel" data-type></select><button class="chip" data-tools title="Drawing tools">✏️</button><button class="chip" data-ind>ƒx</button><button class="chip" data-full title="Full screen">⛶</button></div>
      <div class="ch-indpanel" hidden></div>
      <div class="ch-tools ch-scroll"></div>
      <div class="ch-wrap"></div><div class="ch-tip muted">Tap the chart to read a candle.</div>
      <div class="ch-help muted">Two fingers left-right: zoom. Two fingers up-down: chart height. Pick a tool to draw; tap a drawing to select, move or delete it.</div>`;
    const $q = s => host.querySelector(s), wrap = $q(".ch-wrap"), tipEl = $q(".ch-tip"), panel = $q(".ch-indpanel"), cvs = {};

    // ---- toolbars -----------------------------------------------------------------------------------------------------
    function bars() {
      $q("[data-tfs]").innerHTML = TFS.map(([k, l]) => `<button class="chip ${st.tf == k ? "on" : ""}" data-tf="${k}">${l}</button>`).join("");
      $q("[data-type]").innerHTML = TYPES.map(([k, l]) => `<option value="${k}" ${st.type == k ? "selected" : ""}>${l}</option>`).join("");
      $q(".ch-tools").innerHTML = TOOLS.map(([k, ic, t]) => `<button class="chip tl ${tool == k ? "on" : ""}" data-tool="${k}" title="${t}">${ic}</button>`).join("") +
        `<span class="tsep"></span>` + COLORS.map(c => `<button class="sw2 ${st.col == c ? "on" : ""}" data-col="${c}" style="background:${c}" title="Colour"></button>`).join("") +
        `<span class="tsep"></span><button class="chip" data-a="undo" title="Undo">↶</button><button class="chip" data-a="del" title="Delete selected" ${sel ? "" : "disabled"}>🗑</button><button class="chip" data-a="clear" title="Remove all drawings">Clear</button>`;
      panel.innerHTML = INDS.map(([k, l]) => `<label><input type="checkbox" data-i="${k}" ${st.ind[k] ? "checked" : ""}> ${l}</label>`).join("") + `<label><input type="checkbox" data-i="grid" ${st.grid ? "checked" : ""}> Grid lines</label>`;
      wrap.classList.toggle("drawing", tool != "cursor"); $q(".ch-tools").hidden = !st.tools && tool == "cursor";
    }
    host.addEventListener("click", e => {
      const b = e.target.closest("button"); if (!b) return;
      if (b.dataset.tf) { st.tf = b.dataset.tf; view.count = 90; view.off = 0; view.cur = null; save(); bars(); load(true); }
      else if (b.dataset.tool) { tool = b.dataset.tool; if (tool != "measure") temp = []; draft = null; bars(); sched(); }
      else if (b.dataset.col) { st.col = b.dataset.col; const d = dr.find(x => x.id == sel); if (d) { snap(); d.col = st.col; saveDraw(); } save(); bars(); sched(); }
      else if (b.dataset.a == "undo") { if (undo.length) { dr = JSON.parse(undo.pop()); sel = null; saveDraw(); bars(); sched(); } }
      else if (b.dataset.a == "del") removeSel();
      else if (b.dataset.a == "clear") { if (dr.length || temp.length) { snap(); dr = []; temp = []; sel = null; saveDraw(); bars(); sched(); } }
      else if ("tools" in b.dataset) { st.tools = st.tools ? 0 : 1; save(); bars(); sched(); }
      else if ("ind" in b.dataset) panel.hidden = !panel.hidden;
      else if ("full" in b.dataset) { host.classList.toggle("ch-full"); document.body.classList.toggle("noscroll", host.classList.contains("ch-full")); sched(); }
    });
    host.addEventListener("change", e => {
      if (e.target.dataset.type !== undefined) { st.type = e.target.value; save(); sched(); }
      else if (e.target.dataset.i) { const k = e.target.dataset.i; if (k == "grid") st.grid = e.target.checked ? 1 : 0; else st.ind[k] = e.target.checked ? 1 : 0; save(); sched(); }
    });
    document.addEventListener("click", e => { if (!panel.hidden && !e.target.closest(".ch-indpanel") && !e.target.closest("[data-ind]")) panel.hidden = true; });
    const onKey = e => { if (!host.isConnected) return document.removeEventListener("keydown", onKey); if ((e.key == "Delete" || e.key == "Backspace") && sel && document.activeElement.tagName != "INPUT") removeSel(); };
    document.addEventListener("keydown", onKey);
    const saveDraw = () => lsSet("naxis_draw:" + sym, dr);
    const snap = () => { undo.push(JSON.stringify(dr)); if (undo.length > 30) undo.shift(); };
    function removeSel() { if (!sel) return; snap(); dr = dr.filter(d => d.id != sel); temp = temp.filter(d => d.id != sel); sel = null; saveDraw(); bars(); sched(); }

    // ---- data -----------------------------------------------------------------------------------------------------------
    const mulArr = a => (a || []).map(v => v == null ? null : v * scale);
    function process(d) {
      raw = d; const cs = d.candles || [], k = scale, ind = d.ind || {};
      D = {n: cs.length, t: cs.map(r => r[0]), o: cs.map(r => r[1] * k), h: cs.map(r => r[2] * k), l: cs.map(r => r[3] * k), c: cs.map(r => r[4] * k), v: cs.map(r => r[5]),
        sec: d.interval_sec || TF_SEC[st.tf], rsi: d.rsi || [], note: d.note, feed: d.feed, hasVol: !!ind.has_volume,
        ind: {ema9: mulArr(ind.ema9), ema21: mulArr(ind.ema21), ema50: mulArr(ind.ema50), vwap: mulArr(ind.vwap), bb_up: mulArr(ind.bb_up), bb_lo: mulArr(ind.bb_lo),
          atr: mulArr(ind.atr), macd: mulArr(ind.macd), macd_signal: mulArr(ind.macd_signal), macd_hist: mulArr(ind.macd_hist)}};
      applyLive();
      const ha = {o: [], h: [], l: [], c: []};
      for (let i = 0; i < D.n; i++) {
        const c = (D.o[i] + D.h[i] + D.l[i] + D.c[i]) / 4, o = i ? (ha.o[i - 1] + ha.c[i - 1]) / 2 : (D.o[i] + D.c[i]) / 2;
        ha.c.push(c); ha.o.push(o); ha.h.push(Math.max(D.h[i], o, c)); ha.l.push(Math.min(D.l[i], o, c));
      }
      D.ha = ha;
    }
    function applyLive() {
      if (!live || !D || !D.n) return; const i = D.n - 1, p = live * scale;
      D.c[i] = p; D.h[i] = Math.max(D.h[i], p); D.l[i] = Math.min(D.l[i], p);
    }
    async function load(showLoading) {
      const my = ++seq, tf = st.tf;
      if (showLoading || !D) { D = {n: 0, note: "Loading " + tf + " candles..."}; sched(); }
      try {
        const d = await api("/api/chart?symbol=" + encodeURIComponent(sym) + "&tf=" + tf);
        if (my !== seq || tf !== st.tf) return;
        if (d.error) D = {n: 0, note: d.error}; else process(d);
      } catch (e) { if (my === seq && (!D || !D.n)) D = {n: 0, note: "Could not load candles: " + e.message}; }
      sched();
    }
    if (timer) clearInterval(timer);
    timer = setInterval(() => { if (host.isConnected) load(false); else clearInterval(timer); }, 8000);

    // ---- geometry ---------------------------------------------------------------------------------------------------------
    function idxOfT(t) {
      const n = D.n; if (t <= D.t[0]) return (t - D.t[0]) / D.sec; if (t >= D.t[n - 1]) return n - 1 + (t - D.t[n - 1]) / D.sec;
      let lo = 0, hi = n - 1; while (hi - lo > 1) { const m = (lo + hi) >> 1; D.t[m] <= t ? lo = m : hi = m; }
      return lo + (t - D.t[lo]) / (D.t[hi] - D.t[lo]);
    }
    function tOfIdx(i) {
      const n = D.n; if (i <= 0) return D.t[0] + i * D.sec; if (i >= n - 1) return D.t[n - 1] + (i - (n - 1)) * D.sec;
      const lo = Math.floor(i); return D.t[lo] + (i - lo) * (D.t[lo + 1] - D.t[lo]);
    }
    const xOfT = t => (idxOfT(t) - L.start + .5) * L.w, tOfX = x => tOfIdx(x / L.w + L.start - .5);
    const yOfP = p => L.y(p * scale), pOfY = y => L.inv(y) / scale;
    const dataOf = p => ({t: tOfX(p.x), p: pOfY(p.y)});
    const ptOf = a => ({x: xOfT(a.t), y: yOfP(a.p)});
    const all = () => dr.concat(temp, draft ? [draft] : []);

    // ---- drawing ----------------------------------------------------------------------------------------------------------
    const range = () => {
      const N = D.n, count = Math.round(clamp(view.count, Math.min(10, N), N)); view.count = count; view.off = clamp(view.off, 0, Math.max(0, N - count));
      const end = N - Math.round(view.off); return {N, count, start: end - count, end};
    };
    function prep(cv) {
      const k = cv.getBoundingClientRect().width / (cv.clientWidth || 1) || 1, dpr = (window.devicePixelRatio || 1) * k, W = cv.clientWidth, H = cv.clientHeight; cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
      const c = cv.getContext("2d"); c.setTransform(dpr, 0, 0, dpr, 0, 0); c.clearRect(0, 0, W, H); c.font = "11px system-ui,sans-serif"; return [c, W, H];
    }
    function polyline(c, arr, y, col, lw) {
      c.strokeStyle = col; c.lineWidth = lw || 1.4; c.beginPath(); let on = false;
      for (let i = Math.max(0, L.start); i < L.end; i++) { const v = arr[i]; if (v == null) { on = false; continue; } on ? c.lineTo(L.x(i), y(v)) : (c.moveTo(L.x(i), y(v)), on = true); }
      c.stroke(); c.lineWidth = 1;
    }
    function legend(c, items) { let x = 8; items.forEach(([t, col]) => { c.fillStyle = col; c.fillText(t, x, 13); x += c.measureText(t).width + 12; }); }
    const tag = (c, txt, x, y, bg, fg) => { const w = c.measureText(txt).width + 8; c.fillStyle = bg; c.fillRect(x, y - 9, w, 18); c.fillStyle = fg; c.fillText(txt, x + 4, y + 4); };

    function drawMain(TH) {
      const [c, W, H] = prep(cvs.main), T = 20, B = 16, ph = H - B, i0 = view.cur != null ? view.cur : L.end - 1, ind = D.ind, S = st.type == "ha" ? D.ha : {o: D.o, h: D.h, l: D.l, c: D.c};
      const lineLike = st.type == "line" || st.type == "area";
      let hi = -Infinity, lo = Infinity;
      for (let i = L.start; i < L.end; i++) {
        hi = Math.max(hi, lineLike ? S.c[i] : S.h[i]); lo = Math.min(lo, lineLike ? S.c[i] : S.l[i]);
        if (st.ind.bb && ind.bb_up[i] != null) { hi = Math.max(hi, ind.bb_up[i]); lo = Math.min(lo, ind.bb_lo[i]); }
      }
      const pad = (hi - lo) * .06 || hi * .01 || 1; hi += pad; lo -= pad;
      const y = p => T + (hi - p) / (hi - lo) * (ph - T);
      L.y = y; L.inv = yy => hi - (yy - T) / (ph - T) * (hi - lo); L.ph = ph; L.T = T; L.hi = hi; L.lo = lo;
      c.fillStyle = TH.txt; c.strokeStyle = TH.grid; c.lineWidth = 1;
      for (let i = 0; i <= 4; i++) { const p = lo + (hi - lo) * i / 4, yy = y(p); if (st.grid) { c.beginPath(); c.moveTo(0, yy); c.lineTo(W - R, yy); c.stroke(); } c.fillText(fmt(p), W - R + 6, yy + 4); }
      const days = D.sec >= 86400, wide = (D.t[L.end - 1] - D.t[L.start]) > 86400;
      for (let k = 0; k < 4; k++) {
        const i = L.start + Math.floor(L.count * (k + .5) / 4), d = new Date(D.t[i] * 1000);
        const txt = days ? d.toLocaleDateString([], {day: "numeric", month: "short", year: "2-digit"}) : wide ? d.toLocaleDateString([], {day: "numeric", month: "short"}) + " " + d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"}) : d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
        c.fillStyle = TH.txt; c.fillText(txt, L.x(i) - 18, H - 3);
      }
      if (st.ind.bb) {
        c.beginPath(); let first = -1;
        for (let i = L.start; i < L.end; i++) if (ind.bb_up[i] != null) { first < 0 && (first = i); i == first ? c.moveTo(L.x(i), y(ind.bb_up[i])) : c.lineTo(L.x(i), y(ind.bb_up[i])); }
        for (let i = L.end - 1; i >= L.start; i--) if (ind.bb_lo[i] != null) c.lineTo(L.x(i), y(ind.bb_lo[i]));
        c.fillStyle = "rgba(125,139,171,.10)"; c.fill(); polyline(c, ind.bb_up, y, IC.bb, 1); polyline(c, ind.bb_lo, y, IC.bb, 1);
      }
      let volRealCount = 0, volTotalCount = 0;
      if (st.ind.vol && D.hasVol) {
        let vmax = 0; for (let i = L.start; i < L.end; i++) vmax = Math.max(vmax, D.v[i]); vmax = vmax || 1;
        // Real buy/sell split, candle by candle, where NAXIS has actually watched this coin's trades (5-minute view only).
        // Bars with no watched trades yet fall back to the classic "green if price closed up" guess, drawn dimmer
        // so it's obvious at a glance which bars are real and which are the fallback guess.
        const bySplit = (D.sec == 300 && FL && FL.candle_delta) ? new Map(FL.candle_delta.map(d => [d[0], d])) : null;
        for (let i = L.start; i < L.end; i++) {
          volTotalCount++;
          const x0 = L.x(i) - L.w * .35, bw = Math.max(1, L.w * .7);
          const row = bySplit && bySplit.get(D.t[i]);
          const bh = D.v[i] / vmax * ph * .30;                                    // taller bars: a split needs headroom to actually show
          if (row && (row[2] + row[3]) > 0) {
            volRealCount++;
            const buy = row[2], sell = row[3], tot = buy + sell;
            const buyH = bh * buy / tot, sellH = bh - buyH;
            c.globalAlpha = .85;
            c.fillStyle = TH.up; c.fillRect(x0, ph - buyH, bw, buyH);
            c.fillStyle = TH.dn; c.fillRect(x0, ph - bh, bw, sellH);
            if (buyH > 2 && sellH > 2) { c.clearRect(x0, ph - buyH - 1, bw, 1); }     // a thin seam so the two colors read as two blocks, not one
          } else {
            c.globalAlpha = .22;                                                   // dimmer: this bar is the fallback guess, not real trade data
            c.fillStyle = D.c[i] >= D.o[i] ? TH.up : TH.dn; c.fillRect(x0, ph - bh, bw, bh);
          }
        }
        c.globalAlpha = 1;
      }
      if (lineLike) {
        c.beginPath(); for (let i = L.start; i < L.end; i++) i == L.start ? c.moveTo(L.x(i), y(S.c[i])) : c.lineTo(L.x(i), y(S.c[i]));
        c.strokeStyle = S.c[L.end - 1] >= S.c[L.start] ? TH.up : TH.dn; c.lineWidth = 1.8; c.stroke(); c.lineWidth = 1;
        if (st.type == "area") { c.lineTo(L.x(L.end - 1), ph); c.lineTo(L.x(L.start), ph); c.closePath(); const gr = c.createLinearGradient(0, T, 0, ph); const col = S.c[L.end - 1] >= S.c[L.start] ? TH.up : TH.dn; gr.addColorStop(0, col + "55"); gr.addColorStop(1, col + "05"); c.fillStyle = gr; c.fill(); }
      } else {
        for (let i = L.start; i < L.end; i++) {
          const x = L.x(i), col = S.c[i] >= S.o[i] ? TH.up : TH.dn, yo = y(S.o[i]), yc = y(S.c[i]);
          c.strokeStyle = col; c.fillStyle = col; c.beginPath(); c.moveTo(x, y(S.h[i])); c.lineTo(x, y(S.l[i])); c.stroke();
          if (st.type == "bar") { c.beginPath(); c.moveTo(x - L.w * .35, yo); c.lineTo(x, yo); c.moveTo(x, yc); c.lineTo(x + L.w * .35, yc); c.stroke(); }
          else c.fillRect(x - L.w * .35, Math.min(yo, yc), Math.max(1, L.w * .7), Math.max(1, Math.abs(yo - yc)));
        }
      }
      const items = [];
      if (st.ind.vol && D.hasVol) items.push(D.sec != 300 ?
        ["Volume (switch to the 5m view to see real buy vs sell split)", TH.txt] :
        volRealCount == 0 ?
        ["Volume (dim = not watched yet; open Order flow, or wait \u2014 NAXIS rotates through coins automatically)", TH.txt] :
        volRealCount < volTotalCount ?
        [`Volume: ${volRealCount} of ${volTotalCount} candles are real buy/sell (bright); the dim ones are the old guess, from before NAXIS was watching`, TH.txt] :
        ["Volume: green = real buying, red = real selling, every candle on screen", TH.txt]);
      if (st.ind.ema) { polyline(c, ind.ema9, y, IC.ema9); polyline(c, ind.ema21, y, IC.ema21); polyline(c, ind.ema50, y, IC.ema50);
        items.push(["EMA9 " + fmt(ind.ema9[i0]), IC.ema9], ["21 " + fmt(ind.ema21[i0]), IC.ema21], ["50 " + fmt(ind.ema50[i0]), IC.ema50]); }
      if (st.ind.vwap) { if (D.hasVol && D.sec < 86400) { polyline(c, ind.vwap, y, IC.vwap, 1.6); items.push(["VWAP " + fmt(ind.vwap[i0]), IC.vwap]); } else items.push(["VWAP needs volume and an intraday time frame", TH.txt]); }
      if (st.ind.bb) items.push(["Bollinger 20,2", IC.bb]);
      legend(c, items);
      lines.forEach(ln => { const p = ln.price * scale; if (p < lo || p > hi) return; c.strokeStyle = ln.color; c.setLineDash([5, 4]); c.beginPath(); c.moveTo(0, y(p)); c.lineTo(W - R, y(p)); c.stroke(); c.setLineDash([]); c.fillStyle = ln.color; c.fillText(ln.label, 6, y(p) - 3); tag(c, fmt(p), W - R, y(p), ln.color, "#fff"); });
      if (st.ind.zones && ZN) {
        let lastLab = -99;
        (ZN.zones || []).slice(0, 5).forEach(z => { const p = z.price * scale; if (p < lo || p > hi) return; const col = z.side == "support" ? TH.up : TH.dn;
          c.strokeStyle = col; c.globalAlpha = .55; c.setLineDash([2, 4]); c.beginPath(); c.moveTo(0, y(p)); c.lineTo(W - R, y(p)); c.stroke(); c.setLineDash([]); c.globalAlpha = 1;
          c.fillStyle = col; if (Math.abs(y(p) - lastLab) > 13) { c.textAlign = "right"; c.fillText(z.label, W - R - 4, y(p) - 3); c.textAlign = "left"; lastLab = y(p); } });
        (ZN.sweeps || []).forEach(sw => { const i = idxOfT(sw.ts); if (i < L.start || i >= L.end) return; const x = L.x(Math.round(i)), bull = sw.side == "bull", yy = bull ? y(D.l[Math.round(i)]) + 11 : y(D.h[Math.round(i)]) - 11;
          c.fillStyle = bull ? TH.up : TH.dn; c.beginPath(); if (bull) { c.moveTo(x, yy - 7); c.lineTo(x - 6, yy + 3); c.lineTo(x + 6, yy + 3); } else { c.moveTo(x, yy + 7); c.lineTo(x - 6, yy - 3); c.lineTo(x + 6, yy - 3); } c.closePath(); c.fill(); }); }
      if (st.ind.dom && DM && DM.snaps && DM.snaps.length) {
        const sn = DM.snaps[DM.snaps.length - 1], all = sn.b.concat(sn.a).filter(l => l[0] * scale >= lo && l[0] * scale <= hi); const mv = Math.max(1e-9, ...all.map(l => l[0] * l[1]));
        sn.b.forEach(l => { const p = l[0] * scale; if (p < lo || p > hi) return; const w = Math.min(70, Math.sqrt(l[0] * l[1] / mv) * 70); c.fillStyle = "rgba(46,229,157,.38)"; c.fillRect(W - R - w, y(p) - 2, w, 4); });
        sn.a.forEach(l => { const p = l[0] * scale; if (p < lo || p > hi) return; const w = Math.min(70, Math.sqrt(l[0] * l[1] / mv) * 70); c.fillStyle = "rgba(255,97,120,.38)"; c.fillRect(W - R - w, y(p) - 2, w, 4); });
        (DM.icebergs || []).forEach(i => { const p = i.price * scale; if (p < lo || p > hi) return; c.strokeStyle = "#3aa6ff"; c.lineWidth = 2; c.setLineDash([7, 4]); c.beginPath(); c.moveTo(0, y(p)); c.lineTo(W - R, y(p)); c.stroke(); c.setLineDash([]); c.lineWidth = 1; c.fillStyle = "#3aa6ff"; c.fillText("🧊 hidden " + (i.side == "bid" ? "buyer" : "seller"), 6, y(p) - 4); });
      }
      drawShapes(c, W, TH);
      const lc = D.c[D.n - 1], lcol = lc >= D.o[D.n - 1] ? TH.up : TH.dn, ly = clamp(y(lc), T, ph);
      c.strokeStyle = lcol; c.globalAlpha = .5; c.setLineDash([2, 3]); c.beginPath(); c.moveTo(0, ly); c.lineTo(W - R, ly); c.stroke(); c.setLineDash([]); c.globalAlpha = 1;
      tag(c, fmt(lc), W - R, ly, lcol, TH.tag);
      if (view.cur != null && view.cur >= L.start && view.cur < L.end) {
        c.strokeStyle = TH.cross; c.setLineDash([3, 3]); c.beginPath(); c.moveTo(L.x(view.cur), T); c.lineTo(L.x(view.cur), ph);
        if (view.curY != null) { c.moveTo(0, view.curY); c.lineTo(W - R, view.curY); } c.stroke(); c.setLineDash([]);
        if (view.curY != null && view.curY > T && view.curY < ph) tag(c, fmt(L.inv(view.curY)), W - R, view.curY, TH.cross, TH.tag);
      }
      L.W = W;
    }

    function drawShapes(c, W, TH) {
      all().forEach(d => {
        const col = d.k == "measure" ? ((d.b.p >= d.a.p) ? TH.up : TH.dn) : d.col, isSel = d.id == sel; c.strokeStyle = col; c.fillStyle = col; c.lineWidth = isSel ? 2.6 : 1.5;
        let A = d.a && d.a.t != null && d.a.p != null ? ptOf(d.a) : null; const Bp = d.b ? ptOf(d.b) : null;
        if (d.k == "trend" || d.k == "measure") {
          c.beginPath(); c.moveTo(A.x, A.y); c.lineTo(Bp.x, Bp.y); c.stroke();
          if (d.k == "measure") {
            const dp = d.b.p - d.a.p, pc = dp / d.a.p * 100, bars = Math.abs(idxOfT(d.b.t) - idxOfT(d.a.t)), txt = (dp >= 0 ? "+" : "") + fmt(dp * scale) + " (" + (pc >= 0 ? "+" : "") + pc.toFixed(2) + "%)  " + Math.round(bars) + " bars · " + dur(bars * D.sec);
            c.globalAlpha = .1; c.fillRect(Math.min(A.x, Bp.x), Math.min(A.y, Bp.y), Math.abs(Bp.x - A.x), Math.abs(Bp.y - A.y)); c.globalAlpha = 1;
            const w = c.measureText(txt).width + 12, bx = clamp(Bp.x - w / 2, 2, W - R - w - 2), by = Bp.y + (Bp.y >= A.y ? 8 : -26); tag(c, txt, bx, by + 9, col, "#fff");
          }
        } else if (d.k == "hline") {
          const yy = yOfP(d.a.p); c.beginPath(); c.moveTo(0, yy); c.lineTo(W - R, yy); c.stroke(); tag(c, fmt(d.a.p * scale), W - R, yy, col, "#fff");
        } else if (d.k == "vline") {
          const xx = xOfT(d.a.t); c.beginPath(); c.moveTo(xx, L.T); c.lineTo(xx, L.ph); c.stroke();
        } else if (d.k == "rect") {
          c.fillStyle = rgba(col, .14); c.fillRect(Math.min(A.x, Bp.x), Math.min(A.y, Bp.y), Math.abs(Bp.x - A.x), Math.abs(Bp.y - A.y)); c.strokeRect(Math.min(A.x, Bp.x), Math.min(A.y, Bp.y), Math.abs(Bp.x - A.x), Math.abs(Bp.y - A.y));
        } else if (d.k == "fib") {
          const x0 = Math.min(A.x, Bp.x);
          FIB.forEach((f, i) => { const p = d.b.p + (d.a.p - d.b.p) * f, yy = yOfP(p); c.strokeStyle = rgba(col, f == 0 || f == 1 ? .95 : .6); c.lineWidth = 1; c.beginPath(); c.moveTo(x0, yy); c.lineTo(W - R, yy); c.stroke();
            c.fillStyle = col; c.fillText(f + "  " + fmt(p * scale), x0 + 4, yy - 3);
            if (i) { const pp = yOfP(d.b.p + (d.a.p - d.b.p) * FIB[i - 1]); c.fillStyle = rgba(col, i % 2 ? .06 : .1); c.fillRect(x0, Math.min(yy, pp), W - R - x0, Math.abs(yy - pp)); } });
          c.strokeStyle = rgba(col, .6); c.setLineDash([3, 3]); c.beginPath(); c.moveTo(A.x, A.y); c.lineTo(Bp.x, Bp.y); c.stroke(); c.setLineDash([]);
        } else if (d.k == "text") {
          const w = c.measureText(d.txt).width + 12; c.fillStyle = rgba(col, .9); c.fillRect(A.x, A.y - 18, w, 20); c.fillStyle = "#fff"; c.fillText(d.txt, A.x + 6, A.y - 4);
        }
        if (isSel) { c.fillStyle = TH.bg; c.strokeStyle = col; c.lineWidth = 2; handles(d).forEach(h => { c.beginPath(); c.arc(h.x, h.y, 5, 0, 6.3); c.fill(); c.stroke(); }); }
        c.lineWidth = 1;
      });
    }
    function handles(d) {
      if (d.k == "hline") return [{x: 24, y: yOfP(d.a.p), part: "a"}]; if (d.k == "vline") return [{x: xOfT(d.a.t), y: L.T + 14, part: "a"}];
      return [ptOf(d.a), d.b ? ptOf(d.b) : null].map((h, i) => h && {x: h.x, y: h.y, part: i ? "b" : "a"}).filter(Boolean);
    }

    function drawSub(k, TH) {
      const [c, W, H] = prep(cvs[k]), T = 16, h = H - T - 4, i0 = view.cur != null ? view.cur : L.end - 1, ind = D.ind;
      c.strokeStyle = TH.grid; c.strokeRect(.5, .5, W - R, H - 1);
      if (k == "rsi") {
        const y = v => T + (100 - v) / 100 * h, a = D.rsi;
        c.setLineDash([4, 4]); [30, 70].forEach(v => { c.beginPath(); c.moveTo(0, y(v)); c.lineTo(W - R, y(v)); c.stroke(); c.fillStyle = TH.txt; c.fillText(v, W - R + 6, y(v) + 4); }); c.setLineDash([]);
        polyline(c, a, y, IC.rsi, 1.5); legend(c, [["RSI 14  " + (a[i0] == null ? "–" : a[i0].toFixed(1)), IC.rsi]]);
      } else if (k == "macd") {
        const m = ind.macd, s = ind.macd_signal, hh = ind.macd_hist; let mx = 1e-12;
        for (let i = L.start; i < L.end; i++) [m[i], s[i], hh[i]].forEach(v => { if (v != null) mx = Math.max(mx, Math.abs(v)); });
        const y = v => T + (mx - v) / (2 * mx) * h; c.beginPath(); c.moveTo(0, y(0)); c.lineTo(W - R, y(0)); c.stroke(); c.fillStyle = TH.txt; c.fillText(fmt(mx), W - R + 6, T + 8); c.fillText(fmt(-mx), W - R + 6, H - 6);
        for (let i = L.start; i < L.end; i++) if (hh[i] != null) { c.fillStyle = hh[i] >= 0 ? TH.up + "99" : TH.dn + "99"; c.fillRect(L.x(i) - L.w * .35, Math.min(y(0), y(hh[i])), Math.max(1, L.w * .7), Math.abs(y(hh[i]) - y(0))); }
        polyline(c, m, y, IC.macd); polyline(c, s, y, IC.sig); legend(c, [["MACD 12,26,9  " + fmt(m[i0]), IC.macd], ["signal " + fmt(s[i0]), IC.sig]]);
      } else if (k == "atr") {
        const a = ind.atr; let mn = Infinity, mx = -Infinity; for (let i = L.start; i < L.end; i++) if (a[i] != null) { mn = Math.min(mn, a[i]); mx = Math.max(mx, a[i]); }
        if (mn == Infinity) { legend(c, [["ATR 14: not enough candles yet", TH.txt]]); return; }
        const pad = (mx - mn) * .1 || mx * .1 || 1, y = v => T + (mx + pad - v) / (mx - mn + 2 * pad) * h; c.fillStyle = TH.txt; c.fillText(fmt(mx), W - R + 6, T + 8); c.fillText(fmt(mn), W - R + 6, H - 6);
        polyline(c, a, y, IC.atr, 1.5); legend(c, [["ATR 14  " + fmt(a[i0]) + (a[i0] ? "  (" + (a[i0] / D.c[i0] * 100).toFixed(2) + "% per candle)" : ""), IC.atr]]);
      } else if (k == "cvd") {
        const f = FL; if (!f || !f.cvd || f.cvd.length < 2) { legend(c, [["Volume delta: collecting real trades... open the Order flow tab to start watching this coin", TH.txt]]); return; }
        const pts = f.cvd.map(([m, v]) => [idxOfT(m), v * scale]).filter(p => p[0] >= L.start - 2 && p[0] <= L.end + 1);
        if (pts.length < 2) { legend(c, [["Volume delta: not enough trades in this view yet", TH.txt]]); return; }
        let mn = Math.min(...pts.map(p => p[1])), mx = Math.max(...pts.map(p => p[1])); const pad = (mx - mn) * .1 || Math.abs(mx) * .1 || 1, y = v => T + (mx + pad - v) / (mx - mn + 2 * pad) * h;
        if (D.sec == 300 && f.candle_delta) { const dm = Math.max(1e-9, ...f.candle_delta.map(d => Math.abs(d[1]) * scale)); c.globalAlpha = .5;
          f.candle_delta.forEach(d => { const i = idxOfT(d[0]); if (i < L.start || i >= L.end) return; const bh = Math.abs(d[1]) * scale / dm * h * .45; c.fillStyle = d[1] >= 0 ? TH.up : TH.dn; c.fillRect(L.x(Math.round(i)) - L.w * .3, d[1] >= 0 ? H - 4 - bh : H - 4 - bh, Math.max(1, L.w * .6), bh); }); c.globalAlpha = 1; }
        c.beginPath(); pts.forEach((p, i) => { const x = L.x(p[0]); i ? c.lineTo(x, y(p[1])) : c.moveTo(x, y(p[1])); }); c.strokeStyle = IC.macd; c.lineWidth = 1.6; c.stroke(); c.lineWidth = 1;
        c.fillStyle = TH.txt; c.fillText(fmt(mx), W - R + 6, T + 8); c.fillText(fmt(mn), W - R + 6, H - 6);
        const last = pts[pts.length - 1][1]; legend(c, [["CVD (net buying)  " + (last >= 0 ? "+" : "") + fmt(last) + (last >= pts[0][1] ? "  buyers gaining" : "  sellers gaining"), IC.macd]]);
      }
    }
    const subs0 = 0;
    const subs = () => ["rsi", "macd", "atr", "cvd"].filter(k => st.ind[k]);
    function sync() {
      const want = ["main"].concat(subs());
      Object.keys(cvs).forEach(k => { if (!want.includes(k)) { cvs[k].remove(); delete cvs[k]; } });
      const full = host.classList.contains("ch-full");
      let h = st.h; if (opts.fit && !full) h = Math.max(140, wrap.clientHeight - subs().length * SUB_H - 2); if (full) { const chrome = [".ch-tf", ".ch-tools", ".ch-tip"].reduce((s, q) => s + ($q(q) ? $q(q).offsetHeight : 0), 0); h = Math.max(200, window.innerHeight - chrome - subs().length * SUB_H - 40); }
      want.forEach(k => { if (!cvs[k]) { cvs[k] = document.createElement("canvas"); cvs[k].className = "ch-cv"; } cvs[k].style.height = (k == "main" ? h : SUB_H) + "px"; wrap.appendChild(cvs[k]); });
    }
    function tip() {
      const i = view.cur != null ? view.cur : D.n - 1; if (i < 0 || i >= D.n) return; const r = D.rsi[i], real = k => raw.candles[i][k] * scale;
      tipEl.textContent = new Date(D.t[i] * 1000).toLocaleString([], {month: "short", day: "numeric", hour: "2-digit", minute: "2-digit"}) + "   O " + fmt(D.o[i]) + "  H " + fmt(D.h[i]) + "  L " + fmt(D.l[i]) + "  C " + fmt(D.c[i]) +
        (D.hasVol ? "  Vol " + Math.round(D.v[i]).toLocaleString() : "") + (r != null ? "  RSI " + r.toFixed(0) : "") + (D.feed ? "   · " + D.feed : "") + (D.note ? "   · " + D.note : "");
    }
    function draw() {
      raf = 0; sync(); if (!D) return;
      if (!D.n) { const [c] = prep(cvs.main); c.fillStyle = theme().txt; c.fillText(D.note || "Loading candles...", 16, 28); return; }
      const r = range(); L = {N: r.N, count: r.count, start: r.start, end: r.end, W: wrap.clientWidth}; L.w = (L.W - R) / L.count; L.x = i => (i - L.start + .5) * L.w;
      const TH = theme(); drawMain(TH); subs().forEach(k => drawSub(k, TH)); tip();
    }
    function sched() { if (!raf) raf = requestAnimationFrame(draw); }

    // ---- hit testing and gestures ----------------------------------------------------------------------------------------
    const mainH = () => cvs.main ? cvs.main.clientHeight : 0;
    const pt = e => { const r = wrap.getBoundingClientRect(), k = r.width / (wrap.clientWidth || 1) || 1; return {x: (e.clientX - r.left) / k, y: (e.clientY - r.top) / k}; };
    const dseg = (p, a, b) => { const dx = b.x - a.x, dy = b.y - a.y, l2 = dx * dx + dy * dy || 1, t = clamp(((p.x - a.x) * dx + (p.y - a.y) * dy) / l2, 0, 1); return Math.hypot(p.x - a.x - t * dx, p.y - a.y - t * dy); };
    function hit(p) {
      const list = dr.concat(temp);
      for (let i = list.length - 1; i >= 0; i--) {                    // handles of the selected one first
        const d = list[i]; if (d.id != sel) continue; for (const h of handles(d)) if (Math.hypot(h.x - p.x, h.y - p.y) <= 14) return {id: d.id, part: h.part};
      }
      for (let i = list.length - 1; i >= 0; i--) {
        const d = list[i], A = d.a && d.a.t != null && d.a.p != null ? ptOf(d.a) : null, B = d.b ? ptOf(d.b) : null; let ok = false;
        if (d.k == "trend" || d.k == "measure" || d.k == "fib") ok = dseg(p, A, B) <= 9 || (d.k == "fib" && FIB.some(f => Math.abs(yOfP(d.b.p + (d.a.p - d.b.p) * f) - p.y) <= 6 && p.x >= Math.min(A.x, B.x)));
        else if (d.k == "hline") ok = Math.abs(yOfP(d.a.p) - p.y) <= 9; else if (d.k == "vline") ok = Math.abs(xOfT(d.a.t) - p.x) <= 9;
        else if (d.k == "rect") { const x0 = Math.min(A.x, B.x), x1 = Math.max(A.x, B.x), y0 = Math.min(A.y, B.y), y1 = Math.max(A.y, B.y); ok = p.x >= x0 - 6 && p.x <= x1 + 6 && p.y >= y0 - 6 && p.y <= y1 + 6; }
        else if (d.k == "text") ok = p.x >= A.x - 4 && p.x <= A.x + 140 && p.y >= A.y - 22 && p.y <= A.y + 6;
        if (ok) return {id: d.id, part: "body"};
      }
      return null;
    }
    function askText(p, cb) {
      const inp = document.createElement("input"); inp.className = "ch-textin"; inp.placeholder = "Note..."; inp.maxLength = 40; inp.style.left = clamp(p.x, 4, wrap.clientWidth - 150) + "px"; inp.style.top = Math.max(4, p.y - 14) + "px";
      wrap.appendChild(inp); inp.focus(); let done = false;
      const fin = ok => { if (done) return; done = true; const v = inp.value.trim(); inp.remove(); if (ok && v) cb(v); };
      inp.onkeydown = e => { if (e.key == "Enter") fin(true); else if (e.key == "Escape") fin(false); }; inp.onblur = () => fin(true);
    }
    function commit(d) { snap(); if (d.k == "measure") temp = [d]; else dr.push(d); sel = d.id; saveDraw(); tool = "cursor"; bars(); sched(); }

    function down(p, touch) {
      if (!D || !D.n || !L) return; ptr = p;
      if (p.y > mainH()) { g = {kind: "pan", x0: p.x, y0: p.y, off0: view.off, moved: false}; return; }
      if (["trend", "rect", "fib", "measure"].includes(tool)) { draft = {id: uid(), k: tool, a: dataOf(p), b: dataOf(p), col: st.col}; g = {kind: "draw", x0: p.x, y0: p.y, moved: false}; return; }
      if (["hline", "vline", "text", "alarm"].includes(tool)) { g = {kind: "place", x0: p.x, y0: p.y, p, moved: false}; return; }
      const h = hit(p);
      if (h) { sel = h.id; const d = all().find(x => x.id == h.id); g = {kind: "drag", id: h.id, part: h.part, x0: p.x, y0: p.y, moved: false, init: JSON.parse(JSON.stringify(d)),
        ia: d.a && d.a.t != null && d.a.p != null ? ptOf(d.a) : null, ib: d.b ? ptOf(d.b) : null, snapped: false}; bars(); sched(); }
      else { if (sel) { sel = null; bars(); } g = {kind: "pan", x0: p.x, y0: p.y, off0: view.off, moved: false}; }
    }
    function move(p) {
      if (!D || !D.n || !L) return;
      if (!g) { view.cur = clamp(Math.floor(p.x / L.w) + L.start, 0, D.n - 1); view.curY = p.y <= mainH() ? p.y : null; sched(); return; }
      if (Math.hypot(p.x - g.x0, (g.y0 == null ? 0 : p.y - g.y0)) > 5) g.moved = true;
      if (g.kind == "draw") { draft.b = dataOf(p); sched(); }
      else if (g.kind == "drag" && g.moved) {
        const d = all().find(x => x.id == g.id); if (!d) return; if (!g.snapped) { snap(); g.snapped = true; } const dx = p.x - g.x0, dy = p.y - g.y0, I = g.init;
        if (d.k == "hline") d.a = {t: I.a.t, p: pOfY(g.ia.y + dy)}; else if (d.k == "vline") d.a = {t: tOfX(g.ia.x + dx), p: I.a.p};
        else if (g.part == "a" || g.part == "body") d.a = dataOf({x: g.ia.x + dx, y: g.ia.y + dy});
        if (d.b && (g.part == "b" || g.part == "body")) d.b = dataOf({x: g.ib.x + dx, y: g.ib.y + dy});
        sched();
      } else if (g.kind == "pan" && g.moved) { view.off = g.off0 + (p.x - g.x0) / L.w; view.cur = null; sched(); }
    }
    function up(p) {
      const gg = g; g = null; if (!gg || !D || !D.n || !L) return;
      if (gg.kind == "draw") { const d = draft; draft = null; if (gg.moved && Math.hypot(ptOf(d.a).x - ptOf(d.b).x, ptOf(d.a).y - ptOf(d.b).y) > 8) commit(d); else sched(); }
      else if (gg.kind == "place") {
        const dd = dataOf(gg.p);
        if (tool == "hline") commit({id: uid(), k: "hline", a: {t: dd.t, p: dd.p}, col: st.col});
        else if (tool == "vline") commit({id: uid(), k: "vline", a: {t: dd.t, p: dd.p}, col: st.col});
        else if (tool == "alarm") { tool = "cursor"; bars(); if (opts.onAlarm) opts.onAlarm(dd.p); }
        else if (tool == "text") askText(gg.p, v => commit({id: uid(), k: "text", a: dd, txt: v, col: st.col}));
      } else if (gg.kind == "drag") { if (gg.moved) saveDraw(); sched(); }
      else if (gg.kind == "pan" && !gg.moved) {
        const now = Date.now(), i = clamp(Math.floor(p.x / L.w) + L.start, 0, D.n - 1);
        if (now - lastTap < 320) { view.count = 90; view.off = 0; view.cur = null; view.curY = null; } else { view.cur = view.cur == i ? null : i; view.curY = view.cur == null ? null : (p.y <= mainH() ? p.y : null); }
        lastTap = now; sched();
      }
    }
    // pinch (two fingers)
    let pinch = null;
    const two = t => ({dx: Math.abs(t[0].clientX - t[1].clientX), dy: Math.abs(t[0].clientY - t[1].clientY), cx: ((t[0].clientX + t[1].clientX) / 2 - wrap.getBoundingClientRect().left) / ((wrap.getBoundingClientRect().width / (wrap.clientWidth || 1)) || 1)});
    function zoomAround(c0, s0, nc, frac) { if (!D || !D.n) return; const center = s0 + frac * c0; nc = clamp(nc, Math.min(10, D.n), D.n); view.count = nc; view.off = D.n - (center - frac * nc + nc); }
    wrap.addEventListener("touchstart", e => {
      if (!D || !D.n || !L) return;
      if (e.touches.length == 2) { const t = two(e.touches); pinch = {dx0: Math.max(t.dx, 1), dy0: Math.max(t.dy, 1), c0: L.count, s0: L.start, h0: st.h, mode: t.dx >= t.dy ? "h" : "v"}; g = null; draft = null; }
      else if (e.touches.length == 1) down(pt(e.touches[0]), true);
    }, {passive: true});
    wrap.addEventListener("touchmove", e => {
      if (!D || !D.n || !L) return;
      if (pinch && e.touches.length == 2) { e.preventDefault(); const t = two(e.touches);
        if (pinch.mode == "h") zoomAround(pinch.c0, pinch.s0, pinch.c0 * pinch.dx0 / Math.max(t.dx, 12), clamp(t.cx / (L.W - R), 0, 1)); else if (!opts.fit) st.h = clamp(Math.round(pinch.h0 * Math.max(t.dy, 12) / pinch.dy0), 200, 760); sched(); }
      else if (g && e.touches.length == 1) {
        const p = pt(e.touches[0]);
        if (g.kind == "pan") {
          // Decide ONCE, early in the gesture, whether this is a sideways chart pan or a vertical page scroll.
          // Earlier this only ever looked at sideways movement, so normal finger wobble while scrolling the
          // PAGE got mistaken for a chart pan and froze the whole screen in place.
          // Biased toward "this is a page scroll": real fingers wobble sideways a little even on a straight-down
          // swipe, so a chart pan only wins when it is CLEARLY more sideways than up-down, not just barely more.
          if (!g.dir) { const dx = Math.abs(p.x - g.x0), dy = Math.abs(p.y - g.y0); if (dx > 10 || dy > 10) g.dir = dx > dy * 1.6 ? "h" : "v"; }
          if (g.dir == "h") { e.preventDefault(); move(p); }           // a real chart pan: take over, scroll the candles
          // g.dir == "v" (or not decided yet): leave the touch alone so the page scrolls normally
        } else { e.preventDefault(); move(p); }
      }
    }, {passive: false});
    wrap.addEventListener("touchend", e => {
      if (pinch && e.touches.length < 2) { save(); pinch = null; g = null; return; }
      if (e.touches.length == 0 && g) up(pt(e.changedTouches[0]));
    }, {passive: true});
    wrap.addEventListener("mousedown", e => { if (e.target.tagName == "INPUT") return; down(pt(e), false); });
    wrap.addEventListener("mousemove", e => move(pt(e)));
    window.addEventListener("mouseup", e => { if (g) up(pt(e)); });
    wrap.addEventListener("mouseleave", () => { if (!g) { view.cur = null; view.curY = null; sched(); } });
    wrap.addEventListener("dblclick", () => { view.count = 90; view.off = 0; view.cur = null; sched(); });
    wrap.addEventListener("wheel", e => { if (!D || !D.n || !L) return; e.preventDefault(); zoomAround(L.count, L.start, L.count * (e.deltaY > 0 ? 1.15 : .87), clamp(pt(e).x / (L.W - R), 0, 1)); sched(); }, {passive: false});
    const onResize = () => { if (!host.isConnected) window.removeEventListener("resize", onResize); else sched(); };
    window.addEventListener("resize", onResize);
    if (window.ResizeObserver) new ResizeObserver(() => sched()).observe(wrap);
    new MutationObserver(() => sched()).observe(document.documentElement, {attributes: true, attributeFilter: ["data-theme"]});   // redraw when the theme changes

    bars(); sync(); load(true);
    return {
      setLive(p) { live = p; if (D && D.n) { process(raw); sched(); } },
      setScale(k) { if (k != scale) { scale = k; if (raw) { process(raw); sched(); } } },
      setLines(a) { lines = a || []; sched(); },
      setZones(z) { ZN = z; sched(); },
      setDom(d) { DM = d; sched(); },
      setFlow(f) { FL = f; sched(); },
      reload() { load(true); },
    };
  }
  return {create};
})();
