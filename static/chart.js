// NAXIS chart: candles + indicators (EMA, VWAP, Bollinger, Volume, RSI, MACD, ATR), pinch zoom, drag, adjustable height.
// Gestures: two fingers apart/together LEFT-RIGHT = zoom candles, two fingers UP-DOWN = chart height, one finger drag = move,
// tap = crosshair, double tap = reset. Mouse: drag, wheel = zoom, hover = crosshair.
const NChart = (() => {
  const COL = {up: "#2ee59d", dn: "#ff5470", grid: "rgba(255,255,255,.06)", txt: "#8b96ad", ema9: "#ffd166", ema21: "#b388ff",
    ema50: "#4cc2ff", vwap: "#ff9f43", bb: "#7d8bab", rsi: "#4cc2ff", macd: "#4cc2ff", sig: "#ff9f43", atr: "#d4a5ff"};
  const CHIPS = [["ema", "EMA"], ["vwap", "VWAP"], ["bb", "Bollinger"], ["vol", "Volume"], ["rsi", "RSI"], ["macd", "MACD"], ["atr", "ATR"]];
  const R = 64, SUB_H = 96;
  const fmt = p => p == null ? "–" : (Math.abs(p) < 1 ? p.toFixed(6) : Math.abs(p) < 100 ? p.toFixed(3) : p.toFixed(2));
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const load = () => { try { return JSON.parse(localStorage.getItem("naxis_chart") || "{}"); } catch (e) { return {}; } };
  const save = o => { try { localStorage.setItem("naxis_chart", JSON.stringify(o)); } catch (e) { /* storage may be blocked */ } };

  function create(host) {
    const st = Object.assign({ema: 1, vwap: 1, vol: 1, rsi: 1, bb: 0, macd: 0, atr: 0, h: 340}, load());
    const view = {count: 90, off: 0, cur: null};
    let D = null, raf = 0, L = null;
    host.innerHTML = `<div class="ch-bar"></div><div class="ch-wrap"></div><div class="ch-tip muted">Tap the chart to read a candle.</div>
      <div class="ch-help muted">Two fingers left-right: zoom candles. Two fingers up-down: chart height. One finger: move. Double tap: reset.</div>`;
    const bar = host.children[0], wrap = host.children[1], tipEl = host.children[2], cvs = {};

    function drawBar() {
      bar.innerHTML = CHIPS.map(([k, l]) => `<button class="chip ${st[k] ? "on" : ""}" data-k="${k}">${l}</button>`).join("") +
        `<span class="chip-sp"></span><button class="chip" data-a="-" title="Shorter">−</button><button class="chip" data-a="+" title="Taller">+</button><button class="chip" data-a="r">Reset</button>`;
    }
    bar.onclick = e => {
      const b = e.target.closest("button"); if (!b) return;
      if (b.dataset.k) st[b.dataset.k] = st[b.dataset.k] ? 0 : 1;
      else if (b.dataset.a == "+") st.h = clamp(st.h + 60, 200, 760);
      else if (b.dataset.a == "-") st.h = clamp(st.h - 60, 200, 760);
      else if (b.dataset.a == "r") { view.count = 90; view.off = 0; view.cur = null; st.h = 340; }
      save(st); drawBar(); sched();
    };

    const panels = () => ["main"].concat(["rsi", "macd", "atr"].filter(k => st[k]));
    function sync() {
      const want = panels();
      Object.keys(cvs).forEach(k => { if (!want.includes(k)) { cvs[k].remove(); delete cvs[k]; } });
      want.forEach(k => {
        if (!cvs[k]) { cvs[k] = document.createElement("canvas"); cvs[k].className = "ch-cv"; }
        cvs[k].style.height = (k == "main" ? st.h : SUB_H) + "px"; wrap.appendChild(cvs[k]);
      });
    }

    function process(d, live) {
      const cs = d.candles || [];
      D = {n: cs.length, t: cs.map(r => r[0]), o: cs.map(r => r[1]), h: cs.map(r => r[2]), l: cs.map(r => r[3]), c: cs.map(r => r[4]), v: cs.map(r => r[5]),
        ind: d.ind || {}, rsi: d.rsi || [], pos: d.positions || [], note: d.candle_note, hasVol: !!(d.ind && d.ind.has_volume)};
      if (live && D.n) { const i = D.n - 1; D.c[i] = live; D.h[i] = Math.max(D.h[i], live); D.l[i] = Math.min(D.l[i], live); }
    }

    function range() {
      const N = D.n, count = Math.round(clamp(view.count, Math.min(15, N), N));
      view.count = count; view.off = clamp(view.off, 0, N - count);
      const end = N - Math.round(view.off);
      return {N, count, start: end - count, end};
    }
    function prep(cv) {
      const dpr = window.devicePixelRatio || 1, W = cv.clientWidth, H = cv.clientHeight;
      cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
      const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H); g.font = "11px system-ui,sans-serif";
      return [g, W, H];
    }
    function polyline(g, arr, L, y, col, lw) {
      g.strokeStyle = col; g.lineWidth = lw || 1.4; g.beginPath(); let on = false;
      for (let i = Math.max(0, L.start); i < L.end; i++) { const v = arr[i]; if (v == null) { on = false; continue; } on ? g.lineTo(L.x(i), y(v)) : (g.moveTo(L.x(i), y(v)), on = true); }
      g.stroke(); g.lineWidth = 1;
    }
    function legend(g, items) {
      let x = 8; items.forEach(([t, c]) => { g.fillStyle = c; g.fillText(t, x, 13); x += g.measureText(t).width + 12; });
    }

    function drawMain() {
      const [g, W, H] = prep(cvs.main), T = 20, B = 16, ph = H - B, i0 = view.cur != null ? view.cur : L.end - 1, ind = D.ind;
      let hi = -Infinity, lo = Infinity;
      for (let i = L.start; i < L.end; i++) {
        hi = Math.max(hi, D.h[i]); lo = Math.min(lo, D.l[i]);
        if (st.bb && ind.bb_up && ind.bb_up[i] != null) { hi = Math.max(hi, ind.bb_up[i]); lo = Math.min(lo, ind.bb_lo[i]); }
      }
      D.pos.forEach(p => { if (p.target_price < hi * 1.5) hi = Math.max(hi, p.target_price); if (p.stop_price > lo * .5) lo = Math.min(lo, p.stop_price); });
      const pad = (hi - lo) * .06 || hi * .01; hi += pad; lo -= pad;
      const y = p => T + (hi - p) / (hi - lo) * (ph - T);
      g.fillStyle = COL.txt; g.strokeStyle = COL.grid; g.lineWidth = 1;
      for (let i = 0; i <= 4; i++) { const p = lo + (hi - lo) * i / 4, yy = y(p); g.beginPath(); g.moveTo(0, yy); g.lineTo(W - R, yy); g.stroke(); g.fillText(fmt(p), W - R + 6, yy + 4); }
      const span = (D.t[L.end - 1] - D.t[L.start]) > 86400;
      for (let k = 0; k < 4; k++) {
        const i = L.start + Math.floor(L.count * (k + .5) / 4), d = new Date(D.t[i] * 1000);
        g.fillText(span ? d.toLocaleDateString([], {month: "short", day: "numeric"}) + " " + d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"}) : d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"}), L.x(i) - 18, H - 3);
      }
      if (st.bb && ind.bb_up) {
        g.beginPath(); let first = -1;
        for (let i = L.start; i < L.end; i++) if (ind.bb_up[i] != null) { first < 0 && (first = i); i == first ? g.moveTo(L.x(i), y(ind.bb_up[i])) : g.lineTo(L.x(i), y(ind.bb_up[i])); }
        for (let i = L.end - 1; i >= L.start; i--) if (ind.bb_lo[i] != null) g.lineTo(L.x(i), y(ind.bb_lo[i]));
        g.fillStyle = "rgba(125,139,171,.10)"; g.fill();
        polyline(g, ind.bb_up, L, y, COL.bb, 1); polyline(g, ind.bb_lo, L, y, COL.bb, 1);
      }
      if (st.vol && D.hasVol) {
        let vmax = 0; for (let i = L.start; i < L.end; i++) vmax = Math.max(vmax, D.v[i]); vmax = vmax || 1;
        g.globalAlpha = .32;
        for (let i = L.start; i < L.end; i++) { const bh = D.v[i] / vmax * ph * .18; g.fillStyle = D.c[i] >= D.o[i] ? COL.up : COL.dn; g.fillRect(L.x(i) - L.w * .35, ph - bh, Math.max(1, L.w * .7), bh); }
        g.globalAlpha = 1;
      }
      for (let i = L.start; i < L.end; i++) {
        const x = L.x(i), col = D.c[i] >= D.o[i] ? COL.up : COL.dn, yo = y(D.o[i]), yc = y(D.c[i]);
        g.strokeStyle = col; g.fillStyle = col; g.beginPath(); g.moveTo(x, y(D.h[i])); g.lineTo(x, y(D.l[i])); g.stroke();
        g.fillRect(x - L.w * .35, Math.min(yo, yc), Math.max(1, L.w * .7), Math.max(1, Math.abs(yo - yc)));
      }
      const items = [];
      if (st.ema) { polyline(g, ind.ema9 || [], L, y, COL.ema9); polyline(g, ind.ema21 || [], L, y, COL.ema21); polyline(g, ind.ema50 || [], L, y, COL.ema50);
        items.push(["EMA9 " + fmt((ind.ema9 || [])[i0]), COL.ema9], ["21 " + fmt((ind.ema21 || [])[i0]), COL.ema21], ["50 " + fmt((ind.ema50 || [])[i0]), COL.ema50]); }
      if (st.vwap && D.hasVol) { polyline(g, ind.vwap || [], L, y, COL.vwap, 1.6); items.push(["VWAP " + fmt((ind.vwap || [])[i0]), COL.vwap]); }
      if (st.bb && ind.bb_up) items.push(["Boll " + fmt(ind.bb_lo[i0]) + " - " + fmt(ind.bb_up[i0]), COL.bb]);
      if (st.vwap && !D.hasVol) items.push(["VWAP needs volume", COL.txt]);
      legend(g, items);
      D.pos.forEach(p => [[p.entry_price, "#4cc2ff", "buy"], [p.stop_price, COL.dn, "stop"], [p.target_price, COL.up, "target"]].forEach(([v, c, l]) => {
        if (v < lo || v > hi) return; g.strokeStyle = c; g.setLineDash([5, 4]); g.beginPath(); g.moveTo(0, y(v)); g.lineTo(W - R, y(v)); g.stroke(); g.setLineDash([]); g.fillStyle = c; g.fillText(l, 6, y(v) - 3); }));
      const lc = D.c[D.n - 1], lcol = lc >= D.o[D.n - 1] ? COL.up : COL.dn, ly = clamp(y(lc), T, ph);
      g.fillStyle = lcol; g.fillRect(W - R, ly - 9, R, 18); g.fillStyle = "#04120b"; g.fillText(fmt(lc), W - R + 4, ly + 4);
      if (view.cur != null && view.cur >= L.start && view.cur < L.end) {
        g.strokeStyle = "rgba(255,255,255,.35)"; g.setLineDash([3, 3]); g.beginPath(); g.moveTo(L.x(view.cur), T); g.lineTo(L.x(view.cur), ph); g.moveTo(0, y(D.c[view.cur])); g.lineTo(W - R, y(D.c[view.cur])); g.stroke(); g.setLineDash([]);
      }
      L.W = W;
    }

    function drawSub(k) {
      const [g, W, H] = prep(cvs[k]), T = 16, B = 4, h = H - T - B, i0 = view.cur != null ? view.cur : L.end - 1, ind = D.ind;
      g.strokeStyle = COL.grid; g.strokeRect(0.5, 0.5, W - R, H - 1);
      if (k == "rsi") {
        const y = v => T + (100 - v) / 100 * h, a = D.rsi;
        g.setLineDash([4, 4]); [30, 70].forEach(v => { g.beginPath(); g.moveTo(0, y(v)); g.lineTo(W - R, y(v)); g.stroke(); g.fillStyle = COL.txt; g.fillText(v, W - R + 6, y(v) + 4); }); g.setLineDash([]);
        polyline(g, a, L, y, COL.rsi, 1.5); legend(g, [["RSI 14  " + (a[i0] == null ? "–" : a[i0].toFixed(1)), COL.rsi]]);
      } else if (k == "macd") {
        const m = ind.macd || [], s = ind.macd_signal || [], hh = ind.macd_hist || []; let mx = 1e-12;
        for (let i = L.start; i < L.end; i++) [m[i], s[i], hh[i]].forEach(v => { if (v != null) mx = Math.max(mx, Math.abs(v)); });
        const y = v => T + (mx - v) / (2 * mx) * h;
        g.strokeStyle = COL.grid; g.beginPath(); g.moveTo(0, y(0)); g.lineTo(W - R, y(0)); g.stroke(); g.fillStyle = COL.txt; g.fillText(fmt(mx), W - R + 6, T + 8); g.fillText(fmt(-mx), W - R + 6, H - 6);
        for (let i = L.start; i < L.end; i++) if (hh[i] != null) { g.fillStyle = hh[i] >= 0 ? "rgba(46,229,157,.55)" : "rgba(255,84,112,.55)"; g.fillRect(L.x(i) - L.w * .35, Math.min(y(0), y(hh[i])), Math.max(1, L.w * .7), Math.abs(y(hh[i]) - y(0))); }
        polyline(g, m, L, y, COL.macd, 1.4); polyline(g, s, L, y, COL.sig, 1.4);
        legend(g, [["MACD 12,26,9  " + fmt(m[i0]), COL.macd], ["signal " + fmt(s[i0]), COL.sig]]);
      } else if (k == "atr") {
        const a = ind.atr || []; let mn = Infinity, mx = -Infinity;
        for (let i = L.start; i < L.end; i++) if (a[i] != null) { mn = Math.min(mn, a[i]); mx = Math.max(mx, a[i]); }
        if (mn == Infinity) { legend(g, [["ATR 14  not enough candles yet", COL.txt]]); return; }
        const pad = (mx - mn) * .1 || mx * .1 || 1, y = v => T + (mx + pad - v) / (mx - mn + 2 * pad) * h;
        g.fillStyle = COL.txt; g.fillText(fmt(mx), W - R + 6, T + 8); g.fillText(fmt(mn), W - R + 6, H - 6);
        polyline(g, a, L, y, COL.atr, 1.5);
        legend(g, [["ATR 14  " + fmt(a[i0]) + (a[i0] ? "  (" + (a[i0] / D.c[i0] * 100).toFixed(2) + "% of price per candle)" : ""), COL.atr]]);
      }
    }

    function tip() {
      const i = view.cur != null ? view.cur : D.n - 1; if (i < 0 || i >= D.n) return;
      const ind = D.ind, r = D.rsi[i];
      tipEl.textContent = new Date(D.t[i] * 1000).toLocaleString([], {month: "short", day: "numeric", hour: "2-digit", minute: "2-digit"}) +
        "   O " + fmt(D.o[i]) + "  H " + fmt(D.h[i]) + "  L " + fmt(D.l[i]) + "  C " + fmt(D.c[i]) + (D.hasVol ? "  Vol " + Math.round(D.v[i]).toLocaleString() : "") +
        (r != null ? "  RSI " + r.toFixed(0) : "") + (ind.atr && ind.atr[i] ? "  ATR " + fmt(ind.atr[i]) : "");
    }

    function draw() {
      raf = 0; sync();
      if (!D) return;
      if (!D.n) { const [g] = prep(cvs.main); g.fillStyle = COL.txt; g.fillText(D.note || "Loading candles for this coin... (first open can take a few seconds)", 16, 28); return; }
      const r = range(); L = {N: r.N, count: r.count, start: r.start, end: r.end, W: wrap.clientWidth};
      L.w = (L.W - R) / L.count; L.x = i => (i - L.start + .5) * L.w;
      drawMain(); panels().slice(1).forEach(drawSub); tip();
    }
    function sched() { if (!raf) raf = requestAnimationFrame(draw); }

    // ---- gestures --------------------------------------------------------------------------------------------------
    const idxAt = x => L ? clamp(L.start + Math.floor(x / L.w), 0, D.n - 1) : null;
    const xRel = t => t.clientX - wrap.getBoundingClientRect().left;
    let drag = null, pinch = null, lastTap = 0;
    const gap = t => ({dx: Math.abs(t[0].clientX - t[1].clientX), dy: Math.abs(t[0].clientY - t[1].clientY), cx: (t[0].clientX + t[1].clientX) / 2 - wrap.getBoundingClientRect().left});
    function zoomAround(count0, start0, newCount, frac) {
      if (!D || !D.n) return;
      const center = start0 + frac * count0; newCount = clamp(newCount, Math.min(15, D.n), D.n);
      const end = center - frac * newCount + newCount; view.count = newCount; view.off = D.n - end;
    }
    wrap.addEventListener("touchstart", e => {
      if (!D || !D.n || !L) return;
      if (e.touches.length == 2) {
        const g2 = gap(e.touches); pinch = {dx0: Math.max(g2.dx, 1), dy0: Math.max(g2.dy, 1), count0: L.count, start0: L.start, h0: st.h, mode: g2.dx >= g2.dy ? "h" : "v"}; drag = null;
      } else if (e.touches.length == 1) { drag = {x: e.touches[0].clientX, y: e.touches[0].clientY, off0: view.off, moved: false}; pinch = null; }
    }, {passive: true});
    wrap.addEventListener("touchmove", e => {
      if (!D || !D.n || !L) return;
      if (pinch && e.touches.length == 2) {
        e.preventDefault(); const g2 = gap(e.touches);
        if (pinch.mode == "h") zoomAround(pinch.count0, pinch.start0, pinch.count0 * pinch.dx0 / Math.max(g2.dx, 12), clamp(g2.cx / (L.W - R), 0, 1));
        else { st.h = clamp(Math.round(pinch.h0 * Math.max(g2.dy, 12) / pinch.dy0), 200, 760); }
        sched();
      } else if (drag && e.touches.length == 1) {
        const dx = e.touches[0].clientX - drag.x, dy = e.touches[0].clientY - drag.y;
        if (!drag.moved && Math.abs(dx) > 6 && Math.abs(dx) > Math.abs(dy)) drag.moved = true;
        if (drag.moved) { e.preventDefault(); view.off = drag.off0 + dx / L.w; sched(); }
      }
    }, {passive: false});
    wrap.addEventListener("touchend", e => {
      if (pinch && e.touches.length < 2) { save(st); pinch = null; drag = null; return; }
      if (drag && !drag.moved && e.touches.length == 0) {
        const t = e.changedTouches[0], now = Date.now(), i = idxAt(xRel(t));
        if (now - lastTap < 320) { view.count = 90; view.off = 0; view.cur = null; }
        else view.cur = view.cur == i ? null : i;
        lastTap = now; sched();
      }
      drag = null;
    }, {passive: true});
    // mouse
    let md = null;
    wrap.addEventListener("mousedown", e => { md = {x: e.clientX, off0: view.off, moved: false}; });
    window.addEventListener("mouseup", () => { md = null; });
    wrap.addEventListener("mousemove", e => {
      if (!D || !D.n || !L) return;
      if (md) { const dx = e.clientX - md.x; if (Math.abs(dx) > 3) md.moved = true; view.off = md.off0 + dx / L.w; }
      else view.cur = idxAt(xRel(e));
      sched();
    });
    wrap.addEventListener("mouseleave", () => { view.cur = null; sched(); });
    wrap.addEventListener("dblclick", () => { view.count = 90; view.off = 0; view.cur = null; sched(); });
    wrap.addEventListener("wheel", e => {
      if (!D || !D.n || !L) return; e.preventDefault();
      zoomAround(L.count, L.start, L.count * (e.deltaY > 0 ? 1.15 : 0.87), clamp(xRel(e) / (L.W - R), 0, 1)); sched();
    }, {passive: false});
    const onResize = () => { if (!host.isConnected) window.removeEventListener("resize", onResize); else sched(); };
    window.addEventListener("resize", onResize);

    drawBar(); sync();
    return {update(d, live) { process(d, live); sched(); }};
  }
  return {create};
})();
