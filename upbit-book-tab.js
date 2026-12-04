(function (root, factory) {
  const instance = factory();
  if (typeof module === "object" && module.exports) module.exports = instance;
  if (root) root.upbitBookTab = instance;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const WINDOW_KEY = "skhynix_upbit_book_window";
  const MARKET_KEY = "skhynix_upbit_book_market";
  const READING_FALLBACK = "Read only. No orders.";

  function formatFlowKrw(value) {
    if (!Number.isFinite(value)) return "—";
    const sign = value > 0 ? "+" : value < 0 ? "-" : "";
    const abs = Math.abs(value);
    let body;
    if (abs >= 1e9) body = `${(abs / 1e9).toFixed(abs >= 1e10 ? 0 : 1)}b`;
    else if (abs >= 1e6) body = `${(abs / 1e6).toFixed(1)}m`;
    else if (abs >= 1e3) body = `${Math.round(abs / 1e3)}k`;
    else body = `${Math.round(abs)}`;
    return `${sign}${body}`;
  }

  function formatKrw(value) {
    if (!Number.isFinite(value)) return "—";
    return formatFlowKrw(Math.abs(value)).replace(/^[+-]/, "") || "0";
  }

  function formatSignedPct(value) {
    if (!Number.isFinite(value)) return "—";
    const pct = value * 100;
    return `${pct > 0 ? "+" : ""}${pct.toFixed(2)}%`;
  }

  function formatPrice(value) {
    if (!Number.isFinite(value) || value <= 0) return "—";
    if (value >= 1000) return value.toLocaleString("en-US", { maximumFractionDigits: 0 });
    if (value >= 100) return value.toLocaleString("en-US", { maximumFractionDigits: 2 });
    if (value >= 1) return value.toLocaleString("en-US", { maximumFractionDigits: 4 });
    return value.toLocaleString("en-US", { maximumFractionDigits: 8 });
  }

  function formatAge(ms) {
    if (!Number.isFinite(ms) || ms < 0) return "no book yet";
    if (ms < 1000) return "just now";
    if (ms < 10000) return `${(ms / 1000).toFixed(1)}s ago`;
    return `${Math.round(ms / 1000)}s ago`;
  }

  function esc(value) {
    return String(value ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function tiltWidths(tilt) {
    const clamped = Math.max(-1, Math.min(1, Number(tilt) || 0));
    return {
      bid: clamped > 0 ? Math.round(clamped * 50) : 0,
      ask: clamped < 0 ? Math.round(-clamped * 50) : 0,
    };
  }

  function storedWindow() {
    try {
      return typeof sessionStorage !== "undefined" && sessionStorage.getItem(WINDOW_KEY) === "300" ? 300 : 60;
    } catch (error) {
      return 60;
    }
  }

  function storedMarket() {
    try {
      const value = typeof sessionStorage !== "undefined" ? (sessionStorage.getItem(MARKET_KEY) || "") : "";
      return /^KRW-[A-Z0-9]+$/.test(value) ? value : "";
    } catch (error) {
      return "";
    }
  }

  const CSS = `
    .ubp { color: #172026; font-size: 13px; padding: 8px 4px 24px; }
    .ubp-head { display: flex; justify-content: space-between; gap: 12px; align-items: flex-end; flex-wrap: wrap; margin-bottom: 10px; }
    .ubp h2 { margin: 0; font-size: 18px; font-weight: 750; letter-spacing: -0.02em; }
    .ubp-meta, .ubp-sub, .ubp-reading { color: #64748b; }
    .ubp-meta { font-size: 12px; line-height: 1.45; text-align: right; }
    .ubp-windows { display: flex; gap: 6px; margin: 8px 0 12px; }
    .ubp button { font: inherit; cursor: pointer; }
    .ubp-windows button, .ubp-follow {
      border: 1px solid var(--line, #dbe2e7); background: #fff; color: #172026;
      border-radius: 999px; padding: 6px 12px;
    }
    .ubp-windows button.on { background: #0f172a; color: #fff; border-color: #0f172a; }
    .ubp-banner {
      border: 1px solid #d97706; background: #fffbeb; color: #92400e;
      border-radius: 8px; padding: 8px 10px; margin: 0 0 12px; line-height: 1.45;
    }
    .ubp-error {
      border: 1px solid #fca5a5; background: #fef2f2; color: #991b1b;
      border-radius: 8px; padding: 8px 10px; margin: 0 0 12px;
    }
    .ubp-columns { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; align-items: start; }
    .ubp-col { border: 1px solid var(--line, #dbe2e7); background: #fff; border-radius: 10px; padding: 10px; min-width: 0; }
    .ubp-col.morning { border-color: #d97706; }
    .ubp-col h3 { margin: 0; font-size: 14px; }
    .ubp-sub { margin: 2px 0 8px; font-size: 12px; line-height: 1.4; }
    .ubp-note { color: #92400e; font-size: 12px; margin: 0 0 8px; }
    .ubp-row {
      display: grid; grid-template-columns: minmax(72px, 0.7fr) minmax(88px, 1.1fr) 72px 64px;
      gap: 8px; align-items: center; width: 100%; text-align: left;
      border: 1px solid transparent; background: transparent; border-radius: 8px;
      padding: 6px; color: inherit;
    }
    .ubp-row + .ubp-row { margin-top: 2px; }
    .ubp-row.selected { border-color: #93c5fd; background: #f8fafc; }
    .ubp-row:hover { background: #f8fafc; }
    .ubp-sym { font-weight: 750; }
    .ubp-ko { display: block; color: #64748b; font-size: 11px; font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .ubp-warn { display: inline-block; margin-left: 4px; color: #b45309; font-size: 10px; font-weight: 750; letter-spacing: 0.02em; }
    .ubp-tilt { position: relative; display: block; height: 8px; border-radius: 99px; background: #e2e8f0; overflow: hidden; }
    .ubp-tilt::after { content: ""; position: absolute; left: 50%; top: 0; bottom: 0; width: 1px; background: #94a3b8; }
    .ubp-tilt i { position: absolute; top: 0; bottom: 0; }
    .ubp-tilt .bid { right: 50%; background: #059669; }
    .ubp-tilt .ask { left: 50%; background: #e11d48; }
    .ubp-num { font-variant-numeric: tabular-nums; text-align: right; font-weight: 700; }
    .ubp-num.up, .ubp-px.up { color: #047857; }
    .ubp-num.down, .ubp-px.down { color: #be123c; }
    .ubp-move { font-variant-numeric: tabular-nums; text-align: right; color: #475569; font-size: 12px; }
    .ubp-legend { display: flex; gap: 10px; align-items: center; color: #64748b; font-size: 11px; margin-top: 8px; }
    .ubp-legend b { display: inline-block; width: 10px; height: 8px; border-radius: 2px; margin-right: 3px; }
    .ubp-legend .bid { background: #059669; }
    .ubp-legend .ask { background: #e11d48; }
    .ubp-detail { margin-top: 12px; border: 1px solid var(--line, #dbe2e7); background: #fff; border-radius: 10px; padding: 12px; }
    .ubp-detail h3 { margin: 0 0 4px; font-size: 15px; }
    .ubp-facts { display: flex; flex-wrap: wrap; gap: 8px 14px; color: #334155; font-variant-numeric: tabular-nums; margin-bottom: 10px; }
    .ubp-book { max-width: 920px; }
    .ubp-level {
      display: grid; grid-template-columns: 52px 1fr auto auto 1fr 52px;
      gap: 8px; align-items: center; margin: 3px 0; font-variant-numeric: tabular-nums;
    }
    .ubp-level.touch .ubp-price { font-weight: 750; }
    .ubp-size { color: #64748b; font-size: 11px; }
    .ubp-size.ask { text-align: right; }
    .ubp-track { height: 14px; background: #f1f5f9; border-radius: 3px; overflow: hidden; }
    .ubp-track.bid { display: flex; justify-content: flex-end; }
    .ubp-track span { display: block; height: 100%; min-width: 2px; }
    .ubp-track.bid span { background: #059669; }
    .ubp-track.ask span { background: #e11d48; }
    .ubp-price { font-size: 12px; white-space: nowrap; }
    .ubp-spark-label { display: flex; justify-content: space-between; color: #64748b; font-size: 11px; margin-top: 12px; }
    .ubp canvas { width: 100%; height: 96px; display: block; }
    .ubp-reading { margin: 10px 0 0; font-size: 12px; line-height: 1.45; max-width: 82ch; }
    .ubp-stale { color: #b45309; font-weight: 700; }
    @media (max-width: 900px) {
      .ubp-columns { grid-template-columns: 1fr; }
      .ubp-meta { text-align: left; }
      .ubp-row { grid-template-columns: minmax(64px, 0.8fr) minmax(72px, 1fr) 64px 56px; }
    }
  `;

  function rowHtml(row, selected) {
    const lean = tiltWidths(row.tilt);
    const flowClass = row.flow_krw > 0 ? "up" : row.flow_krw < 0 ? "down" : "";
    return `<button type="button" class="ubp-row${selected ? " selected" : ""}" data-market="${esc(row.market)}">
      <span><span class="ubp-sym">${esc(row.symbol)}</span>${row.warning ? `<span class="ubp-warn">warning</span>` : ""}<span class="ubp-ko">${esc(row.ko || row.en || "")}</span></span>
      <span class="ubp-tilt" title="Green is more bid KRW. Red is more ask KRW."><i class="bid" style="width:${lean.bid}%"></i><i class="ask" style="width:${lean.ask}%"></i></span>
      <span class="ubp-num ${flowClass}">${formatFlowKrw(row.flow_krw)}</span>
      <span class="ubp-move">${formatSignedPct(row.move)}</span>
    </button>`;
  }

  function dayRowHtml(row, selected) {
    const lean = tiltWidths(row.tilt);
    const dayClass = row.since_open > 0 ? "up" : row.since_open < 0 ? "down" : "";
    return `<button type="button" class="ubp-row${selected ? " selected" : ""}" data-market="${esc(row.market)}">
      <span><span class="ubp-sym">${esc(row.symbol)}</span>${row.warning ? `<span class="ubp-warn">warning</span>` : ""}<span class="ubp-ko">${esc(row.ko || row.en || "")}</span></span>
      <span class="ubp-tilt" title="Green is more bid KRW. Red is more ask KRW."><i class="bid" style="width:${lean.bid}%"></i><i class="ask" style="width:${lean.ask}%"></i></span>
      <span class="ubp-num ${dayClass}">${formatSignedPct(row.since_open)}</span>
      <span class="ubp-move">since open</span>
    </button>`;
  }

  function bookHtml(detail) {
    const bids = detail.bids || [];
    const asks = detail.asks || [];
    const levels = Math.max(bids.length, asks.length, 1);
    let maxKrw = 1;
    for (let index = 0; index < levels; index += 1) {
      maxKrw = Math.max(maxKrw, bids[index]?.krw || 0, asks[index]?.krw || 0);
    }
    const rows = [];
    for (let index = 0; index < levels; index += 1) {
      const bid = bids[index];
      const ask = asks[index];
      const bidPct = bid && bid.krw > 0 ? Math.max(2, Math.round((bid.krw / maxKrw) * 100)) : 0;
      const askPct = ask && ask.krw > 0 ? Math.max(2, Math.round((ask.krw / maxKrw) * 100)) : 0;
      rows.push(`<div class="ubp-level${index === 0 ? " touch" : ""}">
        <span class="ubp-size">${bid ? formatKrw(bid.krw) : ""}</span>
        <span class="ubp-track bid">${bidPct ? `<span style="width:${bidPct}%"></span>` : ""}</span>
        <span class="ubp-price">${bid ? formatPrice(bid.price) : ""}</span>
        <span class="ubp-price">${ask ? formatPrice(ask.price) : ""}</span>
        <span class="ubp-track ask">${askPct ? `<span style="width:${askPct}%"></span>` : ""}</span>
        <span class="ubp-size ask">${ask ? formatKrw(ask.krw) : ""}</span>
      </div>`);
    }
    return rows.join("");
  }

  function drawSpark(canvas, points) {
    if (!canvas) return;
    const cssWidth = canvas.clientWidth || canvas.parentElement?.clientWidth || 320;
    const cssHeight = 96;
    const dpr = Math.min((typeof window !== "undefined" && window.devicePixelRatio) || 1, 2);
    canvas.width = Math.round(cssWidth * dpr);
    canvas.height = Math.round(cssHeight * dpr);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssWidth, cssHeight);
    const mid = cssHeight / 2;
    ctx.strokeStyle = "#cbd5e1";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(8, mid);
    ctx.lineTo(cssWidth - 8, mid);
    ctx.stroke();
    ctx.fillStyle = "#94a3b8";
    ctx.font = "11px sans-serif";
    ctx.fillText("bid heavy", 8, 14);
    ctx.fillText("ask heavy", 8, cssHeight - 8);
    if (!points || points.length < 2) {
      ctx.fillText("The line starts as books arrive", 78, 14);
      return;
    }
    const end = points[points.length - 1].t;
    const start = end - 15 * 60;
    const xOf = (t) => 8 + ((t - start) / (15 * 60)) * (cssWidth - 16);
    const yOf = (tilt) => mid - Math.max(-1, Math.min(1, Number(tilt) || 0)) * (mid - 18);
    for (let index = 1; index < points.length; index += 1) {
      const left = points[index - 1];
      const right = points[index];
      ctx.beginPath();
      ctx.moveTo(xOf(left.t), yOf(left.tilt));
      ctx.lineTo(xOf(right.t), yOf(right.tilt));
      ctx.lineTo(xOf(right.t), mid);
      ctx.lineTo(xOf(left.t), mid);
      ctx.closePath();
      const lean = (Number(left.tilt) + Number(right.tilt)) / 2;
      ctx.fillStyle = lean >= 0 ? "rgba(5,150,105,0.35)" : "rgba(225,29,72,0.28)";
      ctx.fill();
    }
    ctx.beginPath();
    points.forEach((point, index) => {
      const x = xOf(point.t);
      const y = yOf(point.tilt);
      if (index === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.strokeStyle = "#0f172a";
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }

  class UpbitBookTab {
    constructor() {
      this.windowSeconds = storedWindow();
      this.market = storedMarket();
      this.payload = null;
      this.connected = false;
      this.watched = 0;
      this.flowCount = 0;
      this.detailReady = false;
      this.streamError = "";
      this.inflight = false;
      this.timer = 0;
      this.mounted = false;
      this.formatFlowKrw = formatFlowKrw;
      this.formatSignedPct = formatSignedPct;
    }

    mount() {
      if (this.mounted || typeof document === "undefined") return;
      const host = document.getElementById("tabContentUpbitBook");
      if (!host) return;
      const style = document.createElement("style");
      style.textContent = CSS;
      host.appendChild(style);
      const root = document.createElement("div");
      root.id = "upbitBookRoot";
      root.className = "ubp";
      host.appendChild(root);
      root.addEventListener("click", (event) => this.onClick(event));
      this.mounted = true;
      this.render();
      if (typeof window !== "undefined" && !this.resizeBound) {
        this.resizeBound = () => this.draw();
        window.addEventListener("resize", this.resizeBound);
      }
    }

    onClick(event) {
      const target = event.target;
      if (!target || !target.closest) return;
      const windowButton = target.closest("[data-window]");
      if (windowButton) {
        const next = Number(windowButton.getAttribute("data-window"));
        if (next === 60 || next === 300) {
          this.windowSeconds = next;
          try { sessionStorage.setItem(WINDOW_KEY, String(next)); } catch (error) {}
          this.refresh();
        }
        return;
      }
      if (target.closest("[data-action='follow']")) {
        this.market = "";
        try { sessionStorage.removeItem(MARKET_KEY); } catch (error) {}
        this.refresh();
        return;
      }
      const row = target.closest("[data-market]");
      if (!row) return;
      const market = row.getAttribute("data-market") || "";
      if (!/^KRW-[A-Z0-9]+$/.test(market)) return;
      this.market = market;
      try { sessionStorage.setItem(MARKET_KEY, market); } catch (error) {}
      this.refresh();
    }

    applyPayload(payload) {
      this.payload = payload && typeof payload === "object" ? payload : null;
      const body = this.payload || {};
      this.connected = Boolean(body.connected);
      this.watched = Number(body.markets_watched) || 0;
      this.flowCount = Array.isArray(body.flow) ? body.flow.length : 0;
      this.detailReady = Boolean(body.detail && body.detail.market);
      this.streamError = !body.ok && body.error
        ? String(body.error)
        : (!this.connected && this.flowCount === 0 ? (body.error || "Order book stream is down") : "");
    }

    async refresh() {
      if (this.inflight || typeof fetch !== "function") return;
      this.inflight = true;
      const params = new URLSearchParams({ window: String(this.windowSeconds) });
      if (this.market) params.set("market", this.market);
      try {
        const response = await fetch(`api/upbit/book-pressure?${params}`, { signal: AbortSignal.timeout(8000) });
        if (!response.ok) throw new Error(`Book pressure HTTP ${response.status}`);
        this.applyPayload(await response.json());
      } catch (error) {
        this.streamError = error && error.name === "TimeoutError" ? "Book pressure timed out" : String((error && error.message) || error);
      } finally {
        this.inflight = false;
      }
      this.render();
      if (typeof window !== "undefined" && window.updateMainTabLoading) window.updateMainTabLoading("upbitBook");
    }

    start() {
      this.stop();
      this.refresh();
      this.timer = setInterval(() => this.refresh(), 1000);
    }

    stop() {
      if (this.timer) clearInterval(this.timer);
      this.timer = 0;
    }

    render() {
      const root = typeof document !== "undefined" ? document.getElementById("upbitBookRoot") : null;
      if (!root) return;
      const payload = this.payload || {};
      const flow = Array.isArray(payload.flow) ? payload.flow : [];
      const sinceOpen = Array.isArray(payload.since_open) ? payload.since_open : [];
      const detail = payload.detail || null;
      const selected = detail?.market || this.market;
      const windowLabel = payload.window_seconds === 300 || this.windowSeconds === 300 ? "5 minutes" : "60 seconds";
      const age = formatAge(payload.last_message_age_ms);
      const stale = Number(payload.last_message_age_ms) > 15000;
      const morning = Boolean(payload.morning);
      const pinned = Boolean(this.market);
      const error = this.streamError
        ? `<div class="ubp-error">${esc(this.streamError)}</div>`
        : "";
      const banner = morning
        ? `<div class="ubp-banner">09:00–11:00 KST is Upbit's opening window. The list on the right is the change since the 09:00 open. The list on the left is live book flow, the same reading used the rest of the day.</div>`
        : "";
      const quiet = payload.flow_nonpositive
        ? `<p class="ubp-note">No name has net buy flow in this window.</p>`
        : "";
      const flowRows = flow.length
        ? flow.map((row) => rowHtml(row, row.market === selected)).join("")
        : `<p class="ubp-sub">Waiting for the first book.</p>`;
      const dayRows = sinceOpen.length
        ? sinceOpen.map((row) => dayRowHtml(row, row.market === selected)).join("")
        : `<p class="ubp-sub">Waiting for Upbit's day change.</p>`;
      const follow = pinned ? `<button type="button" class="ubp-follow" data-action="follow">Follow strongest</button>` : "";
      const pinMiss = pinned && detail && detail.market !== this.market
        ? `<p class="ubp-note">${esc(this.market)} has no book yet.</p>`
        : "";
      const detailBlock = detail ? this.detailHtml(detail, pinned && !pinMiss) : `<div class="ubp-detail"><h3>Selected book</h3><p class="ubp-sub">The strongest buy flow opens here until you pick a coin.</p></div>`;
      root.innerHTML = `
        <div class="ubp-head">
          <div>
            <h2>Upbit book pressure</h2>
            <div class="ubp-sub">Live KRW books, all day. ${esc(READING_FALLBACK)}</div>
          </div>
          <div class="ubp-meta">
            <div>${esc(payload.server_time_kst || "KST clock waiting")}</div>
            <div>${esc(payload.source || "Upbit public order book, sampled every 5 seconds")}</div>
            <div class="${stale ? "ubp-stale" : ""}">Last book ${esc(age)} · ${Number(payload.markets_with_books) || 0} of ${Number(payload.markets_watched) || this.watched || 0} books</div>
          </div>
        </div>
        <div class="ubp-windows" role="group" aria-label="Flow window">
          <button type="button" data-window="60" aria-pressed="${this.windowSeconds !== 300}">60 seconds</button>
          <button type="button" data-window="300" aria-pressed="${this.windowSeconds === 300}">5 minutes</button>
        </div>
        ${error}
        ${banner}
        <div class="ubp-columns">
          <section class="ubp-col">
            <h3>Live flow</h3>
            <p class="ubp-sub">Buy flow at the touch over ${esc(windowLabel)}. Largest first. Offer lifts and bid hits include cancels.</p>
            ${quiet}
            ${flowRows}
            <div class="ubp-legend"><span><b class="bid"></b>more bids</span><span><b class="ask"></b>more asks</span></div>
          </section>
          <section class="ubp-col${morning ? " morning" : ""}">
            <h3>Since 09:00 KST</h3>
            <p class="ubp-sub">Upbit day change, largest first. This list stays up all day and does not follow the window buttons. It resets at 09:00.</p>
            ${dayRows}
          </section>
        </div>
        ${pinMiss}
        ${detailBlock}
        ${follow}
        <p class="ubp-reading">${esc(payload.reading || "Flow is the KRW change at the best bid and ask. Tilt is the top of the book right now. Since 09:00 is Upbit's own day change. Read only. No orders.")}</p>
        <p class="ubp-reading">Live book only. This rank is buy flow at the touch. It does not name the day's runner.</p>
      `;
      root.querySelector('[data-window="60"]').classList.toggle("on", this.windowSeconds !== 300);
      root.querySelector('[data-window="300"]').classList.toggle("on", this.windowSeconds === 300);
      this.draw();
    }

    detailHtml(detail, pinned) {
      const lean = tiltWidths(detail.tilt);
      const title = pinned ? "Pinned book" : "Strongest buy flow right now";
      const name = [detail.ko, detail.en].filter(Boolean).join(" · ");
      return `<div class="ubp-detail">
        <h3>${esc(title)} · ${esc(detail.symbol || "")}${detail.warning ? ` <span class="ubp-warn">warning</span>` : ""}</h3>
        <p class="ubp-sub">${esc(name)}</p>
        <div class="ubp-facts">
          <span>Mid ${formatPrice(detail.mid)} KRW</span>
          <span>Spread ${Number.isFinite(detail.spread_bps) ? `${Number(detail.spread_bps).toFixed(2)} bp` : "—"}</span>
          <span>Since open ${formatSignedPct(detail.since_open)}</span>
          <span>Window ${formatFlowKrw(detail.flow_krw)} · ${formatSignedPct(detail.move)} in the window</span>
          <span>${Number(detail.lifts) || 0} offer lifts · ${Number(detail.hits) || 0} bid hits</span>
        </div>
        <div class="ubp-tilt" title="Lean of the top of this book"><i class="bid" style="width:${lean.bid}%"></i><i class="ask" style="width:${lean.ask}%"></i></div>
        <div class="ubp-book" style="margin-top:10px">${bookHtml(detail)}</div>
        <div class="ubp-spark-label"><span>Lean of the top 5, last 15 minutes</span><span>15m ago → now</span></div>
        <canvas id="ubpSpark" aria-label="Book lean over the last 15 minutes"></canvas>
      </div>`;
    }

    draw() {
      if (typeof document === "undefined") return;
      drawSpark(document.getElementById("ubpSpark"), this.payload?.detail?.spark || []);
    }

    onTabActivated() {
      if (typeof document === "undefined") return;
      this.mount();
      this.start();
    }

    onTabDeactivated() {
      this.stop();
    }
  }

  return new UpbitBookTab();
});
