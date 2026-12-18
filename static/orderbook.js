// Order book panel for the coin page: who is buying, who is selling, how much, and what it means.
// Buyers = people waiting to buy (bids). Sellers = people waiting to sell (asks). Refreshes every 4 seconds while the page is open.
function orderBookPanel(host, sym) {
  const st = {sort: "price", more: false};
  let last = null;
  const fp = p => p >= 100 ? p.toFixed(2) : p >= 1 ? p.toFixed(4) : Number(p.toPrecision(4)).toString();
  const fq = q => q >= 1e6 ? (q / 1e6).toFixed(2) + "M" : q >= 1e3 ? (q / 1e3).toFixed(1) + "k" : q >= 10 ? q.toFixed(1) : q >= 1 ? q.toFixed(2) : Number(q.toPrecision(3)).toString();
  const fv = v => v >= 1e6 ? (v / 1e6).toFixed(2) + "M" : v >= 1e3 ? (v / 1e3).toFixed(1) + "k" : v.toFixed(0);
  const sl = v => v == null ? "<span class='warn'>too thin</span>" : v.toFixed(2) + "%";
  host.innerHTML = `<div class="card obcard"><div class="obhead"><h2>Order book: who is buying and selling</h2><span class="muted" id="obsrc"></span></div><div id="obbody"><div class="skel" style="height:120px"></div></div></div>`;
  const body = host.querySelector("#obbody");

  function drawDepth(a) {
    const cv = body.querySelector("#obdepth"); if (!cv) return;
    const dpr = window.devicePixelRatio || 1, W = cv.clientWidth, H = cv.clientHeight; cv.width = W * dpr; cv.height = H * dpr;
    const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H); g.font = "10px system-ui,sans-serif";
    const bids = a.bids.slice().reverse(), asks = a.asks, lo = bids[0].price, hi = asks[asks.length - 1].price;
    const vmax = Math.max(a.bids[a.bids.length - 1].cum_value, asks[asks.length - 1].cum_value) || 1;
    const x = p => (p - lo) / (hi - lo || 1) * (W - 2) + 1, y = v => H - 14 - v / vmax * (H - 24);
    const area = (pts, col, fill) => {
      g.beginPath(); g.moveTo(x(pts[0][0]), H - 14);
      pts.forEach(([p, v], i) => { if (i) g.lineTo(x(p), y(pts[i - 1][1])); g.lineTo(x(p), y(v)); });
      g.lineTo(x(pts[pts.length - 1][0]), H - 14); g.closePath(); g.fillStyle = fill; g.fill();
      g.beginPath(); pts.forEach(([p, v], i) => { if (i) g.lineTo(x(p), y(pts[i - 1][1])); i ? g.lineTo(x(p), y(v)) : g.moveTo(x(p), y(v)); }); g.strokeStyle = col; g.lineWidth = 1.5; g.stroke();
    };
    area(bids.map(r => [r.price, r.cum_value]), "#2ee59d", "rgba(46,229,157,.18)");
    area(asks.map(r => [r.price, r.cum_value]), "#ff5470", "rgba(255,84,112,.18)");
    g.strokeStyle = (getComputedStyle(document.documentElement).getPropertyValue("--chart-cross") || "rgba(255,255,255,.3)").trim(); g.setLineDash([3, 3]); g.beginPath(); g.moveTo(x(a.mid), 0); g.lineTo(x(a.mid), H - 14); g.stroke(); g.setLineDash([]);
    g.fillStyle = (getComputedStyle(document.documentElement).getPropertyValue("--chart-txt") || "#8b96ad").trim(); g.fillText(fp(lo), 2, H - 3); g.fillText(fp(a.mid), Math.max(2, Math.min(W - 40, x(a.mid) - 16)), H - 3); g.fillText(fp(hi), W - 44, H - 3);
  }

  function list(rows, side, wall, a) {
    let r = rows.slice();
    if (st.sort == "qty") r.sort((p, q) => q.qty - p.qty);
    const n = st.more ? 25 : 12; r = r.slice(0, n);
    const mx = Math.max(...r.map(x => x.qty)) || 1;
    return `<div class="oblist ${side}"><div class="obh"><span>Price</span><span>Quantity</span><span>Total</span></div>` +
      r.map(x => `<div class="obrow ${wall && wall.price == x.price ? "wall" : ""}"><i style="width:${(x.qty / mx * 100).toFixed(0)}%"></i><span>${fp(x.price)}</span><span>${fq(x.qty)}</span><span>${fv(x.value)}${wall && wall.price == x.price ? " 🧱" : ""}</span></div>`).join("") + "</div>";
  }

  function scaled(a) {   // show prices and money in the chosen currency (rupees or USDT); quantities stay in coins
    const k = conv(sym); if (k == 1) return a; const row = r => Object.assign({}, r, {price: r.price * k, value: r.value * k, cum_value: r.cum_value * k});
    const w = x => x && Object.assign({}, x, {price: x.price * k, value: x.value * k});
    return Object.assign({}, a, {bids: a.bids.map(row), asks: a.asks.map(row), mid: a.mid * k, total_buy: a.total_buy * k, total_sell: a.total_sell * k,
      bands: a.bands.map(b => Object.assign({}, b, {buy: b.buy * k, sell: b.sell * k})), walls: {bid: w(a.walls.bid), ask: w(a.walls.ask)}});
  }
  function render(a0) {
    last = a0; const a = scaled(a0);
    const buy = Math.round(a.buy_share), cl = a.pressure > .08 ? "up" : a.pressure < -.08 ? "down" : "muted";
    const b1 = a.bands[1], sp = a.spread_pct;
    host.querySelector("#obsrc").textContent = (a.feed || "") + " · updated just now";
    body.innerHTML = `
      <div class="obverdict"><span class="pill2 ${cl}">${esc(a.verdict)}</span><span class="muted">Buy pressure ${buy}% vs sell pressure ${100 - buy}%</span></div>
      <div class="pbar"><i class="b" style="width:${buy}%"><b>Buyers ${buy}%</b></i><i class="s" style="width:${100 - buy}%"><b>Sellers ${100 - buy}%</b></i></div>
      <div class="obtiles">
        <div><span>Spread</span><b class="${sp > 1.5 ? "warn" : ""}">${sp.toFixed(2)}%</b></div>
        <div><span>Liquidity</span><b class="${a.liquidity.includes("thin") ? "warn" : ""}">${esc(a.liquidity)}</b></div>
        <div><span>Within 1%: buy</span><b class="up">${fv(b1.buy)}</b></div>
        <div><span>Within 1%: sell</span><b class="down">${fv(b1.sell)}</b></div>
        <div><span>Price lean</span><b class="${cls(a.micro_tilt_pct)}">${a.micro_tilt_pct >= 0 ? "toward buyers" : "toward sellers"}</b></div>
        <div><span>Total waiting</span><b>${fv(a.total_buy)} / ${fv(a.total_sell)}</b></div>
      </div>
      <canvas id="obdepth" class="obdepth"></canvas>
      <div class="muted obcap">Depth chart: how much money is waiting to buy (green) and sell (red) at each price. Steep walls are big orders.</div>
      <div class="row obctl"><button class="chip ${st.sort == "price" ? "on" : ""}" data-s="price">Best price first</button><button class="chip ${st.sort == "qty" ? "on" : ""}" data-s="qty">Largest quantity first</button><span class="chip-sp"></span><button class="chip" data-m="1">${st.more ? "Show fewer" : "Show 25"}</button></div>
      <div class="obgrid"><div><div class="obtitle up">Buyers (waiting to buy)</div>${list(a.bids, "bid", a.walls.bid, a)}</div><div><div class="obtitle down">Sellers (waiting to sell)</div>${list(a.asks, "ask", a.walls.ask, a)}</div></div>
      <table class="obslip"><thead><tr><th>If you trade now</th><th>Buy costs extra</th><th>Sell gets less</th></tr></thead><tbody>
        ${["100", "1000", "5000"].map(k => `<tr><td>$${Number(k).toLocaleString()}</td><td>${sl(a.slippage[k].buy)}</td><td>${sl(a.slippage[k].sell)}</td></tr>`).join("")}</tbody></table>
      <div class="obnotes"><b>What this means</b><ul>${a.notes.map(n => `<li>${esc(fx.mode == "INR" ? atext({message: n, symbol: sym}) : n)}</li>`).join("")}</ul>
      <div class="muted">An order book is a snapshot and big orders can be placed or pulled in a second. NAXIS also feeds this into its "flow" prediction and judges it later, so you can see if it really helps.</div></div>`;
    body.querySelectorAll("[data-s]").forEach(b => b.onclick = () => { st.sort = b.dataset.s; render(last); });
    body.querySelector("[data-m]").onclick = () => { st.more = !st.more; render(last); };
    drawDepth(a);
  }

  async function draw() {
    try {
      const a = await api("/api/orderbook?symbol=" + encodeURIComponent(sym));
      if (a.error) { body.innerHTML = `<div class="note">${esc(a.error)}</div>`; return; }
      if (!a.ok) { body.innerHTML = `<div class="note">${esc(a.note || "No order book data right now.")}</div>`; return; }
      render(a);
    } catch (e) { if (!last) body.innerHTML = `<div class="note">Could not load the order book: ${esc(e.message)}</div>`; }
  }
  if (window.__obTimer) clearInterval(window.__obTimer);
  draw(); window.__obTimer = setInterval(() => { if (host.isConnected) draw(); else clearInterval(window.__obTimer); }, 4000);
  window.addEventListener("resize", () => { if (last && host.isConnected) drawDepth(scaled(last)); });
}

// DeepDOM: order book depth over time (heatmap) + real trades + volume by price + suspected icebergs.
function drawDeepDom(cv, d, k = 1) {
  const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim(), z = cv.getBoundingClientRect().width / (cv.clientWidth || 1) || 1, dpr = (window.devicePixelRatio || 1) * z, W = cv.clientWidth, H = cv.clientHeight;
  cv.width = W * dpr; cv.height = H * dpr; const c = cv.getContext("2d"); c.setTransform(dpr, 0, 0, dpr, 0, 0); c.clearRect(0, 0, W, H); c.font = "10px system-ui,sans-serif";
  const S = d.snaps || [];
  if (S.length < 2) { c.fillStyle = css("--chart-txt"); c.fillText(d.note || "Collecting order book depth... keep this coin open for a minute.", 10, 22); return; }
  const mid = S[S.length - 1].mid; let lo = mid * 0.992, hi = mid * 1.008;
  (d.icebergs || []).forEach(i => { lo = Math.min(lo, i.price * 0.9993); hi = Math.max(hi, i.price * 1.0007); });
  const PR = 56, x1 = W - PR - 6, t0 = S[0].ts, t1 = S[S.length - 1].ts, X = t => (t - t0) / ((t1 - t0) || 1) * x1, Y = p => H - 16 - (p - lo) / (hi - lo) * (H - 26), cw = Math.max(2, x1 / (S.length - 1) * 1.08), ch = Math.max(2, (d.tick || mid * 1e-4) / (hi - lo) * (H - 26) * 1.05);
  let vmax = 1e-9; S.forEach(s => [...s.b, ...s.a].forEach(l => { if (l[0] >= lo && l[0] <= hi) vmax = Math.max(vmax, l[0] * l[1]); }));
  S.forEach((s, i) => { const x = X(s.ts) - cw / 2;
    s.b.forEach(l => { if (l[0] < lo || l[0] > hi) return; c.fillStyle = `rgba(46,229,157,${Math.min(.95, Math.sqrt(l[0] * l[1] / vmax)) * .85})`; c.fillRect(x, Y(l[0]) - ch / 2, cw, ch); });
    s.a.forEach(l => { if (l[0] < lo || l[0] > hi) return; c.fillStyle = `rgba(255,97,120,${Math.min(.95, Math.sqrt(l[0] * l[1] / vmax)) * .85})`; c.fillRect(x, Y(l[0]) - ch / 2, cw, ch); }); });
  c.beginPath(); S.forEach((s, i) => i ? c.lineTo(X(s.ts), Y(s.mid)) : c.moveTo(X(s.ts), Y(s.mid))); c.strokeStyle = css("--text") || "#fff"; c.globalAlpha = .75; c.lineWidth = 1.2; c.stroke(); c.globalAlpha = 1;
  (d.trades || []).forEach(t => { if (t[0] < t0 || t[1] < lo || t[1] > hi) return; const r = Math.max(1.5, Math.min(6, Math.sqrt(t[1] * t[2]) / 12)); c.beginPath(); c.arc(X(t[0]), Y(t[1]), r, 0, 6.3); c.fillStyle = t[3] == "buy" ? "rgba(120,255,200,.9)" : "rgba(255,150,165,.9)"; c.fill(); });
  const pm = Math.max(1e-9, ...(d.profile || []).map(p => p[1] + p[2]));
  (d.profile || []).forEach(p => { if (p[0] < lo || p[0] > hi) return; const y = Y(p[0]), bw = (p[1] + p[2]) / pm * PR; c.fillStyle = "rgba(46,229,157,.75)"; c.fillRect(x1 + 8, y - ch / 2, bw * p[1] / ((p[1] + p[2]) || 1), ch); c.fillStyle = "rgba(255,97,120,.75)"; c.fillRect(x1 + 8 + bw * p[1] / ((p[1] + p[2]) || 1), y - ch / 2, bw * p[2] / ((p[1] + p[2]) || 1), ch); });
  (d.icebergs || []).forEach(i => { const y = Y(i.price); c.strokeStyle = "#3aa6ff"; c.lineWidth = 2; c.setLineDash([6, 4]); c.beginPath(); c.moveTo(0, y); c.lineTo(x1, y); c.stroke(); c.setLineDash([]); c.lineWidth = 1; c.fillStyle = "#3aa6ff"; c.fillText("🧊 hidden " + (i.side == "bid" ? "buyer" : "seller"), 6, y - 4); });
  c.fillStyle = css("--chart-txt"); const f = v => { v *= k; return v >= 100 ? v.toFixed(2) : v >= 1 ? v.toFixed(3) : v.toPrecision(4); }; c.fillText(f(hi), 4, 11); c.fillText(f(lo), 4, H - 4); c.fillText(f(mid), x1 - 36, Y(mid) - 3);
  c.fillText(Math.round((t1 - t0) / 60) + " min", x1 - 36, H - 4);
}
