(function (root, factory) {
  "use strict";

  const exported = factory(root || {});
  if (typeof module !== "undefined" && module.exports) module.exports = exported;
  if (root) {
    root.LighterMicroTab = exported.LighterMicroTab;
    root.createLighterMicroTab = exported.createLighterMicroTab;
    root.LighterMicroTabUtils = exported.utils;
  }
})(typeof window !== "undefined" ? window : globalThis, function (root) {
  "use strict";

  const KST_TIME_ZONE = "Asia/Seoul";
  const VALID_CONDITION_STATES = new Set(["PASS", "WAITING", "OFF", "UNAVAILABLE"]);
  const CHART_INTERVALS = Object.freeze(["1m", "5m", "15m"]);
  const INTERVAL_SECONDS = Object.freeze({"1m": 60, "5m": 300, "15m": 900});
  const SNAPSHOT_DEPTH_LIMIT = 20;
  const INTERVAL_STORAGE_KEY = "skhynix_lighter_micro_interval";
  const EQUITY_PERIOD_KEY = "skhynix_lighter_micro_equity_period";
  const DEFAULT_POLL_INTERVAL_MS = 10000;
  const DEFAULT_MARKET_POLL_INTERVAL_MS = 400;
  const FRESHNESS_RENDER_INTERVAL_MS = 250;
  const DEFAULT_QUOTE_FRESHNESS_MS = 500;
  const ACCOUNT_FRESHNESS_MS = 15000;
  const CONFIG_STATUS_FRESHNESS_MS = 30000;
  const FUTURE_TIMESTAMP_TOLERANCE_MS = 2000;
  const DEFAULT_RETRY_DELAY_MS = 1000;
  // A slow exchange read must resolve to a visible stale/error state within
  // one polling cycle.  The next poll is the retry; stacking two 30–35s
  // attempts made the terminal look permanently stuck while upstream was
  // degraded.
  const DEFAULT_CRITICAL_RETRY_ATTEMPTS = 1;
  // The Lighter REST cache can take ~16s to complete a cold refresh while the
  // exchange is degraded. Keep the browser bounded, but allow that response
  // to arrive instead of aborting just before the backend's 20s budget.
  const DEFAULT_ACCOUNT_REQUEST_TIMEOUT_MS = 20000;
  const DEFAULT_CHART_REQUEST_TIMEOUT_MS = 20000;
  const DEFAULT_ENDPOINTS = Object.freeze({
    snapshot: "/api/lighter-micro/snapshot",
    status: "/api/lighter-micro/status",
    modelStream: "/api/lighter-micro/model-stream",
    replay: "/api/lighter-micro/replay?limit=500&compact=true",
    config: "/api/lighter-micro/config",
    account: "/api/lighter-micro/account?symbol=BTC",
    candles: "/api/lighter-crypto/candles",
  });

  /*
   * Proposed JSON contract (all timestamps are exchange/source timestamps):
   * snapshot: {source,timestamp_ms,order_book:{bids,asks},metrics:{spread_bps,
   *   depth_imbalance,microprice,trade_flow_imbalance,price_momentum_bps},paper_conditions?}
   * replay: {source,timestamp_ms,entry_signals,exit_signals?,fills?,trades?,
   *   evaluations?}. Signal and fill counts are intentionally never substituted for one another.
   * status: {authenticated,source,timestamp_ms,last_evaluation|live_conditions,
   *   safeguards,config:{strategy_enabled,conditions:[{key,label,enabled,
   *   editable_threshold,threshold:{value,min,max,step,unit}}]}}
   * config POST: {conditions:[{key,enabled,threshold?}]}; it changes the shared
   * evaluator only. This module intentionally has no order or execution-arm endpoint.
   * Existing read-only dependencies: GET /api/lighter-crypto/status?symbol=BTC and
   * GET /api/lighter-crypto/candles?symbol=BTC&interval={1m|5m|15m}&limit=180.
   */

  function storageGet(storage, key) {
    try { return storage?.getItem?.(key) ?? null; } catch (_) { return null; }
  }

  function storageSet(storage, key, value) {
    try { storage?.setItem?.(key, value); } catch (_) {}
  }

  function validChartInterval(value) {
    return CHART_INTERVALS.includes(value) ? value : null;
  }

  function finiteNumber(value) {
    if (value === null || value === undefined || value === "" || typeof value === "boolean" || typeof value === "object") return null;
    const numeric = Number(value);
    return Number.isFinite(numeric) ? numeric : null;
  }

  function timestampMilliseconds(value) {
    const numeric = finiteNumber(value instanceof Date ? value.getTime() : value);
    if (numeric === null || numeric <= 0) return null;
    return numeric < 1e12 ? numeric * 1000 : numeric;
  }

  function formatKstDateTime(value) {
    const milliseconds = timestampMilliseconds(value);
    if (milliseconds === null) return "time unavailable";
    const date = new Date(milliseconds);
    if (!Number.isFinite(date.getTime())) return "time unavailable";
    return `${date.toLocaleString("en-CA", {
      timeZone: KST_TIME_ZONE,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).replace(",", "")} KST`;
  }

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (character) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[character]);
  }

  const PAPER_MODELS = {
    adaptive: {label: "Adaptive", color: "#70c3ff", note: "Updates on each label"},
    anchor: {label: "Frozen at launch", color: "#ffbd61", note: "Same starting weights"},
    sequence_mlp: {label: "Sequence MLP", color: "#dc99ff", note: "16 snapshots · online learning"},
    hybrid: {label: "CNN + GRU + TCN", color: "#53d6bc", note: "Original · 5s"},
    hybrid_multi: {label: "Hybrid · multi", color: "#ff9d83", note: "Same CNN + GRU + TCN · 5 / 15 / 30 / 60s"},
    frozen: {label: "Uniform", color: "#a4b6cc", note: "Equal probabilities"},
  };
  const MODEL_IDS = Object.keys(PAPER_MODELS);
  const pctScore = value => finiteNumber(value) === null ? "—" : `${(100 * value).toFixed(1)}%`;
  const dollarFormats = new Map();
  function usd(value, digits = 4) {
    if (finiteNumber(value) === null) return "—";
    if (!dollarFormats.has(digits)) {
      dollarFormats.set(digits, new Intl.NumberFormat("en-US", {minimumFractionDigits:digits, maximumFractionDigits:digits}));
    }
    return `${value < 0 ? "−" : ""}$${dollarFormats.get(digits).format(Math.abs(value))}`;
  }
  const pnlText = value => `<b class="${value > 0 ? "lm-positive" : value < 0 ? "lm-negative" : ""}">${value > 0 ? "+" : ""}${usd(value)}</b>`;
  const sideText = side => side > 0 ? '<span class="lm-positive">Long</span>' : '<span class="lm-negative">Short</span>';
  const nameTag = key => `<b style="color:${PAPER_MODELS[key].color}">${PAPER_MODELS[key].label}</b>`;
  const pctDelta = (now, then) => [now, then].some(v => finiteNumber(v) === null) ? "—"
    : `${now > then ? "+" : ""}${((now - then) * 100).toFixed(1)} pp`;

  function kstClock(time, milliseconds = true) {
    const ms = timestampMilliseconds(time);
    if (ms === null || !Number.isFinite(new Date(ms).getTime())) return "—";
    return new Date(ms + 9 * 3600000).toISOString().slice(11, milliseconds ? 23 : 19);
  }

  function paperTable(headers, rows, empty, plotted = -1) {
    const column = i => i === plotted ? ' class="lm-plotted"' : "";
    const body = rows.map(row => `<tr>${row.map((cell, i) => `<td${column(i)}>${cell}</td>`).join("")}</tr>`).join("");
    return `<table class="lm-table"><thead><tr>${headers.map((h, i) => `<th${column(i)}>${h}</th>`).join("")}</tr></thead>
      <tbody>${body || `<tr><td class="lm-unavailable" colspan="${headers.length}">${empty}</td></tr>`}</tbody></table>`;
  }

  function paperWallets(data) {
    return MODEL_IDS.filter(key => data.models[key]).map(key => {
      const w = data.models[key];
      const pos = w.position;
      const marked = w.marked_ms === data.as_of_ms;
      const name = PAPER_MODELS[key];
      return `<article class="lm-wallet" data-wallet="${key}" style="--model-color:${name.color}">
        <div class="lm-wallet-head"><div>${nameTag(key)} <small>${name.note}</small></div>
        <div>${pos ? `${sideText(pos.side)} ${pos.qty.toFixed(6)} BTC${pos.horizon_ms ? " · "+pos.horizon_ms/1000+"s" : ""}` : "Flat"}</div></div>
        <div class="lm-wallet-values">
          <div><small>Equity · USD</small><strong>${usd(w.equity)}</strong></div>
          <div><small>Net P&amp;L</small>${pnlText(w.equity - data.initial_usd)}</div>
          <div><small>Signals / entries</small>${w.signals} / ${w.entries}</div>
          <div><small>Closed · won</small>${w.closed} · ${w.closed ? pctScore(w.wins / w.closed) : "—"}</div>
        </div>
        <small>Since ${formatKstDateTime(w.started_ms || data.started_ms)} · Realized ${usd(w.realized)} · Open ${usd(w.unrealized)} · Max drawdown ${usd(w.max_drawdown)}</small>
        ${marked ? "" : `<small class="lm-delayed">Last mark ${kstClock(w.marked_ms)} KST · waiting for executable depth</small>`}
      </article>`;
    }).join("");
  }

  // Build the chart and ledger from one snapshot and one set of baselines.
  // The latest mark is the same value in the table, line and tooltip.
  function equityView(data, selected, period) {
    const cohort = data.wallet_matched || data.matched;
    const matched = period === "matched" && Boolean(cohort);
    const reference = matched ? 0 : data.initial_usd;
    const rows = selected.map(key => {
      const wallet = data.models[key], score = cohort?.models?.[key];
      const since = matched ? cohort.started_ms : wallet.started_ms ?? data.started_ms;
      const base = finiteNumber(matched ? score?.start_equity : data.initial_usd);
      const marked = wallet.marked_ms === data.as_of_ms && (!matched || score?.equity_change !== null);
      const end = marked ? finiteNumber(wallet.equity) : null;
      const pnl = end === null || base === null ? null : end - base;
      return {key, since, base, end, pnl, available:wallet.available};
    });
    const since = Math.min(...rows.map(r => r.since));
    const history = [...(data.equity_archive || []), ...(data.curve || [])];
    const points = history.filter(p => p.time_ms >= since && p.time_ms < data.as_of_ms).map(p => {
      const equity = {};
      for (const r of rows) {
        const v = finiteNumber(p.equity?.[r.key]);
        equity[r.key] = v === null || p.time_ms < r.since || r.base === null
          ? null : matched ? v - r.base : v;
      }
      return {time_ms:p.time_ms, equity, gap:p.gap};
    });
    points.push({time_ms:data.as_of_ms,
      equity:Object.fromEntries(rows.map(r => [r.key, matched ? r.pnl : r.end]))});
    // The initial balance is known even if older intermediate marks expired.
    // An isolated starting dot must never imply an unrecorded equity path.
    if (points[0].time_ms > since) {
      points[0].gap = true;
      points.unshift({time_ms:since, equity:Object.fromEntries(
        rows.filter(r => r.since === since && r.base !== null).map(r => [r.key, reference]))});
    }
    let compressed = 0, longestGap = 0;
    for (let i=0; i<points.length; i++) {
      const point = points[i], elapsed = i ? point.time_ms - points[i-1].time_ms : 0;
      // An explicit false denotes continuous but downsampled archive data.
      point.gap = point.gap ?? elapsed > 20000;
      if (point.gap) {
        longestGap = Math.max(longestGap, elapsed);
        compressed += Math.max(0, elapsed - 300000);
      }
      point.plotTime = point.time_ms - compressed;
    }
    return {matched, reference, rows, points, since, longestGap};
  }

  function paperPlot(data, metric, selected, width, view) {
    const equity = metric === "equity";
    const lifetime = equity && !view.matched;
    const points = equity ? view.points : data.matched ? data.curve.filter(p => p.time_ms >= data.matched.started_ms) : data.curve;
    const value = (p, key) => {
      const v = finiteNumber(p[metric]?.[key]);
      return v === null ? null : equity ? v : v * 100;
    };
    const series = points.flatMap(p => selected.map(k => value(p, k))).filter(v => v !== null);
    if (!series.length || points.length < 2) return '<div class="lm-empty-plot">Waiting for more observations</div>';
    const low = equity ? Math.min(view.reference - .0005, ...series) : Math.min(99, ...series);
    const high = Math.max(equity ? view.reference + .0005 : low + 1, ...series);
    const pad = (high - low) * .1;
    const min = equity ? low - pad : Math.max(0, low - pad);
    const max = equity ? high + pad : Math.min(100, high + pad);
    const w = Math.max(280, width || 560), left = lifetime ? 95 : equity ? 73 : 48, end = w - 10;
    const start = points[0].time_ms, last = points.at(-1).time_ms;
    const span = Math.max(1, (points.at(-1).plotTime ?? last) - start);
    const x = p => left + (end - left) * ((p.plotTime ?? p.time_ms) - start) / span;
    const y = v => 12 + 130 * (max - v) / Math.max(.000001, max - min);
    const label = v => equity ? usd(v) : `${v.toFixed(1)}%`;
    const grid = [0, .25, .5, .75, 1].map(f => {
      const v = min + f * (max - min), yy = y(v);
      return `<path d="M${left},${yy}H${end}" stroke="#29394a"/><text x="${left - 8}" y="${yy + 4}" text-anchor="end">${label(v)}</text>`;
    }).join("");
    const lines = selected.map(key => {
      const color = PAPER_MODELS[key].color;
      let prev = null, path = "", dots = "";
      for (const point of points) {
        const v = value(point, key);
        if (v === null) { prev = null; continue; }
        const t = point.time_ms, xx = x(point).toFixed(1), yy = y(v).toFixed(1);
        const split = prev === null || (point.gap ?? t - prev > 20000);
        path += `${split ? "M" : "L"}${xx},${yy}`;
        if (split || t === last) dots += `<circle cx="${xx}" cy="${yy}" r="2.5" fill="${color}"/>`;
        prev = t;
      }
      const dash = key === "adaptive" ? "" : key === "anchor" ? "7 4" : key === "sequence_mlp" ? "12 3" : key === "hybrid" ? "8 3 2 3" : key === "hybrid_multi" ? "4 2" : "2 5";
      return `<path d="${path}" fill="none" stroke="${color}" stroke-width="2" stroke-dasharray="${dash}"/>${dots}`;
    }).join("");
    const dateLabel = t => new Date(t+9*3600000).toISOString().slice(5,10);
    const multiDay = dateLabel(start) !== dateLabel(last);
    const hover = points.map((p, i) => {
      const x1 = i ? (x(p) + x(points[i-1])) / 2 : left;
      const x2 = i + 1 < points.length ? (x(p) + x(points[i+1])) / 2 : end;
      const text = selected.map(k => `${PAPER_MODELS[k].label} ${value(p, k) === null ? "—" : label(value(p, k))}`);
      const date = multiDay ? dateLabel(p.time_ms) + " " : "";
      return `<rect x="${x1}" width="${x2-x1}" y="6" height="143" fill="transparent"><title>${date}${kstClock(p.time_ms)} KST · ${text.join(" · ")}</title></rect>`;
    }).join("");
    const gaps = equity ? points.map((p,i) => {
      if (!i || !p.gap || p.time_ms - points[i-1].time_ms <= 300000) return "";
      const x1 = x(points[i-1]), x2 = x(p);
      return `<rect x="${x1}" width="${x2-x1}" y="10" height="134" fill="#ffbd61" opacity=".12"/>
        <text x="${(x1+x2)/2}" y="80" text-anchor="middle">//</text>`;
    }).join("") : "";
    const axis = t => multiDay ? dateLabel(t)+" "+kstClock(t,false).slice(0,5) : kstClock(t,false);
    return `<svg viewBox="0 0 ${w} 170" role="img" aria-label="${lifetime ? "Lifetime equity in USD" : equity ? "Matched period P&L in USD" : "Rolling accuracy"} over time in KST">
      ${grid}${equity ? `<path d="M${left},${y(view.reference)}H${end}" stroke="#546981"/>` : ""}${gaps}${lines}${hover}
      <text x="${left}" y="164">${axis(start)}</text>
      <text x="${(left+end)/2}" y="164" text-anchor="middle">KST</text>
      <text x="${end}" y="164" text-anchor="end">${axis(last)}</text></svg>`;
  }

  function paperHitMissPlot(data, selected, width) {
    const scored = finiteNumber(data.scored);
    const rows = selected.map(key => {
      const model = data.models?.[key];
      const hits = finiteNumber(model?.correct);
      const misses = scored !== null && hits !== null ? Math.max(0, scored - hits) : null;
      return {key, hits, misses};
    }).filter(row => row.hits !== null && row.misses !== null);
    if (!rows.length) return '<div class="lm-empty-plot">Hit / miss counts unavailable</div>';
    const maximum = Math.max(1, ...rows.flatMap(row => [row.hits, row.misses]));
    const w = Math.max(280, width || 560), left = 42, end = w - 12, top = 16, bottom = 137;
    const chartHeight = bottom - top, group = (end - left) / rows.length;
    const barWidth = Math.min(30, Math.max(12, group * .22));
    const y = value => bottom - chartHeight * value / maximum;
    const grid = [0, .5, 1].map(fraction => {
      const value = maximum * fraction, yy = y(value);
      return `<path d="M${left},${yy}H${end}" stroke="#29394a"/><text x="${left - 7}" y="${yy + 4}" text-anchor="end">${Math.round(value)}</text>`;
    }).join("");
    const bars = rows.map((row, index) => {
      const center = left + group * (index + .5);
      const hitX = center - barWidth - 2, missX = center + 2;
      const hitY = y(row.hits), missY = y(row.misses);
      const hitHeight = Math.max(0, bottom - hitY), missHeight = Math.max(0, bottom - missY);
      return `${hitHeight ? `<rect x="${hitX}" y="${hitY}" width="${barWidth}" height="${hitHeight}" fill="#42d6ac"><title>${PAPER_MODELS[row.key].label}: ${row.hits} hits</title></rect>` : ""}
        ${missHeight ? `<rect x="${missX}" y="${missY}" width="${barWidth}" height="${missHeight}" fill="#ff8188"><title>${PAPER_MODELS[row.key].label}: ${row.misses} misses</title></rect>` : ""}
        <text x="${center}" y="153" text-anchor="middle" fill="${PAPER_MODELS[row.key].color}">${group < 112 ? ({anchor:"Frozen", sequence_mlp:"MLP", hybrid:"Hybrid", adaptive:"Adapt."})[row.key] || PAPER_MODELS[row.key].label : PAPER_MODELS[row.key].label}</text>`;
    }).join("");
    return `<svg viewBox="0 0 ${w} 170" role="img" aria-label="Hits and misses among ${scored} scored forecasts">
      ${grid}${bars}<text x="${left}" y="10" fill="#42d6ac">Hits</text><text x="${left + 38}" y="10" fill="#ff8188">Misses</text>
    </svg>`;
  }

  function paperMoveHitMissPlots(data, selected, width, buckets) {
    // The server supplies the exact bin order and edges used to count outcomes.
    if (!buckets?.length) return '<div class="lm-empty-plot">Waiting for basis-point ranges</div>';
    const models = selected.map(key => ({
      model: PAPER_MODELS[key],
      rows: buckets.map(bucket => data.models[key].move_stats?.[bucket.key]),
    }));
    const peak = Math.max(1, ...models.flatMap(({rows}) =>
      rows.flatMap(r => [r?.hits || 0, r?.misses || 0])));
    const w = Math.max(304, Math.floor(width || 560) - 22);
    const left = 38, end = w - 6, top = 35, bottom = 164;
    const group = (end - left) / buckets.length, barWidth = Math.min(24, group * .37);
    const y = value => bottom - (bottom - top) * value / peak;
    const signedEdge = v => v > 0 ? `+${v}` : String(v);
    const ticks = [...new Set([0, Math.round(peak/2), peak])].map(count =>
      `<path d="M${left},${y(count)}H${end}" stroke="#29394a"/><text x="${left-6}" y="${y(count)+4}" text-anchor="end">${count}</text>`
    ).join("");
    const boundaries = buckets.slice(1).map(({low},i) => {
      const x = left + group * (i+1);
      return `<path d="M${x},${bottom}v5" stroke="#819ab1"/><text x="${x}" y="183" text-anchor="middle">${escapeHtml(signedEdge(low))}</text>`;
    }).join("");
    const plots = models.map(({model, rows}) => {
      const title = `<h5 style="color:${model.color}">${model.label} · price move distribution</h5>`;
      if (rows.some(r => !r) || !rows.some(r => r.samples)) {
        return `<section class="lm-class-histogram">${title}<div class="lm-empty-plot">No scored price moves yet</div></section>`;
      }
      const bars = rows.map(({hits, misses, samples}, i) => {
        const {low,high} = buckets[i];
        const x = left + group * i, center = x + group / 2;
        const flat = low < 0 && high > 0;
        const range = low === null ? `< ${high}` : high === null ? `> +${low}`
          : `${low > 0 ? "(" : "["}${signedEdge(low)}, ${signedEdge(high)}${high < 0 ? ")" : "]"}`;
        const label = `${escapeHtml(range)} bps · ${samples} samples · ${hits} hits · ${misses} misses`;
        return `<g><title>${label}</title>
          <rect x="${x}" y="${top}" width="${group}" height="${bottom-top}" fill="${flat ? "#c8d9ff" : "transparent"}" fill-opacity=".09"/>
          ${flat ? `<text x="${center}" y="${top-5}" text-anchor="middle">Flat</text>` : ""}
          <rect x="${center-barWidth-1}" y="${y(hits)}" width="${barWidth}" height="${bottom-y(hits)}" fill="#42d6ac"/>
          <rect x="${center+1}" y="${y(misses)}" width="${barWidth}" height="${bottom-y(misses)}" fill="#ff8188"/>
        </g>`;
      }).join("");
      return `<section class="lm-class-histogram" aria-label="${model.label} price move hit and miss histogram">
        ${title}
        <svg viewBox="0 0 ${w} 193" role="img" aria-label="${model.label} realized price moves in basis points">
          <text x="${left}" y="13">Forecasts</text><text x="${end}" y="13" text-anchor="end">Move · bps</text>
          ${ticks}${boundaries}${bars}
        </svg>
      </section>`;
    }).join("");
    return `<div class="lm-class-histograms">${plots}</div>`;
  }

  const MODEL_INPUTS = [
    ["depth_imbalance", "Depth balance", "Depth"],
    ["microprice_displacement", "Microprice gap", "Microprice"],
    ["trade_flow_imbalance", "Trade flow", "Trade flow"],
    ["spread_bps", "Spread", "Spread"],
    ["recent_mid_move", "Midprice move", "Mid move"],
    ["top_size_balance", "Top size balance", "Top size"],
  ];
  const MOVE_CLASSES = ["Down", "Flat", "Up"];
  const signed = (v, places = 3) => (Math.abs(v) < 0.5 * 10 ** -places ? 0 : v)
    .toLocaleString("en-US", {signDisplay: "exceptZero", minimumFractionDigits: places, maximumFractionDigits: places});
  const isVector = (v, size) => Array.isArray(v) && v.length === size && v.every(Number.isFinite);
  const isMatrix = W => Array.isArray(W) && W.length === 3 && W.every(w => isVector(w, MODEL_INPUTS.length));

  function hybridDiagram(trace, multi) {
    const values = trace?.activations;
    if (!isVector(values?.cnn,12) || !isVector(values?.gru,8) || !isVector(values?.tcn,16)
        || !trace.forecasts?.every(f => isVector(f.probabilities,3))) return "";
    const layer = (name, units) => `<div><strong>${name}</strong>
      <div class="lm-activation">${units.map((v,i) =>
        `<i style="background:${v < 0 ? "#ff8188" : "#53d6bc"};opacity:${.1+.9*Math.abs(v)}" title="Unit ${i+1} · ${signed(v,4)}"></i>`).join("")}</div></div>`;
    const candidates = multi && trace.candidates;
    const verdict = (on, passed) => !on ? "OFF" : passed ? '<b class="lm-positive">PASS</b>' : "WAITING";
    const rows = trace.forecasts.map(f => {
      const [down, flat, up] = f.probabilities;
      const chosen = multi?.raw_action && multi.horizon_ms === f.horizon_ms;
      const row = [chosen ? '<b style="color:#ff9d83">'+f.horizon_ms/1000+'s · best</b>' : f.horizon_ms/1000+"s",
        pctScore(down), pctScore(flat), pctScore(up),
        finiteNumber(f.magnitude_bps)?.toFixed(2) ?? "—", finiteNumber(f.volatility_bps)?.toFixed(2) ?? "—"];
      if (candidates) {
        const c = candidates.find(x => x.horizon_ms === f.horizon_ms);
        if (!c) return [...row, "—", "—", "—", "—"];
        row.push(signed(c.expected_move_bps,3), signed(c.expected_edge_bps,3),
          c.probabilities[1] === Math.max(...c.probabilities) ? "Flat" : verdict(multi.confidence_enabled,c.raw_action),
          verdict(multi.edge_filter_enabled,c.edge_filter_passed));
      }
      return row;
    });
    return `<div class="lm-hybrid-grid">
        ${layer("Book CNN · "+ Number(trace.levels) +" levels per side", values.cnn)}
        ${layer("Trade GRU · "+ Number(trace.prints) +" prints", values.gru)}
        ${layer("Causal TCN · 8 books", values.tcn)}
      </div>
      <div class="lm-source">Latest book and tape encodings feed the temporal network · green positive, red negative · brightness shows activation strength</div>
      <div class="scroll">${paperTable(["Horizon","Down","Flat","Up","Size · bps","Volatility · bps",
        ...(candidates ? ["Signed · bps","Net · bps","Confidence","Edge"] : [])],rows,"")}</div>
      ${candidates ? `<div class="lm-source">Hybrid · multi estimates price change from size × direction bias among non-flat moves. Net is the absolute estimate less ${multi.spread_bps.toFixed(3)} bps spread.
        Confidence ${multi.confidence_enabled ? "≥ "+pctScore(multi.confidence_threshold) : "off"} · net edge ${multi.edge_filter_enabled ? "≥ "+multi.edge_filter_threshold_bps+" bps" : "off"} · best eligible direction wins, shorter horizon breaks ties.</div>` : ""}`;
  }

  function modelDiagram(width, features, weights, prediction, raw) {
    const w = Math.max(230, Math.floor(width || 500));
    const small = w < 496, height = small ? 279 : 243;
    const left = small ? 88 : 185, right = w - (small ? 72 : 129);
    const row = i => 41 + i * (height - 65) / 5;
    const output = j => 59 + j * (height - 110) / 2;
    const text = (x, y, value, align = "start", style = "") =>
      `<text x="${x}" y="${y}" text-anchor="${align}" class="${style}">${escapeHtml(value)}</text>`;
    const wires = weights.flatMap((matrixRow, j) => matrixRow.map((weight, i) =>
      ({i, j, weight, value: raw ? weight : weight * features[i]})
    )).sort((a,b) => Math.abs(a.value) - Math.abs(b.value));
    const peak = wires.at(-1);
    const label = raw ? "weight" : "contribution";
    const links = wires.map(({i, j, weight, value}) => {
      if (!value) return "";
      const magnitude = Math.abs(value), bend = (right - left) * .4;
      const path = `M${left},${row(i)} C${left+bend},${row(i)} ${right-bend},${output(j)} ${right},${output(j)}`;
      const tip = `${MODEL_INPUTS[i][1]} → ${MOVE_CLASSES[j]} · weight ${signed(weight,4)} · score contribution ${signed(weight*features[i],4)}`;
      return `<path d="${path}" fill="none" stroke="var(--wire-${value > 0 ? "plus" : "minus"})"
        stroke-opacity="${Math.min(.98,.24 + magnitude * 2.7)}" stroke-width="${Math.min(12,Math.max(.55,magnitude * (raw ? 7.5 : 10)))}"
        ${value < 0 ? 'stroke-dasharray="5 3"' : ""}><title>${tip}</title></path>`;
    }).join("");
    const inputs = features.map((v,i) => {
      const y = row(i);
      return text(0,y+(small ? -3 : 4),MODEL_INPUTS[i][small ? 2 : 1])
        + text(small ? 0 : left - 16,y+(small ? 12 : 4),signed(v),small ? "start" : "end","axis")
        + `<circle cx="${left}" cy="${y}" r="6" fill="#0c1520" stroke="#b1c6dc" stroke-width="1.4"/>`
        + (i === peak.i && peak.value ? `<circle cx="${left}" cy="${y}" r="3" fill="#dce8f7"/>` : "");
    }).join("");
    const outputs = prediction.probabilities.map((p,j) => {
      const y = output(j), top = prediction.class === j;
      return `<circle cx="${right}" cy="${y}" r="7" fill="${top ? "#e4edf6" : "#0c1520"}" stroke="#c6daed" stroke-width="1.5"/>`
        + text(right+15,y+(small ? -4 : 4),MOVE_CLASSES[j])
        + text(small ? right+15 : w-1,y+(small ? 13 : 4),pctScore(p),small ? "start" : "end",top ? "top" : "");
    }).join("");
    const description = MOVE_CLASSES.map((c,j) => `${c} ${pctScore(prediction.probabilities[j])}`).join(", ");
    const largest = peak.value ? `Largest ${label} · ${MODEL_INPUTS[peak.i][1]} → ${MOVE_CLASSES[peak.j]} ${signed(peak.value)}` : `All ${label}s zero`;
    return `<svg viewBox="0 0 ${w} ${height}" aria-label="${description}" role="img">
      ${text(0,16,"Scaled inputs","start","axis")}${text(w-1,16,"Probabilities","end","axis")}
      ${links}${inputs}${outputs}</svg><div class="lm-source">${largest}</div>`;
  }

  function sequenceMlpDiagram(width, prediction, trace, raw) {
    const w = Math.max(296, Math.floor(width || 720)), compact = w < 520;
    const height = 350, unitX = Math.round(w * .49), outX = w - (compact ? 53 : 108);
    const cell = compact ? 10 : Math.min(25, Math.floor(w * .037));
    const start = compact ? 32 : Math.round(w * .09);
    const unitY = i => 43 + i * 12.3, outY = j => 78 + 104 * j;
    const text = (x, y, value, align = "start", style = "") =>
      `<text x="${x}" y="${y}" text-anchor="${align}" class="${style}">${escapeHtml(value)}</text>`;
    const {inputs, hidden, weights, bias} = trace;
    const heat = inputs.map((v,i) => {
      const r = Math.floor(i/6), c = i%6, y = 39+r*18.7;
      const label = r === 15 ? "t" : `t−${15-r}`;
      const title = `${label} · ${MODEL_INPUTS[c][1]} ${signed(v,4)}`;
      return (c ? "" : text(start-5,y+11,label,"end","axis")) +
        `<rect x="${start+c*cell}" y="${y}" width="${cell-1}" height="16" rx="2" fill="${v===0 ? '#536778' : v>0 ? 'var(--wire-plus)' : 'var(--wire-minus)'}" fill-opacity="${.12+.88*Math.min(1,Math.abs(v))}"><title>${title}</title></rect>`;
    }).join("");
    const leads = (trace.incoming || []).map((edge,i) => {
      const index = edge[raw ? 0 : 2];
      return {i, index, value:edge[raw ? 1 : 3]};
    }).filter(e => Number.isInteger(e.index) && e.index >= 0 && e.index < 96 && Number.isFinite(e.value) && e.value);
    const leadScale = Math.max(.000001,...leads.map(e => Math.abs(e.value)));
    const incoming = leads.map(({i,index,value}) => {
      const offset = 15 - Math.floor(index/6), x = start+6*cell, bend = (unitX-x)*.46;
      const y = 47+(15-offset)*18.7, strength = Math.sqrt(Math.abs(value)/leadScale);
      const title = `${offset ? "t−"+offset : "t"} · ${MODEL_INPUTS[index%6][1]} → ReLU ${i+1} · ${signed(value,4)}`;
      return `<path d="M${x},${y} C${x+bend},${y} ${unitX-bend},${unitY(i)} ${unitX-5},${unitY(i)}" fill="none"
        stroke="var(--wire-${value>0?'plus':'minus'})" stroke-opacity="${.14+.62*strength}" stroke-width="${.4+2.8*strength}"
        ${value<0 ? 'stroke-dasharray="5 3"' : ""}><title>${title}</title></path>`;
    }).join("");
    const maxUnit = Math.max(.001,...hidden);
    const units = hidden.map((v,i) => {
      const y = unitY(i);
      return `<circle cx="${unitX}" cy="${y}" r="${v ? 4.9 : 3.2}" stroke="#dc99ff" fill="#dc99ff" fill-opacity="${v/maxUnit}" stroke-opacity="${v ? 1 : .44}"><title>ReLU ${i+1} · ${v.toFixed(5)}</title></circle>`;
    }).join("");
    const links = weights.flatMap((row,j) => row.map((weight,i) =>
      ({i,j,weight,value:raw ? weight : weight * hidden[i]})
    )).sort((a,b) => Math.abs(a.value) - Math.abs(b.value));
    const peak = links.at(-1), scale = Math.max(.000001, Math.abs(peak.value));
    const wires = links.map(({i,j,weight,value}) => {
      if (!value) return "";
      const y = unitY(i), dest = outY(j), bend = (outX-unitX)*.42;
      const strength = Math.sqrt(Math.abs(value)/scale);
      return `<path d="M${unitX+5},${y} C${unitX+bend},${y} ${outX-bend},${dest} ${outX},${dest}" fill="none"
        stroke="var(--wire-${value>0?'plus':'minus'})" stroke-opacity="${.14+.76*strength}" stroke-width="${.4+3.6*strength}"
        ${value<0 ? 'stroke-dasharray="5 3"' : ""}><title>ReLU ${i+1} → ${MOVE_CLASSES[j]} · weight ${signed(weight,4)} · contribution ${signed(hidden[i]*weight,4)}</title></path>`;
    }).join("");
    const outputs = MOVE_CLASSES.map((name,j) => {
      const y = outY(j), active = prediction.class === j;
      return `<circle cx="${outX}" cy="${y}" r="6" fill="${active ? '#dc99ff' : '#0c1520'}" stroke="#dc99ff"><title>Bias ${signed(bias[j],4)}</title></circle>`
        + text(outX+10,y-3,name,"start",active?"top":"")
        + text(outX+10,y+14,pctScore(prediction.probabilities[j]),"start",active?"":"axis")
        + (compact ? "" : text(outX+10,y+30,`Bias ${signed(bias[j])}`,"start","axis"));
    }).join("");
    const descriptor = raw ? "weight" : "contribution";
    const summary = peak.value ? `Largest output ${descriptor} · ReLU ${peak.i+1} → ${MOVE_CLASSES[peak.j]} ${signed(peak.value,4)}` : "Output biases only";
    return `<svg viewBox="0 0 ${w} ${height}" aria-label="Sequence MLP architecture with 16 snapshots, 24 ReLU units and three probabilities" role="img">
      ${text(start+cell*3,18,"16 snapshots","middle","axis")}${text(unitX,18,"24 ReLU units","middle","axis")}${text(outX+8,18,"Forecast","middle","axis")}
      ${heat}${incoming}${wires}${units}${outputs}
    </svg><div class="lm-source">${escapeHtml(summary)} · Widths scaled within each layer</div>`;
  }

  // Every pane uses the same immutable forecast. Only the outcome can change.
  class ForecastInspector {
    constructor(tab) {
      this.tab = tab;
      this.r = tab.refs;
      this.frames = new Map();
      this.rows = [];
      this.held = null;
      this.raw = false;
      this.stream = null;
      this.streamTime = 0;
      this.waitStarted = tab.wallNow();
      this.horizon = 5000;
      this.lag = 5000;
      const r = this.r;
      r.traceEffects.addEventListener("click", () => { this.raw = false; this.render(); });
      r.traceWeights.addEventListener("click", () => { this.raw = true; this.render(); });
      r.traceTime.addEventListener("input", () => this.select(Number(r.traceTime.value)));
      r.tracePrev.addEventListener("click", () => this.select(this.index - 1));
      r.traceNext.addEventListener("click", () => this.select(this.index + 1));
      r.traceResult.addEventListener("click", () => {
        if (this.latestScored >= 0) {
          this.held = this.rows;
          this.select(this.latestScored);
        }
      });
      r.tracePause.addEventListener("click", () => {
        if (!this.held) return this.select(this.rows.length - 1);
        this.held = null;
        this.render();
      });
      r.historyRows.addEventListener("click", e => {
        const time = Number(e.target.closest?.("[data-trace-time]")?.dataset.traceTime);
        if (!time) return;
        const rows = this.historyFrames || this.rows;
        const index = rows.findIndex(row => row.time_ms === time);
        if (index < 0) return;
        this.held = rows;
        this.select(index);
        r.inspector.scrollIntoView?.({block:"center"});
      });
      const Observer = tab.options.ResizeObserver || root.ResizeObserver;
      if (Observer) {
        this.observer = new Observer(() => { if (tab.active) this.draw(); });
        this.observer.observe?.(r.traceAdaptive);
        this.observer.observe?.(r.traceFrozen);
        this.observer.observe?.(r.traceMlp);
      }
      this.render();
    }

    start() {
      this.stop();
      this.waitStarted = this.tab.wallNow();
      const Feed = this.tab.options.EventSource || root.EventSource;
      if (!Feed) return;
      let stream;
      try {
        stream = new Feed(this.tab.apiPrefix + this.tab.endpoints.modelStream);
      } catch {
        return; // The dashboard status request supplies the same latest forecast.
      }
      this.stream = stream;
      stream.onmessage = event => {
        if (this.stream !== stream || !this.tab.active) return;
        let batch;
        try { batch = JSON.parse(event.data); } catch { return; }
        this.accept(batch, true);
        this.tab.renderModelClock();
      };
      stream.onerror = () => {
        if (this.stream !== stream) return;
        this.streamTime = 0;
        this.clock(); // EventSource reconnects automatically on transient errors.
      };
    }

    stop() {
      this.stream?.close();
      this.stream = null;
      this.streamTime = 0;
    }

    destroy() {
      this.stop();
      this.observer?.disconnect();
    }

    fromStatus(model) {
      const d = model?.comparison;
      if (!d || this.lastStatus === d) return;
      this.lastStatus = d;
      this.accept({...d, features:model.features, horizon_ms:model.horizon_ms, max_label_lag_ms:model.max_label_lag_ms}, false);
    }

    accept(batch, streamed) {
      if (!batch || !Array.isArray(batch.predictions) || !isMatrix(batch.anchor_weights)
          || !Number.isFinite(batch.started_ms) || batch.started_ms < (this.started || 0)
          || !MODEL_INPUTS.every(([key],i) => batch.features?.[i] === key)) return;
      if (batch.started_ms !== this.started) {
        this.started = batch.started_ms;
        this.anchor = batch.anchor_weights;
        this.frames.clear();
        this.held = this.historyFrames = null;
        this.streamTime = 0;
      }
      this.horizon = batch.horizon_ms ?? this.horizon;
      this.lag = batch.max_label_lag_ms ?? this.lag;
      for (const row of batch.predictions) {
        const time = row?.time_ms;
        if (!Number.isFinite(time) || time < this.started || time > batch.as_of_ms) continue;
        const prior = this.frames.get(time);
        if (prior) {
          if (row.resolved_ms && !prior.resolved_ms) {
            prior.resolved_ms = row.resolved_ms;
            prior.actual = row.actual;
            prior.move_bps = row.move_bps;
          }
          continue;
        }
        if (!isVector(row.trace?.features, MODEL_INPUTS.length) || !isMatrix(row.trace.weights)
            || !Number.isFinite(row.mid) || !["adaptive","anchor","frozen"].every(k => isVector(row[k]?.probabilities,3))) continue;
        this.frames.set(time, {...row});
      }
      this.rows = [...this.frames.values()].sort((a,b) => a.time_ms-b.time_ms);
      for (const old of this.rows.splice(0, Math.max(0,this.rows.length-1000))) this.frames.delete(old.time_ms);
      if (streamed && this.frames.has(batch.as_of_ms)) this.streamTime = Math.max(this.streamTime, batch.as_of_ms);
      this.render();
    }

    select(index) {
      if (!this.rows.length) return;
      if (!this.held) this.held = this.rows;
      this.index = Math.max(0, Math.min(this.held.length-1, index));
      this.render();
    }

    clock() {
      const current = this.rows.at(-1);
      const age = current ? this.tab.wallNow()-current.time_ms : null;
      const streamed = !!current && current.time_ms === this.streamTime;
      const model = this.tab.status?.online_model;
      const stale = age === null || age < -FUTURE_TIMESTAMP_TOLERANCE_MS || age > this.horizon
        || (!streamed && (this.tab.errors.status || this.tab.statusLoading || !model
          || model.collector_active === false || model.collector_error || this.tab.status?.stream?.connected === false));
      const waiting = this.tab.wallNow() - this.waitStarted < 15000 && !this.tab.errors.status;
      const state = this.held ? "PAUSED" : !current ? (waiting ? "WAITING" : "UNAVAILABLE") : stale ? "STALE" : streamed ? "LIVE" : "POLLING";
      if (!current) this.tab.setText("traceBook", waiting ? "Waiting for a matched forecast" : "No model inputs yet · retrying automatically");
      this.tab.setText("traceState", state);
      this.r.traceState.className = `lm-badge ${["LIVE","POLLING"].includes(state) ? "pass" : "waiting"}`;
      const ageText = age === null || age < -FUTURE_TIMESTAMP_TOLERANCE_MS ? "waiting for data" : `${(Math.max(0,age)/1000).toFixed(1)}s ago`;
      this.tab.setText("traceSource", `Lighter BTC · book + tape · latest ${ageText}${this.held && stale ? " · stale" : ""}`);
      if (this.selected) {
        const row = this.selected;
        const elapsed = this.tab.wallNow() - row.time_ms;
        let outcome = elapsed > this.horizon + this.lag ? "Awaiting resolution · delayed" : "Outcome pending";
        if (row.resolved_ms) outcome = row.actual === null ? "Missed label" :
          `Actual ${MOVE_CLASSES[row.actual]} · ${signed(row.move_bps,2)} bps in ${((row.resolved_ms-row.time_ms)/1000).toFixed(2)}s`;
        this.tab.setText("traceOutcome", outcome);
      }
    }

    draw() {
      const row = this.selected;
      for (const [key, target] of [["adaptive",this.r.traceAdaptive],["anchor",this.r.traceFrozen]]) {
        if (!row) {
          target.innerHTML = '<div class="lm-wait">Waiting for model inputs</div>';
          continue;
        }
        const width = target.clientWidth;
        if (target.frame === row && target.raw === this.raw && target.drawWidth === width) continue;
        const weights = key === "adaptive" ? row.trace.weights : this.anchor;
        target.innerHTML = modelDiagram(width,row.trace.features,weights,row[key],this.raw);
        target.frame = row;
        target.raw = this.raw;
        target.drawWidth = width;
      }
      this.drawMlpArchitecture();
      const target = this.r.traceHybrid;
      if (target && target.frame !== row) {
        target.frame = row;
        const hybrid = row?.trace?.hybrid;
        target.innerHTML = row?.hybrid ? hybridDiagram(hybrid, row.hybrid_multi) : "";
        this.tab.setText("traceHybridSource", target.innerHTML
          ? `${kstClock(row.time_ms)} KST · ${displayValue(hybrid.updates)} online updates · forecast-time activations · original wallet uses 5s${row.hybrid_multi ? " · multi compares all four" : ""}`
          : "No hybrid forecast for this book");
        this.r.traceHybridAction.innerHTML = "";
      }
    }

    drawMlpArchitecture() {
      const target = this.r.traceMlp, row = this.selected, mlp = row?.trace?.mlp;
      if (!target) return;
      const width = target.clientWidth;
      if (target.frame === row && target.raw === this.raw && target.drawWidth === width) return;
      target.frame = row;
      target.raw = this.raw;
      target.drawWidth = width;
      if (!isVector(row?.sequence_mlp?.probabilities,3) || !isVector(mlp?.inputs,96)
          || !isVector(mlp.hidden,24) || !isVector(mlp.bias,3)
          || !Array.isArray(mlp.weights) || mlp.weights.length !== 3 || !mlp.weights.every(v => isVector(v,24))) {
        target.innerHTML = '<div class="lm-wait">Waiting for a recorded Sequence MLP forecast</div>';
        this.tab.setText("traceMlpSource", row ? "No network snapshot for this forecast" : "Waiting for model inputs");
        this.r.traceMlpAction.innerHTML = "";
        return;
      }
      target.innerHTML = sequenceMlpDiagram(width, row.sequence_mlp, mlp, this.raw);
      this.tab.setText("traceMlpSource", `${kstClock(row.time_ms)} KST · ${displayValue(mlp.updates)} online updates · ${mlp.hidden.filter(v => v>0).length} of 24 units active`);
    }

    render() {
      const r = this.r, rows = this.held || this.rows;
      if (!this.held) this.index = rows.length-1;
      this.selected = rows[this.index];
      const row = this.selected;
      r.traceEffects.setAttribute("aria-pressed", String(!this.raw));
      r.traceWeights.setAttribute("aria-pressed", String(this.raw));
      r.tracePrev.disabled = this.index <= 0;
      r.traceNext.disabled = this.index >= rows.length-1;
      r.traceTime.disabled = rows.length < 2;
      r.traceTime.max = String(Math.max(0,rows.length-1));
      r.traceTime.value = String(Math.max(0,this.index));
      r.tracePause.disabled = !row;
      this.tab.setText("traceCount", row ? `${this.index+1} / ${rows.length}` : "—");
      this.tab.setText("tracePause", this.held ? "Go live" : "Pause view");
      this.latestScored = this.rows.findLastIndex(item => Number.isInteger(item.actual));
      const scored = this.rows[this.latestScored];
      r.traceResult.hidden = !scored || !!this.held;
      if (scored && !this.held) {
        const result = key => MOVE_CLASSES[scored[key].class] + (scored[key].class === scored.actual ? " ✓" : " ×");
        this.tab.setText("traceResult", `Inspect last scored · ${kstClock(scored.time_ms)} KST · Actual ${MOVE_CLASSES[scored.actual]} · Adaptive ${result("adaptive")} · Frozen ${result("anchor")}${scored.sequence_mlp ? " · MLP " + result("sequence_mlp") : ""}${scored.hybrid ? " · Hybrid " + result("hybrid") : ""}`);
      }
      this.tab.setText("traceExplanation", this.raw ? "Weight of each input in the class score" : "Contribution to class score · scaled input × weight");
      this.clock();
      this.draw();
      if (!row) return;
      r.traceTime.setAttribute("aria-valuetext", `${kstClock(row.time_ms)} KST`);
      this.tab.setText("traceBook", `${this.horizon/1000}s forecast · ${kstClock(row.time_ms)} KST · BTC ${usd(row.mid,2)}`);
      this.tab.setText("traceTraining", `${displayValue(row.trace.updates)} lifetime updates at forecast time`);
      this.tab.setText("traceLaunch", `Weights fixed ${formatKstDateTime(this.started)}`);
      this.tab.setText("traceUniform", `Uniform control · ${pctScore(row.frozen.probabilities[0])} per class · no signal`);
      const decision = call => {
        const reason = {filled:"filled",occupied:"wallet busy",depth:"thin book",capacity:"capacity",stale:"stale book"};
        if (call.execution === "edge") return "Entry blocked · below expected edge";
        return call.action ? `${sideText(call.action)} signal · ${reason[call.execution] || "unfilled"}` : "No signal";
      };
      r.traceAdaptiveAction.innerHTML = decision(row.adaptive);
      r.traceFrozenAction.innerHTML = decision(row.anchor);
      if (r.traceHybridAction) r.traceHybridAction.innerHTML = row.hybrid
        ? "Original · " + decision(row.hybrid) + (row.hybrid_multi
          ? `<br><span style="color:#ff9d83">Multi${row.hybrid_multi.raw_action ? " · "+row.hybrid_multi.horizon_ms/1000+"s" : ""}</span> · ${decision(row.hybrid_multi)}` : "") : "";
      if (r.traceMlpAction) r.traceMlpAction.innerHTML = row.sequence_mlp ? decision(row.sequence_mlp) : "";
    }
  }

  function displayValue(value, options = {}) {
    if (value && typeof value === "object" && !Array.isArray(value)) {
      if (typeof value.display === "string" && value.display.trim()) return value.display.trim();
      const numeric = finiteNumber(value.value);
      if (numeric === null) return "UNAVAILABLE";
      const digits = Number.isInteger(value.decimals) ? value.decimals : options.digits;
      const formatted = Number.isInteger(digits) ? numeric.toFixed(digits) : String(numeric);
      return `${formatted}${value.unit ? ` ${value.unit}` : ""}`;
    }
    if (typeof value === "string" && value.trim() && finiteNumber(value) === null) return value.trim();
    const numeric = finiteNumber(value);
    if (numeric === null) return "UNAVAILABLE";
    const formatted = Number.isInteger(options.digits) ? numeric.toFixed(options.digits) : String(numeric);
    return `${options.prefix || ""}${formatted}${options.suffix || ""}`;
  }

  function normalizeLevel(level) {
    const price = finiteNumber(Array.isArray(level) ? level[0] : level?.price);
    const size = finiteNumber(Array.isArray(level) ? level[1] : (level?.size ?? level?.quantity ?? level?.qty));
    if (price === null || price <= 0 || size === null || size <= 0) return null;
    return {price, size};
  }

  function normalizeBook(payload, requestedDepth = 10) {
    const depth = Math.max(1, Math.min(100, Math.floor(finiteNumber(requestedDepth) ?? 10)));
    const rawBook = payload?.order_book || payload?.book || payload || {};
    const normalizeSide = (levels, descending) => {
      const result = Array.isArray(levels) ? levels.map(normalizeLevel).filter(Boolean) : [];
      result.sort((left, right) => descending ? right.price - left.price : left.price - right.price);
      let cumulative = 0;
      return result.slice(0, depth).map((level) => {
        cumulative += level.size;
        return {...level, cumulative};
      });
    };
    return {
      depth,
      bids: normalizeSide(rawBook.bids, true),
      asks: normalizeSide(rawBook.asks, false),
    };
  }

  function metricValue(container, keys) {
    for (const key of keys) {
      const candidate = container?.[key];
      if (candidate && typeof candidate === "object" && !Array.isArray(candidate)) {
        if (finiteNumber(candidate.value) !== null || (typeof candidate.display === "string" && candidate.display.trim())) {
          return candidate;
        }
      } else if (finiteNumber(candidate) !== null) {
        return candidate;
      }
    }
    return null;
  }

  function metricNumeric(metric) {
    return finiteNumber(metric && typeof metric === "object" ? metric.value : metric);
  }

  function deriveBookMetrics(payload, requestedDepth = 10) {
    const book = normalizeBook(payload, requestedDepth);
    const supplied = payload?.metrics || payload?.microstructure || payload?.latest_evaluation?.metrics || {};
    const bestBid = book.bids[0] || null;
    const bestAsk = book.asks[0] || null;
    const spreadDerived = bestBid && bestAsk ? bestAsk.price - bestBid.price : null;
    const midpoint = bestBid && bestAsk ? (bestAsk.price + bestBid.price) / 2 : null;
    const spreadBpsDerived = spreadDerived !== null && midpoint > 0 ? (spreadDerived / midpoint) * 10000 : null;
    const hasRequestedDepth = book.bids.length >= book.depth && book.asks.length >= book.depth;
    const bidDepth = hasRequestedDepth ? book.bids.reduce((sum, level) => sum + level.size, 0) : null;
    const askDepth = hasRequestedDepth ? book.asks.reduce((sum, level) => sum + level.size, 0) : null;
    const totalDepth = bidDepth !== null && askDepth !== null ? bidDepth + askDepth : null;
    const imbalanceDerived = totalDepth > 0 ? (bidDepth - askDepth) / totalDepth : null;
    const topSize = bestBid && bestAsk ? bestBid.size + bestAsk.size : null;
    const micropriceDerived = topSize > 0
      ? ((bestAsk.price * bestBid.size) + (bestBid.price * bestAsk.size)) / topSize
      : null;

    const suppliedSpread = metricValue(supplied, ["spread", "spread_absolute"]);
    const suppliedSpreadBps = metricValue(supplied, ["spread_bps"]);
    const suppliedImbalance = metricValue(supplied, ["top_n_depth_imbalance", "depth_imbalance"]);
    const suppliedMicroprice = metricValue(supplied, ["microprice"]);
    const tradeFlow = metricValue(supplied, ["trade_flow", "signed_trade_flow", "trade_flow_imbalance"]);
    const momentum = metricValue(supplied, ["momentum", "trade_momentum", "price_momentum_bps"]);

    return {
      book,
      bestBid: bestBid?.price ?? null,
      bestAsk: bestAsk?.price ?? null,
      spread: suppliedSpread ?? spreadDerived,
      spreadBps: suppliedSpreadBps ?? spreadBpsDerived,
      imbalance: suppliedImbalance ?? imbalanceDerived,
      microprice: suppliedMicroprice ?? micropriceDerived,
      tradeFlow,
      momentum,
      source: {
        spread: suppliedSpread !== null ? "endpoint" : (spreadDerived !== null ? "derived from visible book" : "unavailable"),
        spreadBps: suppliedSpreadBps !== null ? "endpoint" : (spreadBpsDerived !== null ? "derived from visible book" : "unavailable"),
        imbalance: suppliedImbalance !== null ? "endpoint" : (imbalanceDerived !== null ? "derived from visible book" : "unavailable"),
        microprice: suppliedMicroprice !== null ? "endpoint" : (micropriceDerived !== null ? "derived from top of book" : "unavailable"),
        tradeFlow: tradeFlow !== null ? "endpoint" : "unavailable",
        momentum: momentum !== null ? "endpoint" : "unavailable",
      },
    };
  }

  function conditionState(condition, context = {}) {
    if (!condition || context.available === false || condition.available === false || condition.stale === true) {
      return "UNAVAILABLE";
    }
    if (condition.enabled === false) return "OFF";
    const explicit = typeof condition.state === "string" ? condition.state.trim().toUpperCase() : "";
    if (VALID_CONDITION_STATES.has(explicit)) return explicit;
    if (condition.pass === true || condition.passed === true) return "PASS";
    if (condition.pass === false || condition.passed === false) return "WAITING";
    return "UNAVAILABLE";
  }

  function humanizeKey(key) {
    return String(key || "condition").replace(/[_-]+/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
  }

  function normalizeConditionCollection(raw, meta = {}) {
    if (!raw) return [];
    let values;
    if (Array.isArray(raw)) {
      values = raw;
    } else if (raw.conditions && Array.isArray(raw.conditions)) {
      values = raw.conditions;
    } else if (raw.conditions && typeof raw.conditions === "object") {
      values = Object.entries(raw.conditions).map(([key, value]) => ({key, ...(value || {})}));
    } else if (raw.condition_pass && typeof raw.condition_pass === "object") {
      values = Object.entries(raw.condition_pass).map(([key, pass]) => ({
        key,
        pass,
        enabled: raw.condition_enabled?.[key] !== false,
        measured: raw.condition_values?.[key],
        threshold: raw.condition_thresholds?.[key],
      }));
    } else if (typeof raw === "object") {
      values = Object.entries(raw).map(([key, value]) => {
        if (value && typeof value === "object") return {key, ...value};
        return {key, pass: value};
      });
    } else {
      return [];
    }

    return values.map((value, index) => {
      const condition = value && typeof value === "object" ? value : {};
      const key = String(condition.key || condition.id || `condition_${index + 1}`);
      const normalizedCondition = {
        ...condition,
        state: condition.state ?? condition.status,
        measured: condition.measured ?? condition.measured_value,
      };
      return {
        ...normalizedCondition,
        key,
        label: String(condition.label || condition.name || humanizeKey(key)),
        state: conditionState(normalizedCondition, meta),
        source: condition.source || meta.source || null,
        timestamp: condition.timestamp_ms ?? condition.timestamp ?? condition.source_timestamp_ms ?? meta.timestamp ?? null,
      };
    });
  }

  function combineConditionStreams(paperRaw, liveRaw, paperMeta = {}, liveMeta = {}) {
    const paper = normalizeConditionCollection(paperRaw, paperMeta);
    const live = normalizeConditionCollection(liveRaw, liveMeta);
    const orderedKeys = [];
    const byKey = new Map();
    const add = (stream, kind) => stream.forEach((condition) => {
      if (!byKey.has(condition.key)) {
        orderedKeys.push(condition.key);
        byKey.set(condition.key, {key: condition.key, label: condition.label, paper: null, live: null});
      }
      const row = byKey.get(condition.key);
      row.label ||= condition.label;
      row[kind] = condition;
    });
    add(paper, "paper");
    add(live, "live");
    return orderedKeys.map((key) => byKey.get(key));
  }

  function countField(payload, fieldNames, arrayNames) {
    for (const container of [payload?.summary, payload]) {
      for (const field of fieldNames) {
        const value = finiteNumber(container?.[field]);
        if (value !== null && value >= 0) return Math.floor(value);
      }
    }
    for (const field of arrayNames) {
      if (Array.isArray(payload?.[field])) return payload[field].length;
    }
    return null;
  }

  function normalizeReplayCounts(payload) {
    return {
      entrySignals: countField(payload, ["entry_signal_count", "signal_count"], ["entry_signals"]),
      exitSignals: countField(payload, ["exit_signal_count"], ["exit_signals"]),
      fills: countField(payload, ["fill_count", "simulated_fill_count"], ["fills", "simulated_fills"]),
      trades: countField(payload, ["trade_count", "trades"], ["trades"]),
    };
  }

  function normalizeCandleBars(payload) {
    const rows = Array.isArray(payload?.bars) ? payload.bars : [];
    const byTime = new Map();
    rows.forEach((row) => {
      const time = finiteNumber(row?.time ?? row?.timestamp);
      const value = finiteNumber(row?.value ?? row?.close);
      if (time === null || time <= 0 || value === null || value <= 0) return;
      byTime.set(time, {
        time,
        value,
        open: finiteNumber(row?.open),
        high: finiteNumber(row?.high),
        low: finiteNumber(row?.low),
        close: finiteNumber(row?.close) ?? value,
        volume: finiteNumber(row?.volume),
      });
    });
    return [...byTime.values()].sort((left, right) => left.time - right.time);
  }

  function movingAverageSeries(bars, windowSize) {
    const size = Math.floor(finiteNumber(windowSize) ?? 0);
    if (!Array.isArray(bars) || size < 1 || bars.length < size) return [];
    let rolling = 0;
    const result = [];
    bars.forEach((bar, index) => {
      rolling += bar.value;
      if (index >= size) rolling -= bars[index - size].value;
      if (index >= size - 1) result.push({time: bar.time, value: rolling / size});
    });
    return result;
  }

  function accountUnrealizedPnl(account) {
    if (!Array.isArray(account?.positions)) return null;
    if (!account.positions.length) return 0;
    let total = 0;
    for (const position of account.positions) {
      const pnl = finiteNumber(position?.unrealized_pnl);
      if (pnl === null) return null;
      total += pnl;
    }
    return total;
  }

  function accountPayloadUsable(account) {
    return Boolean(
      account
      && account.success !== false
      && account.authenticated === true
      && account.account_stale !== true
      && finiteNumber(account.collateral) !== null
      && finiteNumber(account.available_margin) !== null
      && Array.isArray(account.positions)
      && accountUnrealizedPnl(account) !== null
      && timestampMilliseconds(account.account_updated_ms) !== null
    );
  }

  function sourceTimestampMilliseconds(payload) {
    if (!payload || typeof payload !== "object") return null;
    const source = payload.source && typeof payload.source === "object" ? payload.source : null;
    const sourceMeta = payload.source_meta && typeof payload.source_meta === "object" ? payload.source_meta : null;
    return timestampMilliseconds(
      payload.timestamp_ms
      ?? payload.source_timestamp_ms
      ?? payload.received_at_ms
      ?? payload.condition_timestamp_ms
      ?? payload.latest_condition_time
      ?? payload.time
      ?? source?.timestamp_ms
      ?? source?.source_timestamp_ms
      ?? sourceMeta?.latest_timestamp_ms
      ?? sourceMeta?.timestamp_ms,
    );
  }

  function sourceAgeMilliseconds(payload, wallNowMilliseconds) {
    const timestamp = sourceTimestampMilliseconds(payload);
    const now = finiteNumber(wallNowMilliseconds);
    if (timestamp === null || now === null) return null;
    if (timestamp > now + FUTURE_TIMESTAMP_TOLERANCE_MS) return null;
    return Math.max(0, now - timestamp);
  }

  function payloadStaleByAge(payload, wallNowMilliseconds, maximumAgeMilliseconds) {
    if (!payload || payload.stale === true) return true;
    const age = sourceAgeMilliseconds(payload, wallNowMilliseconds);
    const maximumAge = finiteNumber(maximumAgeMilliseconds);
    return age === null || maximumAge === null || maximumAge < 0 || age > maximumAge;
  }

  function accountAgeMilliseconds(account, wallNowMilliseconds) {
    const timestamp = timestampMilliseconds(account?.account_updated_ms);
    const now = finiteNumber(wallNowMilliseconds);
    if (timestamp === null || now === null) return null;
    if (timestamp > now + FUTURE_TIMESTAMP_TOLERANCE_MS) return null;
    return Math.max(0, now - timestamp);
  }

  function accountPayloadStale(account, wallNowMilliseconds, maximumAgeMilliseconds = ACCOUNT_FRESHNESS_MS) {
    if (!account || account.account_stale === true) return true;
    const age = accountAgeMilliseconds(account, wallNowMilliseconds);
    const maximumAge = finiteNumber(maximumAgeMilliseconds);
    return age === null || maximumAge === null || maximumAge < 0 || age > maximumAge;
  }

  function chartPayloadStale(payload, bars, interval, wallNowMilliseconds) {
    // The candle cache sets payload.stale while a refresh is already in flight.
    // That flag is not the market age. A current candle stays usable; only a
    // missing series or a latest open older than three intervals is stale.
    void payload;
    if (!bars.length) return true;
    const lastMilliseconds = timestampMilliseconds(bars.at(-1)?.time);
    const seconds = INTERVAL_SECONDS[interval];
    if (lastMilliseconds === null || !seconds) return true;
    const now = finiteNumber(wallNowMilliseconds);
    if (now === null) return true;
    if (lastMilliseconds > now + FUTURE_TIMESTAMP_TOLERANCE_MS) return true;
    return Math.max(0, now - lastMilliseconds) > seconds * 3 * 1000;
  }

  function entrySignalTimestampSeconds(signal) {
    const candidate = signal?.timestamp_ms
      ?? signal?.source_timestamp_ms
      ?? signal?.time
      ?? signal?.source?.timestamp_ms;
    const milliseconds = timestampMilliseconds(candidate);
    return milliseconds === null ? null : milliseconds / 1000;
  }

  function entrySignalSide(signal) {
    const numeric = finiteNumber(signal?.side ?? signal?.candidate_side);
    if (numeric !== null && numeric !== 0) return numeric > 0 ? 1 : -1;
    const direction = String(signal?.direction || "").trim().toLowerCase();
    if (direction === "long") return 1;
    if (direction === "short") return -1;
    return null;
  }

  function containingCandleTime(bars, timestampSeconds, interval) {
    const seconds = INTERVAL_SECONDS[interval];
    const timestamp = finiteNumber(timestampSeconds);
    if (!Array.isArray(bars) || !bars.length || timestamp === null || !seconds) return null;
    let low = 0;
    let high = bars.length - 1;
    let match = -1;
    while (low <= high) {
      const middle = Math.floor((low + high) / 2);
      const time = finiteNumber(bars[middle]?.time);
      if (time === null) return null;
      if (time <= timestamp) {
        match = middle;
        low = middle + 1;
      } else {
        high = middle - 1;
      }
    }
    if (match < 0) return null;
    const candleTime = Number(bars[match].time);
    return timestamp < candleTime + seconds ? candleTime : null;
  }

  function replayEntrySignalMarkers(replay, bars, interval) {
    const signals = Array.isArray(replay?.entry_signals) ? replay.entry_signals : [];
    const grouped = new Map();
    signals.forEach((signal) => {
      const timestamp = entrySignalTimestampSeconds(signal);
      const side = entrySignalSide(signal);
      const candleTime = containingCandleTime(bars, timestamp, interval);
      if (candleTime === null || side === null) return;
      const key = `${candleTime}:${side}`;
      const group = grouped.get(key) || {time: candleTime, side, count: 0, signals: []};
      group.count += 1;
      group.signals.push(signal);
      grouped.set(key, group);
    });
    return [...grouped.values()]
      .sort((left, right) => left.time - right.time || right.side - left.side)
      .map((group) => {
        const long = group.side > 0;
        return {
          time: group.time,
          position: long ? "belowBar" : "aboveBar",
          color: long ? "#16a34a" : "#dc2626",
          shape: long ? "arrowUp" : "arrowDown",
          text: group.count > 1 ? `×${group.count}` : "",
          direction: long ? "long" : "short",
          count: group.count,
          is_entry: true,
          is_signal: true,
          source: "replay.entry_signals",
          signals: group.signals,
        };
      });
  }

  function usdDisplay(value) {
    const numeric = finiteNumber(value);
    return numeric === null ? "UNAVAILABLE" : `$${numeric.toFixed(numeric && Math.abs(numeric) < 1 ? 6 : 2)} USD`;
  }

  function signedUsdDisplay(value) {
    const numeric = finiteNumber(value);
    if (numeric === null) return "UNAVAILABLE";
    return `${numeric >= 0 ? "+" : "-"}$${Math.abs(numeric).toFixed(2)} USD`;
  }

  function paperSideLabel(value) {
    const numeric = finiteNumber(value);
    if (numeric === null || numeric === 0) return "UNAVAILABLE";
    return numeric > 0 ? "LONG" : "SHORT";
  }

  function sourceLine(kind, payload, options = {}) {
    const rawSource = payload?.source || payload?.market_source || options.source;
    const source = rawSource && typeof rawSource === "object"
      ? [rawSource.name, rawSource.instrument].filter(Boolean).join(" · ") || "source unavailable"
      : rawSource || "source unavailable";
    const timestamp = payload?.timestamp_ms ?? payload?.timestamp ?? payload?.source_timestamp_ms ?? payload?.time
      ?? (rawSource && typeof rawSource === "object" ? rawSource.timestamp_ms : null) ?? options.timestamp;
    const stale = options.stale || payload?.stale === true;
    const freshness = stale ? "STALE · " : "";
    return `${kind.toUpperCase()} · ${freshness}${source} · ${formatKstDateTime(timestamp)}`;
  }

  function apiPrefixFromLocation(locationLike) {
    const pathname = locationLike?.pathname || "";
    return pathname.startsWith("/skhynix") ? "/skhynix" : "";
  }

  function configConditions(status) {
    const raw = status?.config?.conditions || status?.config_schema?.conditions;
    return Array.isArray(raw) ? raw.filter((condition) => condition && (condition.key || condition.id)) : [];
  }

  class LighterMicroTab {
    constructor(host, options = {}) {
      if (!host) throw new Error("LighterMicroTab requires a host element");
      this.host = host;
      this.options = options;
      this.endpoints = {...DEFAULT_ENDPOINTS, ...(options.endpoints || {})};
      this.apiPrefix = options.apiPrefix ?? apiPrefixFromLocation(options.location || root.location);
      this.fetchImpl = options.fetchImpl || root.fetch?.bind(root);
      this.confirmImpl = options.confirmImpl || root.confirm?.bind(root) || (() => false);
      this.tokenProvider = options.tokenProvider || (() => root.terminalLockManager?.token || null);
      this.storage = options.storage || root.localStorage || null;
      this.equityPeriod = storageGet(this.storage, EQUITY_PERIOD_KEY) === "lifetime" ? "lifetime" : "matched";
      this.chartLibrary = options.chartLibrary || root.LightweightCharts || null;
      this.elapsedNow = options.elapsedNowProvider || (() => root.performance?.now?.() ?? Date.now());
      this.wallNow = options.wallNowProvider || (() => Date.now());
      this.pollIntervalMs = Math.max(1000, finiteNumber(options.pollIntervalMs) ?? DEFAULT_POLL_INTERVAL_MS);
      this.marketPollIntervalMs = Math.max(100, Math.min(
        DEFAULT_QUOTE_FRESHNESS_MS,
        finiteNumber(options.marketPollIntervalMs) ?? DEFAULT_MARKET_POLL_INTERVAL_MS,
      ));
      this.freshnessIntervalMs = Math.max(100, finiteNumber(options.freshnessIntervalMs) ?? FRESHNESS_RENDER_INTERVAL_MS);
      this.retryDelayMs = Math.max(0, finiteNumber(options.retryDelayMs) ?? DEFAULT_RETRY_DELAY_MS);
      this.criticalRetryAttempts = Math.max(1, Math.min(3, Math.floor(finiteNumber(options.criticalRetryAttempts) ?? DEFAULT_CRITICAL_RETRY_ATTEMPTS)));
      this.accountRequestTimeoutMs = Math.max(5000, finiteNumber(options.accountRequestTimeoutMs) ?? DEFAULT_ACCOUNT_REQUEST_TIMEOUT_MS);
      this.chartRequestTimeoutMs = Math.max(5000, finiteNumber(options.chartRequestTimeoutMs) ?? DEFAULT_CHART_REQUEST_TIMEOUT_MS);
      this.delayImpl = options.delayImpl || ((milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds)));
      this.depth = Math.max(1, Math.min(SNAPSHOT_DEPTH_LIMIT, Math.floor(finiteNumber(options.depth) ?? 10)));
      this.interval = validChartInterval(options.interval)
        || validChartInterval(storageGet(this.storage, INTERVAL_STORAGE_KEY))
        || "1m";
      this.mounted = false;
      this.refreshing = false;
      this.refreshPromise = null;
      this.refreshController = null;
      this.active = false;
      this.activationSequence = 0;
      this.pollTimer = null;
      this.marketPollTimer = null;
      this.marketRefreshPromise = null;
      this.marketRefreshController = null;
      this.marketRefreshGeneration = 0;
      this.fullRefreshOwnsMarket = false;
      this.freshnessTimer = null;
      this.lastFreshnessSignature = null;
      this.snapshot = null;
      this.status = null;
      this.statusReceivedAtMs = null;
      this.replay = null;
      this.replayInvalidatedByConfig = false;
      this.replayRecoveryPending = false;
      this.account = null;
      this.accountLastFresh = null;
      this.chartPayload = null;
      this.accountLoading = false;
      this.chartLoading = false;
      this.snapshotLoading = false;
      this.statusLoading = false;
      this.replayLoading = false;
      this.errors = {snapshot: null, status: null, replay: null, config: null, account: null, chart: null};
      this.liveUnlocked = false;
      this.draftDirty = false;
      this.refs = {};
      this.chart = null;
      this.priceSeries = null;
      this.ma7Series = null;
      this.ma24Series = null;
      this.bars = [];
      this.ma7 = [];
      this.ma24 = [];
      this.chartRendered = false;
      this.chartDataInterval = null;
      this.chartRequest = 0;
      this.intervalChangeSequence = 0;
      this.intervalChangePending = false;
      this.intervalChartController = null;
      this.chartRanges = {};
      this.entryMarkers = [];
      this.externalEntryMarkers = [];
      this.entryMarkerPrimitive = null;
      this.resizeObserver = null;
      this.readiness = {cycle: 0, startedAt: null, accountMs: null, chartMs: null};
    }

    markup() {
      return `
        <style>
          .lighterMicroTerminal{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#e4edf6;background:#0b1017;padding:18px 3vw 36px;box-sizing:border-box;font-variant-numeric:tabular-nums}
          .lighterMicroTerminal *{box-sizing:border-box}.lm-head{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;flex-wrap:wrap;margin-bottom:14px;border-bottom:1px solid #253242;padding-bottom:15px}
          .lm-head h2{font-size:24px;letter-spacing:-.5px;margin:0}.lm-kicker{font-size:11px;letter-spacing:1px;color:#76baff;font-weight:700;margin-bottom:4px}.lm-sub{font-size:12px;color:#9aaec2;margin:4px 0 0}.lm-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
          .lighterMicroTerminal .lm-btn{width:auto;min-width:0}
          .lm-btn{border:1px solid #31445c;background:#162332;color:#76baff;border-radius:6px;padding:7px 11px;font-weight:700;cursor:pointer}.lm-btn:hover{color:#fff}.lm-btn:disabled{opacity:.45;cursor:not-allowed}
          .lm-btn-primary{background:#294565;color:#fff;border-color:#5285b7}.lm-pill{font-size:11px;font-weight:800;border-radius:5px;letter-spacing:1px;padding:5px 8px;background:#123832;color:#6de6c3;border:1px solid #226354}
          .lm-pill.editing{background:#45232e;color:#ffbd61;border-color:#84522a}.lm-source{font-size:11px;color:#9aaec2;margin-top:6px}.lm-error{font-size:12px;color:#ff8188;min-height:18px;margin:4px 0 8px}
          .lm-grid{display:grid;grid-template-columns:repeat(5,minmax(130px,1fr));gap:10px;margin:12px 0}.lm-card,.lm-panel{background:#111923;border:1px solid #253242;border-radius:10px;padding:13px}
          .lm-card span{display:block;font-size:10px;letter-spacing:.04em;text-transform:uppercase;color:#9aaec2}.lm-card strong{display:block;font-size:18px;margin-top:5px;color:#e4edf6}.lm-card small{color:#9aaec2;font-size:10px}
          .lm-columns{display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,.95fr);gap:14px;margin-top:14px}.lm-panel h3{font-size:15px;margin:0 0 9px;color:#e4edf6}.lm-panel h4{font-size:12px;margin:12px 0 7px;color:#b8d9ff}
          .lm-ladders{display:grid;grid-template-columns:1fr 1fr;gap:10px}.lm-table{width:100%;border-collapse:collapse;font-size:11px;white-space:nowrap}.lm-table th,.lm-table td{padding:6px;border-bottom:1px solid #253242;text-align:right}.lm-table th:first-child,.lm-table td:first-child{text-align:left}.lm-ask{color:#ff8188}.lm-bid{color:#42d6ac}
          .lm-unavailable{text-align:center!important;color:#9aaec2!important;padding:18px!important}.lm-condition td:nth-child(2),.lm-condition td:nth-child(3){text-align:left}.lm-badge{display:inline-block;border-radius:5px;padding:3px 7px;font-weight:800;font-size:10px;background:#162332;color:#9aaec2}
          .lm-badge.pass{background:#123832;color:#6de6c3}.lm-badge.waiting{background:#33261b;color:#ffd79f}.lm-badge.off{background:#162332;color:#9aaec2}.lm-badge.unavailable{background:#162332;color:#9aaec2}.lm-badge.blocked{background:#45232e;color:#ff8188}
          .lm-replay{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}.lm-replay .lm-card{background:#101e2c}.lm-safeguard{display:flex;justify-content:space-between;gap:12px;padding:8px 0;border-bottom:1px solid #253242}.lm-safeguard:last-child{border-bottom:0}.lm-safeguard small{display:block;color:#9aaec2;margin-top:2px}
          .lm-live-note{font-size:11px;color:#9aaec2;background:#101e2c;border-radius:6px;padding:9px;margin-bottom:10px}.lm-control-row{display:grid;grid-template-columns:minmax(140px,1fr) 90px minmax(120px,.8fr);align-items:center;gap:8px;padding:8px 0;border-bottom:1px solid #253242;font-size:12px}
          .lm-control-row input[type=number]{width:100%;padding:6px;border:1px solid #31445c;border-radius:5px;background:#0b1017;color:#e4edf6}.lm-live-footer{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-top:12px}.lm-live-footer label{font-size:11px;font-weight:700}.lm-live-message{font-size:11px;color:#9aaec2}
          .lm-readiness{display:flex;gap:12px;flex-wrap:wrap;font-size:11px;color:#9aaec2;background:#101e2c;border-radius:6px;padding:8px 10px}.lm-readiness strong{color:#e4edf6}.lm-account-grid{display:grid;grid-template-columns:repeat(4,minmax(115px,1fr));gap:8px;margin-bottom:10px}
          .lm-chart-head{display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap}.lm-intervals{display:flex;gap:5px}.lm-interval.active,.lm-interval[aria-pressed=true]{background:#294565;color:#fff;border-color:#5285b7}.lm-chart-host{height:340px;min-height:260px;width:100%;position:relative;margin-top:8px}.lm-chart-legend{display:flex;gap:12px;flex-wrap:wrap;font-size:10px;color:#9aaec2;margin-top:6px}.lm-chart-legend i{display:inline-block;width:16px;height:2px;vertical-align:middle;margin-right:4px}.lm-account-stale{background:#33261b}.lm-position-side.long{color:#42d6ac}.lm-position-side.short{color:#ff8188}
          .lm-assumption-groups{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}.lm-assumption-group{border:1px solid #253242;border-radius:6px;padding:10px;background:#101e2c}.lm-assumption-group h4{margin:0 0 6px}.lm-assumption-row{display:flex;justify-content:space-between;gap:12px;padding:5px 0;border-bottom:1px solid #253242;font-size:11px}.lm-assumption-row:last-child{border-bottom:0}.lm-assumption-row span{color:#9aaec2}.lm-assumption-row strong{text-align:right}.lm-assumption-detail{display:block;color:#9aaec2;font-weight:400;margin-top:2px}.lm-mandatory-note{font-size:11px;color:#ffd79f;background:#33261b;border-radius:6px;padding:8px;margin:6px 0}.lm-model-banner{display:grid;grid-template-columns:minmax(0,1.7fr) repeat(3,minmax(130px,1fr));gap:10px;margin:14px 0}.lm-model-banner>div{background:#111923;border:1px solid #253242;border-radius:10px;padding:12px}.lm-model-banner .lm-model-primary{background:#101e2c;border-color:#31445c}.lm-eyebrow{display:block;color:#9aaec2;font-size:10px;letter-spacing:.08em;text-transform:uppercase}.lm-model-banner strong{display:block;font-size:20px;margin-top:4px}.lm-model-banner small{display:block;color:#9aaec2;margin-top:3px}.lm-paper-stats{grid-template-columns:repeat(4,minmax(130px,1fr));margin-top:10px}.lm-ledger{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:12px}.lm-ledger .scroll{max-height:260px;overflow:auto}.lm-positive{color:#42d6ac}.lm-negative{color:#ff8188}.lm-muted{color:#9aaec2}
          @media(max-width:1000px){.lm-grid{grid-template-columns:repeat(2,minmax(130px,1fr))}.lm-columns,.lm-ledger{grid-template-columns:1fr}.lm-replay{grid-template-columns:repeat(2,1fr)}.lm-assumption-groups{grid-template-columns:1fr}.lm-model-banner{grid-template-columns:repeat(2,minmax(130px,1fr))}.lm-model-banner .lm-model-primary{grid-column:1/-1}}
          .lighterMicroTerminal .lm-panel,.lighterMicroTerminal .lm-grid>*,.lm-ledger>div,.lm-ladders>div{min-width:0;overflow-x:auto}
          .lighterMicroTerminal .scroll{overflow-x:auto}.lighterMicroTerminal .lm-error:empty{display:none}
          .lighterMicroTerminal .lm-source,.lighterMicroTerminal .lm-card,.lm-model-banner>div{overflow-wrap:anywhere}
          .lm-model-banner{grid-template-columns:1.3fr 1fr 1fr 1fr}.lm-model-banner strong{letter-spacing:-.02em}
          .lm-model-banner small,.lm-live-note,.lm-source{line-height:1.5}.lm-model-banner small{font-size:12px}
          .lm-model-banner progress[hidden]{display:none}.lm-model-banner progress{display:block;height:6px;width:100%;accent-color:#42d6ac;margin-top:8px}
          .lm-wallet{background:#101e2c;border-left:3px solid var(--model-color);border-radius:6px;padding:10px 12px;margin:8px 0;line-height:1.45;font-size:12px}
          .lm-wallet-head,.lm-compare-heading{display:flex;align-items:center;justify-content:space-between;gap:6px 10px;flex-wrap:wrap}
          .lm-wallet-head b{font-size:14px;margin-right:6px}.lm-wallet small{font-size:11px;color:#9aaec2}
          .lm-wallet-values{display:grid;grid-template-columns:1.3fr 1.05fr 1.05fr 1fr;gap:5px;margin:6px 0;font-size:13px}
          .lm-wallet-values small,.lm-wallet .lm-delayed{display:block}.lm-wallet .lm-delayed{color:#ffbd61}
          .lm-inspector{margin-top:14px;min-width:0;--wire-plus:#56d9c1;--wire-minus:#ff9b7e}
          .lm-inspector h3,.lm-inspector h4{margin:0}.lm-inspector .lm-chart-head{gap:8px 16px}
          .lm-inspector .lm-btn{font-size:12px;padding:6px 10px;line-height:18px}
          .lm-class-histograms{display:grid;grid-template-columns:1fr;gap:12px}.lm-class-histogram{min-width:0;border:1px solid #253242;border-radius:7px;padding:10px;background:#101e2c;overflow-x:auto}.lm-class-histogram h5{font-size:13px;margin:0 0 5px}.lm-class-histogram svg{display:block;width:100%;height:auto}.lm-class-histogram .lm-empty-plot{padding:38px 4px;font-size:11px}
          .lm-inspector-title{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
          .lm-inspector .lm-source{margin:0}.lm-inspector-tools{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
          .lm-frame{display:flex;align-items:center;flex-wrap:wrap;gap:6px 16px;margin:10px 0 0;padding:9px 0;border-top:1px solid #29394a;font-size:12px}
          .lm-frame strong{color:#e4edf6}.lm-frame .lm-source{margin-left:auto}
          .lm-scrub{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
          .lm-frame-nav{display:flex;align-items:center;gap:8px;flex:1 1 260px;min-width:0}
          .lm-inspector .lm-frame-nav .lm-btn{padding:4px 8px;font-size:15px}
          .lm-inspector input[type=range]{min-width:0;flex:1;width:100%;margin:0;accent-color:#76baff;cursor:pointer}
          .lm-inspector .lm-wire-key{font-size:11px;color:#b5c6d7;display:flex;align-items:center;gap:11px;flex-wrap:wrap}
          .lm-wire-key i{display:inline-block;vertical-align:middle;margin-right:4px;width:20px;border-top:3px solid var(--wire-plus)}
          .lm-wire-key i.negative{border-color:var(--wire-minus);border-top-style:dashed}
          .lm-diagrams{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:10px 0}
          .lm-diagram{background:#0c1520;border:1px solid #29394a;border-radius:8px;padding:12px;min-width:0}
          .lm-diagram h4{font-size:14px}.lm-diagram .lm-chart-head{gap:6px}
          .lm-diagram .lm-decision{font-size:12px;font-weight:600}
          .lm-diagram.lm-mlp-diagram{grid-column:1/-1}
          .lm-hybrid-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;font-size:12px;margin:12px 0}
          .lm-activation{display:flex;gap:3px;margin-top:6px}.lm-activation i{flex:1;height:16px;border-radius:3px}
          .lm-hybrid .scroll{overflow-x:auto;margin-top:8px}.lm-hybrid .lm-table th{color:#abc0d6}
          @media(max-width:660px){.lm-hybrid-grid{grid-template-columns:1fr;gap:8px}.lm-activation i{height:10px}}
          .lm-mlp-diagram .lm-mlp-legend{display:flex;gap:8px 14px;flex-wrap:wrap;color:#9aaec2;font-size:11px;margin-top:7px}
          .lm-mlp-diagram .lm-mlp-legend b{color:#e4edf6}
          .lm-wires svg{display:block;width:100%;height:auto;overflow:visible}
          .lm-wires text{font-family:inherit;font-size:12px;fill:#dae7f3;font-weight:500}
          .lm-wires .axis{fill:#9aaec2;font-size:11px;font-weight:400}
          .lm-wires .top{fill:#f4f9ff;font-size:14px;font-weight:700}
          .lm-wires path:hover{stroke-opacity:1}
          .lm-inspector .lm-wait{display:grid;min-height:155px;place-items:center;font-size:12px;color:#9aaec2}
          .lm-inspector .lm-footer{font-size:11px;color:#9aaec2;display:flex;justify-content:space-between;gap:8px 16px;flex-wrap:wrap}
          .lm-inspector .lm-result{width:auto;max-width:100%;white-space:normal;text-align:left;font-size:12px;margin-top:9px;padding:6px 0 0;color:#9acaff;background:transparent;border:0;cursor:pointer}
          .lm-inspector .lm-result:hover{text-decoration:underline}.lm-inspector [hidden]{display:none}
          .lm-history .lm-trace-link{font:inherit;color:#89c8ff;border:none;border-bottom:1px dotted #6898c4;border-radius:0;background:transparent;cursor:pointer;width:auto;min-width:0;padding:0}
          @media(max-width:850px){.lm-diagrams{grid-template-columns:minmax(0,1fr)}.lm-frame .lm-source{margin:0}.lm-diagram{padding:10px}}
          @media(max-width:480px){.lm-inspector .lm-btn{font-size:11px;padding:6px 7px}.lm-inspector-tools{gap:5px}.lm-frame{font-size:11px}}
          .lm-compare-heading{margin:16px 0 8px}.lm-compare-heading h3,.lm-comparison h3{margin:0;font-size:15px}
          [data-micro-ref="walletComparison"]{margin-bottom:10px}
          .lm-multi-counts{padding:10px 12px;background:#1e252f;border-left:3px solid #ff9d83;border-radius:4px;margin-top:8px;color:#c4d2e0;font-size:12px;line-height:1.6}
          .lm-multi-counts strong{color:#ff9d83;margin-right:9px}
          .lm-multi-counts div{display:flex;flex-wrap:wrap;gap:3px 18px;margin-top:3px;font-variant-numeric:tabular-nums}
          .lm-multi-counts b{color:#f0f7ff}
          .lm-equity-period{display:flex;gap:3px;flex-wrap:wrap;background:#0b141e;padding:3px;border-radius:8px}
          .lm-equity-period .lm-btn{padding:7px 10px;font-size:12px;color:#afc2d7;background:transparent;border-color:transparent}
          .lm-equity-period .lm-btn[aria-pressed=true]{background:#233e58;border-color:#5484ae;color:#f0f7ff}
          .lm-equity-period .lm-btn:focus-visible{outline:2px solid #86c6ff;outline-offset:2px}
          .lm-equity-ledger .lm-table :is(td,th).lm-plotted{background:#17293b;font-weight:700}
          .lm-equity-ledger .lm-table th.lm-plotted{color:#99d2ff}
          .lm-equity-note{color:#ffbd61;font-size:11px;line-height:1.5}
          .lm-equity-ledger .lm-table{font-variant-numeric:tabular-nums}
          .lm-compare-heading select,.lm-history select{background:#162332;border:1px solid #31445c;color:#e4edf6;border-radius:6px;padding:6px 8px;width:auto;font-size:12px}
          .lm-comparison .lm-columns{margin:8px 0 14px;grid-template-columns:repeat(2,minmax(0,1fr))}
          .lm-comparison .lm-table{font-size:12px;color:#e4edf6}.lm-comparison .lm-table th{color:#a3b9cd}
          .lm-plot{margin:12px 0;min-height:140px}.lm-plot svg{display:block;width:100%}.lm-plot svg text{font-size:11px;fill:#afc2d7}
          .lm-empty-plot{padding:60px 0;text-align:center;font-size:12px;color:#9aaec2}
          .lm-history [hidden]{display:none}.lm-history .lm-intervals{flex-wrap:wrap}.lm-history .scroll{margin-top:8px;max-height:310px;overflow:auto;scrollbar-gutter:stable}
          .lm-history .lm-table th{position:sticky;top:0;background:#172534;z-index:1}
          .lm-history .lm-table tbody tr:hover{background:#172534}.lm-history .lm-table td{padding:8px 6px}
          .lm-history .lm-table small{color:#9aaec2;margin-left:5px;font-size:11px}
          .lm-comparison .lm-scoreboard{margin-top:12px}.lm-scoreboard summary{cursor:pointer;font-size:13px;color:#b8d9ff}
          .lm-scoreboard summary+.lm-replay{margin-top:12px}
          @media(max-width:1000px){.lm-comparison .lm-columns{grid-template-columns:1fr}.lm-class-histogram{min-width:0}}
          @media(max-width:600px){
            .lm-comparison .lm-table,.lm-comparison .lm-table th{font-size:11px}.lm-comparison .lm-table td,.lm-comparison .lm-table th{padding:6px 4px}
            .lm-comparison .lm-table td:first-child,.lm-comparison .lm-table th:first-child{position:sticky;left:0;background:#111923}
            .lm-comparison .lm-table th:first-child{background:#172534;z-index:2}
            .lm-comparison .lm-table td:first-child{white-space:normal;min-width:65px}
            .lm-wallet-values{grid-template-columns:1fr 1fr}.lm-wallet-head small{display:block}.lm-history .lm-btn{font-size:11px;padding:7px}.lm-wallet-head>div+div{font-size:11px}}
          @media(max-width:460px){
            .lm-equity-ledger .lm-table th{white-space:normal}
            .lm-equity-ledger .lm-table td{font-size:10.5px;padding:6px 3px}
            .lm-equity-ledger .lm-table td:first-child{min-width:50px}}
          .lm-scoreboard .lm-card{padding:10px}.lm-chart-legend b{color:#e4edf6;margin-left:4px}
          .lm-scoreboard .lm-safeguard{align-items:center;font-size:12px}
          .lm-replay .lm-card,.lm-account-grid .lm-card{min-width:0;overflow-wrap:anywhere}
          .lm-replay .lm-card strong,.lm-account-grid .lm-card strong{font-size:16px}
          @media(max-width:1150px){.lm-model-banner,.lm-account-grid,.lm-replay{grid-template-columns:repeat(2,minmax(0,1fr))}.lm-model-banner .lm-model-primary{grid-column:auto}}
          @media(max-width:600px){.lighterMicroTerminal{padding:10px}.lm-grid,.lm-ladders{grid-template-columns:1fr}.lm-model-banner strong{font-size:17px}.lm-panel{padding:10px}.lm-model-banner>div{padding:9px}.lm-model-banner small{font-size:11px}.lm-account-grid,.lm-paper-stats{grid-template-columns:repeat(2,1fr)}.lm-control-row{grid-template-columns:1fr 70px}.lm-control-row .lm-threshold{grid-column:1/-1}.lm-chart-host{height:290px}}
        </style>
        <section class="lighterMicroTerminal" data-micro-ref="terminal" aria-label="Real-time Lighter paper learning terminal">
          <header class="lm-head">
            <div>
              <div class="lm-kicker">LIGHTER  /  ORDER-FLOW LAB</div>
              <h2>BTC prediction &amp; paper trading</h2>
              <p class="lm-sub">BTC / USDC · live book and trades · paper only</p>
              <div class="lm-source" data-micro-ref="marketSource">MARKET · source unavailable · time unavailable</div>
            </div>
            <div class="lm-actions">
              <span class="lm-pill" data-micro-ref="accessBadge">READ-ONLY</span>
              <button class="lm-btn" type="button" data-micro-ref="rerunButton">Rerun paper replay</button>
              <button class="lm-btn" type="button" data-micro-ref="refreshButton">Refresh</button>
            </div>
          </header>
          <div class="lm-error" data-micro-ref="error" role="status" aria-live="polite"></div>
          <div class="lm-readiness" aria-label="Usability timing">
            <span>Account usable: <strong data-micro-ref="accountReadyTime">waiting</strong></span>
            <span>Chart price + MA7 + MA24 usable: <strong data-micro-ref="chartReadyTime">waiting</strong></span>
          </div>

          <div class="lm-model-banner" aria-label="Real-time paper model status">
            <div class="lm-model-primary">
              <span class="lm-eyebrow">Collector · last 5 minutes</span>
              <strong data-micro-ref="modelHeadline">WAITING</strong>
              <small data-micro-ref="modelHeadlineHelp">Waiting for a validated book</small>
            </div>
            <div>
              <span class="lm-eyebrow">Label coverage · last 5 minutes</span>
              <strong data-micro-ref="recentCoverage">—</strong>
              <progress max="100" value="0" aria-label="Recent label coverage" data-micro-ref="coverageBar" hidden></progress>
              <small data-micro-ref="recentCounts">Waiting for outcomes</small>
            </div>
            <div>
              <span class="lm-eyebrow"><span data-micro-ref="modelHorizon">5s</span> forecast · paper only</span>
              <strong data-micro-ref="modelDirection">—</strong>
              <small data-micro-ref="onlineAction">Waiting for a forecast</small>
            </div>
            <div>
              <span class="lm-eyebrow">Latest book used</span>
              <strong data-micro-ref="modelObservationAge">—</strong>
              <small data-micro-ref="modelObservation">Source time unavailable</small>
            </div>
          </div>

          <div class="lm-columns">
            <section class="lm-panel" aria-label="BTC price chart">
              <div class="lm-chart-head"><h3>BTC price · Lighter candles</h3><div class="lm-intervals" role="group" aria-label="BTC candle interval">
                <button class="lm-btn lm-interval" type="button" data-micro-interval="1m" aria-pressed="false">1m</button>
                <button class="lm-btn lm-interval" type="button" data-micro-interval="5m" aria-pressed="false">5m</button>
                <button class="lm-btn lm-interval" type="button" data-micro-interval="15m" aria-pressed="false">15m</button>
              </div></div>
              <div id="lighterMicro_chartHost" class="lm-chart-host" data-micro-ref="chartHost" aria-label="BTC price with MA7 and MA24 and replay entry-signal markers"></div>
              <div class="lm-chart-legend"><span><i style="background:#e4edf6"></i>BTC price <b data-micro-ref="chartPrice"></b></span><span><i style="background:#42d6ac"></i>MA7 <b data-micro-ref="chartMA7"></b></span><span><i style="background:#ffbd61"></i>MA24 <b data-micro-ref="chartMA24"></b></span></div>
              <div class="lm-source" data-micro-ref="chartSource">CHART · source unavailable · time unavailable</div>
              <div class="lm-error" data-micro-ref="chartError"></div>
            </section>
            <section class="lm-panel" aria-label="Independent model wallets">
              <div class="lm-chart-head"><h3>Paper wallets</h3><span class="lm-badge waiting" data-micro-ref="walletState">WAITING</span></div>
              <div data-micro-ref="wallets" class="lm-wallets"></div>
              <div class="lm-source" data-micro-ref="walletSource">Waiting for the first comparison book</div>
              <details><summary class="lm-source" style="cursor:pointer">How the wallets work</summary>
                <div class="lm-source" data-micro-ref="walletTerms"></div>
              </details>
            </section>
          </div>

          <section class="lm-panel lm-inspector" data-micro-ref="inspector" aria-label="Live model comparison">
            <div class="lm-chart-head">
              <div class="lm-inspector-title"><h3>Inside the models</h3><span class="lm-badge waiting" data-micro-ref="traceState">WAITING</span></div>
              <div class="lm-inspector-tools">
                <div class="lm-intervals" role="group" aria-label="Connection display">
                  <button type="button" class="lm-btn lm-interval" data-micro-ref="traceEffects" aria-pressed="true">Contributions</button>
                  <button type="button" class="lm-btn lm-interval" data-micro-ref="traceWeights" aria-pressed="false">Raw weights</button>
                </div>
                <button type="button" class="lm-btn" data-micro-ref="tracePause" disabled>Pause view</button>
              </div>
            </div>
            <div class="lm-frame">
              <strong data-micro-ref="traceBook">Waiting for a matched forecast</strong>
              <span data-micro-ref="traceOutcome"></span>
              <span class="lm-source" data-micro-ref="traceSource">Lighter BTC · book + tape</span>
            </div>
            <div class="lm-scrub">
              <div class="lm-frame-nav">
                <button type="button" class="lm-btn" data-micro-ref="tracePrev" aria-label="Previous model forecast" disabled>←</button>
                <input type="range" data-micro-ref="traceTime" min="0" max="0" value="0" step="1" aria-label="Matched forecast timeline" disabled>
                <button type="button" class="lm-btn" data-micro-ref="traceNext" aria-label="Next model forecast" disabled>→</button>
                <span class="lm-source" data-micro-ref="traceCount">—</span>
              </div>
              <div class="lm-wire-key"><span><i></i>Positive</span><span><i class="negative"></i>Negative</span><span>Width · magnitude</span></div>
            </div>
            <div class="lm-diagrams">
              <section class="lm-diagram" aria-label="Adaptive model">
                <div class="lm-chart-head"><h4 style="color:${PAPER_MODELS.adaptive.color}">Adaptive</h4><div class="lm-decision" data-micro-ref="traceAdaptiveAction"></div></div>
                <div class="lm-source" data-micro-ref="traceTraining">Online learning</div>
                <div class="lm-wires" data-micro-ref="traceAdaptive"></div>
              </section>
              <section class="lm-diagram" aria-label="Frozen model">
                <div class="lm-chart-head"><h4 style="color:${PAPER_MODELS.anchor.color}">Frozen at launch</h4><div class="lm-decision" data-micro-ref="traceFrozenAction"></div></div>
                <div class="lm-source" data-micro-ref="traceLaunch">Fixed weights</div>
                <div class="lm-wires" data-micro-ref="traceFrozen"></div>
              </section>
              <section class="lm-diagram lm-mlp-diagram" aria-label="Sequence MLP paper model">
                <div class="lm-chart-head"><h4 style="color:${PAPER_MODELS.sequence_mlp.color}">Sequence MLP · paper</h4><div class="lm-decision" data-micro-ref="traceMlpAction"></div></div>
                <div class="lm-source" data-micro-ref="traceMlpSource">Causal architecture schematic · waiting for model status</div>
                <div class="lm-wires" data-micro-ref="traceMlp"></div>
                <div class="lm-mlp-legend"><span><b>Inputs from left</b> · depth, microprice, flow, spread, mid move, top size</span><span><b>Dots</b> · brighter means more activation</span><span><b>Lines</b> · strongest input per unit and all nonzero output links</span></div>
              </section>
              <section class="lm-diagram lm-mlp-diagram lm-hybrid" aria-label="Hybrid forecast">
                <div class="lm-chart-head"><h4 style="color:${PAPER_MODELS.hybrid.color}">CNN + GRU + TCN · paper</h4><div class="lm-decision" data-micro-ref="traceHybridAction"></div></div>
                <div class="lm-source" data-micro-ref="traceHybridSource">Waiting for the first eight books</div>
                <div data-micro-ref="traceHybrid"></div>
              </section>
            </div>
            <div class="lm-footer"><span data-micro-ref="traceExplanation"></span><span data-micro-ref="traceUniform"></span></div>
            <button class="lm-result" type="button" data-micro-ref="traceResult" hidden></button>
          </section>
          <section class="lm-comparison" aria-label="Model comparison">
            <div class="lm-compare-heading">
              <div><h3>Model comparison</h3><div class="lm-source" data-micro-ref="comparisonSummary"></div></div>
              <select data-micro-ref="modelFilter" aria-label="Models in charts and history">
                <option value="all">All models</option>
                <option value="hybrids">Both hybrid wallets</option>
                ${MODEL_IDS.map(id => `<option value="${id}">${PAPER_MODELS[id].label}</option>`).join("")}
              </select>
            </div>
            <section class="lm-panel" aria-label="Matched wallet results" data-micro-ref="walletComparison" hidden></section>
            <section class="lm-panel" aria-label="Matched model results">
              <div class="scroll" data-micro-ref="matchedResults"></div>
              <div class="lm-source" data-micro-ref="matchedNote"></div>
              <div data-micro-ref="hybridProgress"></div>
            </section>
            <div class="lm-columns">
              <section class="lm-panel">
                <div class="lm-chart-head">
                  <h3>Equity curves</h3>
                  <div class="lm-equity-period" role="group" aria-label="Equity period">
                    <button class="lm-btn" type="button" data-micro-ref="equityLifetime" aria-pressed="false">Lifetime</button>
                    <button class="lm-btn" type="button" data-micro-ref="equityMatched" aria-pressed="false">Matched period</button>
                  </div>
                </div>
                <div class="lm-source" data-micro-ref="equitySummary"></div>
                <div class="lm-equity-note" data-micro-ref="equityWarning"></div>
                <div class="lm-plot" data-micro-ref="equityPlot"></div>
                <div class="scroll lm-equity-ledger" data-micro-ref="equityTable"></div>
                <div class="lm-source" data-micro-ref="equityAsOf"></div>
              </section>
              <section class="lm-panel">
                <div class="lm-chart-head"><h3>Learning progress</h3><strong class="lm-badge waiting" data-micro-ref="onlineLearningState">WAITING</strong></div><div class="lm-source" data-micro-ref="progressSummary"></div>
                <div class="lm-plot" data-micro-ref="accuracyPlot"></div>
                <h4>Hit / miss histogram</h4>
                <div class="lm-source">Scored forecasts only · pending and missed labels excluded</div>
                <div class="lm-plot" data-micro-ref="hitMissPlot"></div>
                <h4>Price-move hit / miss buckets</h4>
                <div class="lm-source" data-micro-ref="classHistogramNote">Waiting for realized price moves in basis points</div>
                <div class="lm-plot" data-micro-ref="classHistograms"></div>
                <div class="scroll" data-micro-ref="progressTable"></div>
                <div class="lm-source" data-micro-ref="progressNote"></div>
              </section>
            </div>
            <section class="lm-panel lm-history" aria-label="Forecast and trade history">
              <div class="lm-chart-head">
                <div class="lm-intervals" role="group" aria-label="History type">
                  <button type="button" class="lm-btn lm-interval" data-micro-ref="predictions" aria-pressed="true">Predictions</button>
                  <button type="button" class="lm-btn lm-interval" data-micro-ref="trades" aria-pressed="false">Paper trades</button>
                  <button type="button" class="lm-btn lm-interval" data-micro-ref="prints" aria-pressed="false">Market tape</button>
                </div>
                <div class="lm-actions">
                  <select data-micro-ref="outcomeFilter" aria-label="Prediction history outcomes">
                    <option value="scored">Scored forecasts</option>
                    <option value="all">All forecasts</option>
                    <option value="signals">Signals only</option>
                    <option value="pending">Pending only</option>
                    <option value="missed">Missed only</option>
                  </select>
                  <button type="button" class="lm-btn" data-micro-ref="holdHistory" aria-pressed="false">Pause history</button>
                </div>
              </div>
              <div class="lm-source"><b data-micro-ref="historyHealth"></b><span data-micro-ref="historySource"></span></div>
              <div class="scroll" data-micro-ref="historyRows" tabindex="0"></div>
            </section>
            <details class="lm-panel lm-scoreboard" aria-label="Online quote overturn model">
              <summary>Lifetime prediction scores · includes forecasts before the wallets started</summary>
            <div class="lm-replay">
              <div class="lm-card"><span>Adaptive accuracy</span><strong data-micro-ref="onlineAdaptiveAccuracy">—</strong><small data-micro-ref="onlineAccuracyDelta"></small></div>
              <div class="lm-card"><span>Sequence MLP · lifetime</span><strong data-micro-ref="onlineMlpAccuracy">—</strong><small data-micro-ref="onlineMlpDelta"></small></div>
              <div class="lm-card"><span>Majority baseline</span><strong data-micro-ref="onlineMajority">—</strong><small data-micro-ref="onlineMajorityHelp"></small></div>
              <div class="lm-card"><span>Scored</span><strong data-micro-ref="onlineLabels">—</strong><small data-micro-ref="onlineRecorded"></small></div>
              <div class="lm-card"><span>Missed</span><strong data-micro-ref="onlineLate">—</strong><small data-micro-ref="onlineLifetimeCoverage"></small></div>
            </div>
            <div class="lm-safeguard" aria-label="Online learning status">
              <small data-micro-ref="onlineLearningStateHelp">Waiting for the first outcome</small>
            </div>
            <div class="scroll" style="margin-top:10px">
              <table class="lm-table" aria-label="Frozen versus adaptive learning results">
                <thead><tr><th>Model</th><th>Samples</th><th>Accuracy</th><th>Brier ↓</th><th>Score</th><th>Actions</th><th>Win rate</th></tr></thead>
                <tbody data-micro-ref="onlineLearningRows"><tr><td colspan="7" class="lm-unavailable">Learning results unavailable</td></tr></tbody>
              </table>
            </div>
            <div class="lm-live-note">The 5s outcome uses the first valid executable book at least 350ms after the forecast: long labels enter at the delayed ask and exit at the future bid; short labels enter at the delayed bid and exit at the future ask. Forecasts without a fresh delayed-entry quote are missed, not backfilled. Pending forecasts are excluded from coverage. Scores sum overlapping actions after crossing the spread. These counts include pre-wallet signals and can exceed paper fills. The strategy replay has its own account.</div>
            <div class="lm-source" data-micro-ref="onlineSource">MODEL · source unavailable · time unavailable</div>
            <details><summary class="lm-source" style="cursor:pointer">Model inputs and costs</summary><div class="lm-source" data-micro-ref="onlineFeatureSource">MODEL FEATURES · unavailable</div></details>
            </details>
          </section>
          <div class="lm-grid" aria-label="Microstructure metrics">
            <div class="lm-card"><span>Spread</span><strong data-micro-ref="spread">UNAVAILABLE</strong><small data-micro-ref="spreadSource">source unavailable</small></div>
            <div class="lm-card"><span data-micro-ref="imbalanceLabel">Top-N depth imbalance</span><strong data-micro-ref="imbalance">UNAVAILABLE</strong><small data-micro-ref="imbalanceSource">source unavailable</small></div>
            <div class="lm-card"><span>Microprice</span><strong data-micro-ref="microprice">UNAVAILABLE</strong><small data-micro-ref="micropriceSource">source unavailable</small></div>
            <div class="lm-card"><span>Trade flow</span><strong data-micro-ref="tradeFlow">UNAVAILABLE</strong><small data-micro-ref="tradeFlowSource">source unavailable</small></div>
            <div class="lm-card"><span>Momentum</span><strong data-micro-ref="momentum">UNAVAILABLE</strong><small data-micro-ref="momentumSource">source unavailable</small></div>
          </div>

          <div class="lm-columns">
            <section class="lm-panel" aria-label="Read-only Lighter BTC account">
              <h3>Read-only Lighter BTC account</h3>
              <div class="lm-account-grid">
                <div class="lm-card"><span>Equity / collateral</span><strong data-micro-ref="accountCollateral">UNAVAILABLE</strong></div>
                <div class="lm-card"><span>Available margin</span><strong data-micro-ref="accountAvailable">UNAVAILABLE</strong></div>
                <div class="lm-card"><span>BTC positions</span><strong data-micro-ref="accountPositionCount">UNAVAILABLE</strong></div>
                <div class="lm-card"><span>Applicable unrealized P&amp;L</span><strong data-micro-ref="accountUnrealized">UNAVAILABLE</strong></div>
              </div>
              <table class="lm-table"><thead><tr><th>Side</th><th>Size BTC</th><th>Entry</th><th>Mark</th><th>Unrealized P&amp;L</th></tr></thead>
                <tbody data-micro-ref="accountPositions"><tr><td colspan="5" class="lm-unavailable">UNAVAILABLE</td></tr></tbody>
              </table>
              <div class="lm-source" data-micro-ref="accountSource">ACCOUNT · source unavailable · time unavailable</div>
              <div class="lm-error" data-micro-ref="accountError"></div>
            </section>

            <section class="lm-panel" aria-label="Order book ladder">
              <h3>Bid / ask ladder</h3>
              <div class="lm-ladders">
                <div><h4>Asks</h4><table class="lm-table"><thead><tr><th>Level</th><th>Price</th><th>Size</th><th>Cumulative</th></tr></thead><tbody data-micro-ref="asks"><tr><td colspan="4" class="lm-unavailable">UNAVAILABLE</td></tr></tbody></table></div>
                <div><h4>Bids</h4><table class="lm-table"><thead><tr><th>Level</th><th>Price</th><th>Size</th><th>Cumulative</th></tr></thead><tbody data-micro-ref="bids"><tr><td colspan="4" class="lm-unavailable">UNAVAILABLE</td></tr></tbody></table></div>
              </div>
            </section>

          </div>
            <section class="lm-panel" style="margin-top:14px" aria-label="Replay summary">
              <h3>Paper replay · signals are not fills</h3>
              <div class="lm-replay">
                <div class="lm-card"><span>Entry signals</span><strong data-micro-ref="entrySignals">UNAVAILABLE</strong></div>
                <div class="lm-card"><span>Exit signals</span><strong data-micro-ref="exitSignals">UNAVAILABLE</strong></div>
                <div class="lm-card"><span>Simulated fills</span><strong data-micro-ref="fills">UNAVAILABLE</strong></div>
                <div class="lm-card"><span>Completed trades</span><strong data-micro-ref="trades">UNAVAILABLE</strong></div>
              </div>
              <div class="lm-source" data-micro-ref="replaySource">PAPER · source unavailable · time unavailable</div>
            </section>
          <section class="lm-panel" style="margin-top:14px" aria-label="Lighter paper account summary">
            <div class="lm-chart-head"><h3>Strategy replay · simulated account</h3><span class="lm-pill">PAPER ONLY</span></div>
            <div class="lm-grid lm-paper-stats">
              <div class="lm-card"><span>Starting equity</span><strong data-micro-ref="paperInitial">UNAVAILABLE</strong></div>
              <div class="lm-card"><span>Current equity</span><strong data-micro-ref="paperEquity">UNAVAILABLE</strong></div>
              <div class="lm-card"><span>Net P&amp;L</span><strong data-micro-ref="paperNet">UNAVAILABLE</strong></div>
              <div class="lm-card"><span>Open P&amp;L</span><strong data-micro-ref="paperOpenPnl">UNAVAILABLE</strong></div>
              <div class="lm-card"><span>Realized P&amp;L</span><strong data-micro-ref="paperRealized">UNAVAILABLE</strong></div>
              <div class="lm-card"><span>Fees</span><strong data-micro-ref="paperFees">UNAVAILABLE</strong></div>
              <div class="lm-card"><span>Win rate</span><strong data-micro-ref="paperWinRate">UNAVAILABLE</strong></div>
              <div class="lm-card"><span>Open positions</span><strong data-micro-ref="paperOpenPositions">UNAVAILABLE</strong></div>
            </div>
            <div class="lm-ledger">
              <div><h4>Paper positions</h4><div class="scroll"><table class="lm-table"><thead><tr><th>Side</th><th>Qty BTC</th><th>Entry</th><th>Mark</th><th>Unrealized</th></tr></thead><tbody data-micro-ref="paperPositionsRows"><tr><td colspan="5" class="lm-unavailable">UNAVAILABLE</td></tr></tbody></table></div></div>
              <div><h4>Simulated fills &amp; closed trades</h4><div class="scroll"><table class="lm-table"><thead><tr><th>Time · KST</th><th>Event</th><th>Side</th><th>Price</th><th>P&amp;L</th></tr></thead><tbody data-micro-ref="paperLedgerRows"><tr><td colspan="5" class="lm-unavailable">UNAVAILABLE</td></tr></tbody></table></div></div>
            </div>
            <div class="lm-source" data-micro-ref="paperAccountSource">PAPER ACCOUNT · source unavailable · time unavailable</div>
          </section>

          <section class="lm-panel" style="margin-top:12px" aria-label="Strategy condition status">
            <h3>Strategy conditions</h3>
            <h4>Mandatory derived prerequisite · fixed, cannot be disabled</h4>
            <div class="lm-mandatory-note">Direction is a prerequisite produced by the fixed edge model, not an optional strategy switch.</div>
            <table class="lm-table lm-condition">
              <thead><tr><th>Prerequisite</th><th>PAPER</th><th>LIVE</th><th>Requirement</th></tr></thead>
              <tbody data-micro-ref="mandatoryPrerequisites"><tr><td colspan="4" class="lm-unavailable">Directional prerequisite unavailable</td></tr></tbody>
            </table>
            <h4>Optional entry and exit conditions · authenticated evaluator settings</h4>
            <table class="lm-table lm-condition">
              <thead><tr><th>Condition</th><th>PAPER</th><th>LIVE</th><th>Measured / threshold</th></tr></thead>
              <tbody data-micro-ref="conditions"><tr><td colspan="4" class="lm-unavailable">No backend condition verdicts available</td></tr></tbody>
            </table>
            <div class="lm-source" data-micro-ref="paperConditionSource">PAPER · source unavailable · time unavailable</div>
            <div class="lm-source" data-micro-ref="liveConditionSource">LIVE · source unavailable · time unavailable</div>
          </section>

          <section class="lm-panel" style="margin-top:12px" aria-label="Fixed model and paper assumptions">
            <h3>Fixed model &amp; paper assumptions · read-only</h3>
            <div class="lm-live-note">These values are active runtime/model assumptions, not controls. They cannot be changed from this tab.</div>
            <div data-micro-ref="fixedAssumptions"><div class="lm-unavailable">Fixed assumptions unavailable</div></div>
            <div class="lm-source" data-micro-ref="fixedAssumptionSource">FIXED ASSUMPTIONS · source unavailable</div>
          </section>

          <div class="lm-columns">
            <section class="lm-panel" aria-label="Execution safeguards">
              <h3>Execution safeguards · not optional strategy conditions</h3>
              <div data-micro-ref="safeguards"><div class="lm-unavailable">UNAVAILABLE</div></div>
              <div class="lm-source" data-micro-ref="safeguardSource">LIVE SAFEGUARDS · source unavailable · time unavailable</div>
            </section>

            <section class="lm-panel" aria-label="Authenticated evaluator configuration">
              <h3>Authenticated evaluator configuration</h3>
              <div class="lm-live-note">Read-only by default. Hybrid confidence applies to both forward paper wallets only. Strategy replay excludes both hybrid policies. Live execution remains locked unless the backend explicitly reports an implemented order submitter; this module has no order route.</div>
              <div class="lm-safeguard" aria-label="Live execution status">
                <div><strong>Live execution</strong><small data-micro-ref="executionLockHelp">Shadow/paper only · no live order submitter or arm route</small></div>
                <span class="lm-badge blocked" data-micro-ref="executionLockStatus">LOCKED</span>
              </div>
              <div data-micro-ref="liveControls"><div class="lm-unavailable">Authenticated configuration unavailable</div></div>
              <div class="lm-live-footer">
                <label><input type="checkbox" data-micro-ref="unlockLive"> Unlock evaluator setting edits</label>
                <button class="lm-btn lm-btn-primary" type="button" data-micro-ref="saveLive" disabled>Save evaluator settings</button>
              </div>
              <div class="lm-live-message" data-micro-ref="liveMessage">READ-ONLY · authenticate and unlock to edit</div>
            </section>
          </div>
        </section>`;
    }

    mount() {
      if (this.mounted) return this;
      this.host.innerHTML = this.markup();
      this.host.dataset.lighterMicroMounted = "true";
      if (this.host.classList?.add) this.host.classList.add("lighter-micro-tab-host");
      this.refs = {};
      this.host.querySelectorAll?.("[data-micro-ref]").forEach((element) => {
        this.refs[element.getAttribute("data-micro-ref")] = element;
      });
      this.inspector = new ForecastInspector(this);
      this.historyView = "predictions";
      this.heldHistory = null;
      this.refs.modelFilter.addEventListener("change", () => this.renderComparison());
      for (const [period, button] of [["matched", this.refs.equityMatched], ["lifetime", this.refs.equityLifetime]]) {
        button.addEventListener("click", () => {
          this.equityPeriod = period;
          storageSet(this.storage, EQUITY_PERIOD_KEY, period);
          this.renderEquity();
        });
      }
      this.renderEquity();
      this.refs.outcomeFilter.addEventListener("change", () => {
        this.refs.historyRows.scrollTop = 0;
        this.renderHistory();
      });
      for (const view of ["predictions", "trades", "prints"]) {
        this.refs[view].addEventListener("click", () => {
          this.historyView = view;
          this.refs.historyRows.scrollTop = 0;
          this.refs.historyRows.scrollLeft = 0;
          this.renderHistory();
        });
      }
      this.refs.holdHistory.addEventListener("click", () => {
        this.heldHistory = this.heldHistory ? null : this.status;
        this.inspector.historyFrames = this.heldHistory ? this.inspector.rows : null;
        this.renderHistory();
      });
      this.refs.refreshButton?.addEventListener("click", () => {
        this.beginReadinessCycle({includeReplay: false});
        this.refresh({includeReplay: false, includeAccount: true, includeChart: true, includeMarket: true});
      });
      this.refs.rerunButton?.addEventListener("click", () => {
        this.rerunReplay();
      });
      this.host.querySelectorAll?.("[data-micro-interval]").forEach((button) => {
        button.addEventListener("click", () => this.setChartInterval(button.getAttribute("data-micro-interval")));
      });
      this.refs.unlockLive?.addEventListener("change", () => {
        this.liveUnlocked = this.refs.unlockLive.checked === true;
        this.syncLiveControlAccess();
      });
      this.refs.liveControls?.addEventListener("change", () => { this.draftDirty = true; });
      this.refs.saveLive?.addEventListener("click", () => this.saveLiveConfig().catch((error) => {
        this.errors.config = error?.message || String(error);
        this.renderErrors();
        this.syncLiveControlAccess();
      }));
      this.mounted = true;
      this.renderIntervalButtons();
      this.ensureChart();
      this.renderAll();
      return this;
    }

    beginReadinessCycle(options = {}) {
      const startedAt = finiteNumber(this.elapsedNow()) ?? Date.now();
      this.readiness = {
        cycle: this.readiness.cycle + 1,
        startedAt,
        accountMs: null,
        chartMs: null,
      };
      this.markCriticalDataLoading({includeReplay: options.includeReplay === true});
      this.renderReadiness();
      return this.readiness.cycle;
    }

    markCriticalDataLoading(options = {}) {
      this.accountLoading = true;
      this.chartLoading = true;
      this.snapshotLoading = true;
      this.statusLoading = true;
      this.errors.account = null;
      this.setChartError(null);
      this.errors.snapshot = null;
      this.errors.status = null;
      if (this.account) this.account = {...this.account, account_stale: true, refresh_pending: true};
      if (this.chartPayload) this.chartPayload = {...this.chartPayload, stale: true, refresh_pending: true};
      if (this.snapshot) this.snapshot = {...this.snapshot, stale: true, refresh_pending: true};
      if (this.status) this.status = {...this.status, stale: true, refresh_pending: true};
      if (options.includeReplay) {
        this.replayLoading = true;
        this.errors.replay = null;
      }
      this.chartRequest += 1;
      this.chartRendered = false;
      this.renderAll();
    }

    quoteFreshnessLimitMs() {
      const configured = finiteNumber(
        this.status?.config?.raw?.runtime?.max_quote_age_ms
        ?? this.status?.max_quote_age_ms
        ?? this.snapshot?.max_quote_age_ms,
      );
      return configured === null || configured < 0 ? DEFAULT_QUOTE_FRESHNESS_MS : configured;
    }

    snapshotIsStale() {
      return Boolean(
        this.snapshotLoading
        || this.errors.snapshot
        || payloadStaleByAge(this.snapshot, this.wallNow(), this.quoteFreshnessLimitMs()),
      );
    }

    statusIsStale() {
      const nested = this.status?.live || this.status?.last_evaluation || null;
      const payload = sourceTimestampMilliseconds(nested) === null ? this.status : nested;
      return Boolean(
        this.statusLoading
        || this.errors.status
        || this.status?.stale === true
        || payloadStaleByAge(payload, this.wallNow(), this.quoteFreshnessLimitMs()),
      );
    }

    configEnvelopeIsStale() {
      // Live verdict freshness and authenticated config-envelope freshness are
      // separate clocks. A transient quote/status request failure must fail the
      // verdicts closed without invalidating a recently authenticated editor.
      if (!this.status) return true;
      const receivedAt = finiteNumber(this.statusReceivedAtMs);
      const sourceTimestamp = receivedAt ?? timestampMilliseconds(
        this.status.server_time_ms ?? this.status.timestamp_ms,
      );
      const now = finiteNumber(this.wallNow());
      if (sourceTimestamp === null || now === null) return true;
      if (sourceTimestamp > now + FUTURE_TIMESTAMP_TOLERANCE_MS) return true;
      const freshnessLimit = Math.max(CONFIG_STATUS_FRESHNESS_MS, this.pollIntervalMs * 2);
      return Math.max(0, now - sourceTimestamp) > freshnessLimit;
    }

    completedReplayAvailable(payload = this.replay) {
      const evidence = payload?.paper
        || (Array.isArray(payload?.evaluations) ? payload.evaluations.at(-1) : null)
        || payload;
      const recognizedShape = Boolean(
        payload?.paper
        || Array.isArray(payload?.evaluations)
        || Array.isArray(payload?.entry_signals)
        || Array.isArray(payload?.exit_signals)
        || Array.isArray(payload?.fills)
        || Array.isArray(payload?.paper_fills)
        || payload?.summary
      );
      return Boolean(
        payload
        && !(payload === this.replay && this.replayInvalidatedByConfig)
        && recognizedShape
        && payload.success !== false
        && payload.stale !== true
        && evidence
        && evidence.stale !== true
      );
    }

    replayIsStale() {
      return !this.completedReplayAvailable();
    }

    accountIsStale() {
      return Boolean(
        this.accountLoading
        || this.errors.account
        || accountPayloadStale(this.account, this.wallNow(), ACCOUNT_FRESHNESS_MS),
      );
    }

    chartIsStale() {
      const responseInterval = validChartInterval(this.chartPayload?.interval);
      return Boolean(
        this.chartLoading
        || this.errors.chart
        || this.chartDataInterval !== this.interval
        || (responseInterval && responseInterval !== this.interval)
        || chartPayloadStale(this.chartPayload, this.bars, this.interval, this.wallNow()),
      );
    }

    elapsedReadinessMs() {
      if (this.readiness.startedAt === null) return null;
      const now = finiteNumber(this.elapsedNow()) ?? Date.now();
      return Math.max(0, Math.round(now - this.readiness.startedAt));
    }

    recordAccountReady() {
      if (this.readiness.accountMs !== null || !accountPayloadUsable(this.account) || this.accountIsStale()) return false;
      this.readiness.accountMs = this.elapsedReadinessMs();
      this.renderReadiness();
      return true;
    }

    recordChartReady() {
      const usable = this.chartRendered
        && !this.chartIsStale()
        && this.bars.length > 0
        && this.ma7.length > 0
        && this.ma24.length > 0;
      if (this.readiness.chartMs !== null || !usable) return false;
      this.readiness.chartMs = this.elapsedReadinessMs();
      this.renderReadiness();
      return true;
    }

    renderReadiness() {
      const account = this.readiness.accountMs;
      const chart = this.readiness.chartMs;
      this.setText("accountReadyTime", account === null ? "waiting / unavailable" : `${account} ms`);
      this.setText("chartReadyTime", chart === null ? "waiting / unavailable" : `${chart} ms`);
      if (this.refs.accountReadyTime?.dataset) this.refs.accountReadyTime.dataset.elapsedMs = account === null ? "" : String(account);
      if (this.refs.chartReadyTime?.dataset) this.refs.chartReadyTime.dataset.elapsedMs = chart === null ? "" : String(chart);
    }

    renderIntervalButtons() {
      this.host.querySelectorAll?.("[data-micro-interval]").forEach((button) => {
        const selected = button.getAttribute("data-micro-interval") === this.interval;
        button.setAttribute("aria-pressed", selected ? "true" : "false");
        button.classList?.toggle("active", selected);
      });
    }

    captureChartRange() {
      const range = this.chart?.timeScale?.().getVisibleLogicalRange?.();
      if (range && finiteNumber(range.from) !== null && finiteNumber(range.to) !== null) {
        this.chartRanges[this.interval] = {from: Number(range.from), to: Number(range.to)};
      }
    }

    resizeChart() {
      const host = this.refs.chartHost;
      if (!host || !this.chart) return;
      const width = Math.max(0, Number(host.clientWidth || host.parentElement?.clientWidth || 0));
      const height = Math.max(260, Number(host.clientHeight || 340));
      if (width > 0) this.chart.applyOptions?.({width, height});
    }

    ensureChart() {
      if (this.chart && this.priceSeries && this.ma7Series && this.ma24Series) return true;
      const host = this.refs.chartHost;
      const library = this.chartLibrary || root.LightweightCharts;
      if (!host || !library?.createChart) {
        this.setChartError("LightweightCharts renderer unavailable");
        return false;
      }
      try {
        const width = Math.max(320, Number(host.clientWidth || host.parentElement?.clientWidth || 720));
        const height = Math.max(260, Number(host.clientHeight || 340));
        this.chart = library.createChart(host, {
          width,
          height,
          layout: {background: {color: "#111923"}, textColor: "#9aaec2"},
          grid: {vertLines: {color: "#253242"}, horzLines: {color: "#253242"}},
          rightPriceScale: {borderColor: "#31445c"},
          timeScale: {borderColor: "#31445c", timeVisible: true, secondsVisible: false,
            tickMarkFormatter: (time) => new Date(Number(time) * 1000).toLocaleTimeString("en-GB",
              {timeZone: KST_TIME_ZONE, hour: "2-digit", minute: "2-digit"})},
          localization: {timeFormatter: (time) => formatKstDateTime(Number(time) * 1000)},
        });
        const addLine = (options) => {
          if (typeof this.chart.addLineSeries === "function") return this.chart.addLineSeries(options);
          if (typeof this.chart.addSeries === "function" && library.LineSeries) return this.chart.addSeries(library.LineSeries, options);
          return null;
        };
        this.priceSeries = addLine({color: "#e4edf6", lineWidth: 2, title: "BTC"});
        this.ma7Series = addLine({color: "#42d6ac", lineWidth: 2, title: "MA7"});
        this.ma24Series = addLine({color: "#ffbd61", lineWidth: 2, title: "MA24"});
        if (!this.priceSeries || !this.ma7Series || !this.ma24Series) throw new Error("Line-series API unavailable");
        this.chart.timeScale?.().subscribeVisibleLogicalRangeChange?.((range) => {
          if (!range || finiteNumber(range.from) === null || finiteNumber(range.to) === null) return;
          this.chartRanges[this.chartDataInterval || this.interval] = {from: Number(range.from), to: Number(range.to)};
        });
        const ResizeObserverImpl = this.options.ResizeObserver || root.ResizeObserver;
        if (ResizeObserverImpl) {
          this.resizeObserver = new ResizeObserverImpl(() => {
            this.resizeChart();
            if (this.active) this.renderPaperPlots();
          });
          this.resizeObserver.observe?.(host);
          this.resizeObserver.observe?.(this.refs.equityPlot);
        }
        this.setChartError(null);
        return true;
      } catch (error) {
        this.setChartError(`Chart renderer unavailable: ${error?.message || error}`);
        this.chart = null;
        this.priceSeries = null;
        this.ma7Series = null;
        this.ma24Series = null;
        return false;
      }
    }

    applyEntryMarkers(markers) {
      const next = Array.isArray(markers) ? markers : [];
      this.entryMarkers = next;
      if (!this.priceSeries) return false;
      if (typeof this.priceSeries.setMarkers === "function") {
        this.priceSeries.setMarkers(next);
        return true;
      }
      const library = this.chartLibrary || root.LightweightCharts;
      if (this.entryMarkerPrimitive?.setMarkers) {
        this.entryMarkerPrimitive.setMarkers(next);
        return true;
      }
      if (typeof library?.createSeriesMarkers === "function") {
        this.entryMarkerPrimitive = library.createSeriesMarkers(this.priceSeries, next);
        return true;
      }
      return false;
    }

    renderEntrySignalMarkers() {
      const replayAvailable = !this.replayIsStale();
      const replayMarkers = replayAvailable
        ? replayEntrySignalMarkers(this.replay, this.bars, this.interval)
        : [];
      const markers = [...replayMarkers, ...this.externalEntryMarkers]
        .filter((marker) => marker && marker.time !== undefined)
        .sort((left, right) => Number(left.time) - Number(right.time));
      this.applyEntryMarkers(markers);
      return markers;
    }

    setExternalEntryMarkers(markers) {
      this.externalEntryMarkers = Array.isArray(markers)
        ? markers.filter((marker) => marker && marker.time !== undefined)
        : [];
      return this.renderEntrySignalMarkers();
    }

    renderChartSeries(bars, ma7, ma24, interval) {
      if (!this.ensureChart()) return false;
      if (this.chartDataInterval === interval) this.captureChartRange();
      this.priceSeries.setData?.(bars.map((bar) => ({time: bar.time, value: bar.value})));
      this.ma7Series.setData?.(ma7);
      this.ma24Series.setData?.(ma24);
      const remembered = this.chartRanges[interval];
      this.chartDataInterval = interval;
      if (remembered) this.chart.timeScale?.().setVisibleLogicalRange?.(remembered);
      else this.chart.timeScale?.().fitContent?.();
      const replayMarkers = replayEntrySignalMarkers(
        !this.replayIsStale() ? this.replay : null,
        bars,
        interval,
      );
      this.applyEntryMarkers([...replayMarkers, ...this.externalEntryMarkers]
        .filter((marker) => marker && marker.time !== undefined)
        .sort((left, right) => Number(left.time) - Number(right.time)));
      this.resizeChart();
      return true;
    }

    beginChartReadinessCycle() {
      const startedAt = finiteNumber(this.elapsedNow()) ?? Date.now();
      this.readiness = {
        cycle: this.readiness.cycle + 1,
        startedAt,
        accountMs: accountPayloadUsable(this.account) && !this.accountIsStale() ? 0 : null,
        chartMs: null,
      };
      this.renderReadiness();
    }

    markChartDataLoading(options = {}) {
      const clearSeries = options.clearSeries === true;
      this.chartRequest += 1;
      this.chartLoading = true;
      this.chartRendered = false;
      this.setChartError(null);
      if (this.chartPayload) {
        this.chartPayload = {
          ...this.chartPayload,
          stale: true,
          refresh_pending: true,
          previous_interval: this.chartDataInterval,
        };
      }
      this.applyEntryMarkers([]);
      if (clearSeries) {
        this.bars = [];
        this.ma7 = [];
        this.ma24 = [];
        this.priceSeries?.setData?.([]);
        this.ma7Series?.setData?.([]);
        this.ma24Series?.setData?.([]);
        this.chartDataInterval = null;
      }
      this.renderChartMeta();
    }

    async setChartInterval(value) {
      const interval = validChartInterval(value);
      if (!interval) throw new Error("Unsupported chart interval");
      const intervalChange = ++this.intervalChangeSequence;
      this.intervalChangePending = true;
      try {
        const pendingRefresh = this.refreshPromise;
        if (this.replayController) {
          this.replayRecoveryPending = !this.completedReplayAvailable();
          this.replayController.abort();
          this.replayController = null;
          this.replayLoading = false;
        }
        if (pendingRefresh) {
          if (this.replayLoading && !this.completedReplayAvailable()) {
            this.replayRecoveryPending = true;
            this.replayLoading = false;
          }
          this.cancelRefresh();
          await pendingRefresh.catch(() => false);
        }
        if (!this.active) return false;
        const changed = interval !== this.interval;
        this.captureChartRange();
        this.interval = interval;
        this.beginChartReadinessCycle();
        this.markChartDataLoading({clearSeries: changed});
        this.renderIntervalButtons();
        if (!this.active || interval !== this.interval) return false;
        if (!this.chartIsStale() && this.chartDataInterval === interval) {
          storageSet(this.storage, INTERVAL_STORAGE_KEY, interval);
          return true;
        }
        this.intervalChartController?.abort?.();
        const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
        this.intervalChartController = controller;
        try {
          const refreshed = await this.refreshChart({signal: controller?.signal || null});
          if (refreshed && interval === this.interval) {
            storageSet(this.storage, INTERVAL_STORAGE_KEY, interval);
          }
          return refreshed;
        } finally {
          if (this.intervalChartController === controller) this.intervalChartController = null;
        }
      } finally {
        if (intervalChange === this.intervalChangeSequence) {
          this.intervalChangePending = false;
          this.resumeReplayIfMissing();
        }
      }
    }

    async requestJson(path, options = {}) {
      if (typeof this.fetchImpl !== "function") throw new Error("Fetch API unavailable");
      const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
      const externalSignal = options.signal || null;
      const abortFromExternal = () => controller?.abort();
      if (controller && externalSignal) {
        if (externalSignal.aborted) controller.abort();
        else externalSignal.addEventListener?.("abort", abortFromExternal, {once: true});
      }
      const timeoutMs = Math.max(1000, finiteNumber(options.timeoutMs) ?? 15000);
      let timer = null;
      let timedOut = false;
      if (controller) timer = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, timeoutMs);
      const headers = {Accept: "application/json", ...(options.headers || {})};
      if (options.body !== undefined) headers["Content-Type"] = "application/json";
      const requestOptions = {
        method: options.method || "GET",
        headers,
        signal: controller?.signal || externalSignal || undefined,
      };
      if (options.body !== undefined) requestOptions.body = JSON.stringify(options.body);
      try {
        const response = await this.fetchImpl(`${this.apiPrefix}${path}`, requestOptions);
        let payload = null;
        const contentType = response?.headers?.get?.("content-type") || "application/json";
        if (contentType.includes("application/json")) payload = await response.json().catch(() => null);
        if (!response?.ok) {
          throw new Error(payload?.error || payload?.message || payload?.detail || `HTTP ${response?.status ?? "error"}`);
        }
        if (!payload || typeof payload !== "object") throw new Error("Invalid JSON response");
        if (payload.success === false) throw new Error(payload.error || payload.message || "Request failed");
        return payload;
      } catch (error) {
        if (error?.name === "AbortError") {
          if (!timedOut && externalSignal?.aborted) throw new Error("Request cancelled");
          throw new Error(`Request timed out after ${Math.round(timeoutMs / 1000)}s`);
        }
        throw error;
      } finally {
        if (timer) clearTimeout(timer);
        externalSignal?.removeEventListener?.("abort", abortFromExternal);
      }
    }

    replayRequest(options = {}) {
      const signal = options.signal || null;
      const common = root.TerminalCommon;
      if (common?.fetchReplay) {
        return common.fetchReplay(
          (path, fetchOptions = {}) => this.requestJson(path, {...fetchOptions, signal, timeoutMs: 30000}),
          this.endpoints.replay,
          30000,
        );
      }
      return this.requestJson(this.endpoints.replay, {signal, timeoutMs: 30000});
    }

    applyAccountPayload(payload) {
      this.accountLoading = false;
      const displayComplete = Boolean(
        payload
        && payload.success !== false
        && payload.authenticated === true
        && finiteNumber(payload.collateral) !== null
        && finiteNumber(payload.available_margin) !== null
        && Array.isArray(payload.positions)
        && accountUnrealizedPnl(payload) !== null
        && timestampMilliseconds(payload.account_updated_ms) !== null
      );
      if (displayComplete) {
        this.account = payload;
        const age = accountAgeMilliseconds(payload, this.wallNow());
        const locallyStale = accountPayloadStale(payload, this.wallNow(), ACCOUNT_FRESHNESS_MS);
        if (!locallyStale) this.accountLastFresh = payload;
        this.errors.account = locallyStale
          ? `Account snapshot source time is ${age === null ? "missing or in the future" : `${Math.round(age)} ms old`}; limit ${ACCOUNT_FRESHNESS_MS} ms`
          : null;
      } else {
        const message = payload?.error || (payload?.authenticated === true
          ? "Account response is incomplete"
          : "Authenticated account data unavailable");
        this.errors.account = message;
        this.account = this.accountLastFresh
          ? {...this.accountLastFresh, account_stale: true, refresh_error: message}
          : payload;
      }
      this.renderAccount();
    }

    applyAccountFailure(error) {
      this.accountLoading = false;
      const message = error?.message || String(error || "Account response unavailable");
      this.errors.account = message;
      this.account = this.accountLastFresh
        ? {...this.accountLastFresh, account_stale: true, refresh_error: message}
        : null;
      this.renderAccount();
    }

    async waitBeforeRetry(signal) {
      if (signal?.aborted || this.retryDelayMs <= 0) return !signal?.aborted;
      await this.delayImpl(this.retryDelayMs);
      return !signal?.aborted;
    }

    async retryCritical(operation, signal) {
      let result = false;
      for (let attempt = 0; attempt < this.criticalRetryAttempts; attempt += 1) {
        if (signal?.aborted) return false;
        result = await operation();
        if (result || signal?.aborted) return result;
        if (attempt + 1 < this.criticalRetryAttempts && !(await this.waitBeforeRetry(signal))) return false;
      }
      return result;
    }

    async refreshAccount(options = {}) {
      const signal = options.signal || null;
      // Keep the previous failure visible while the next bounded retry is in
      // flight.  Otherwise the polling loop briefly replaces a known timeout
      // with a generic "loading" label, which looks like a hung terminal when
      // the authenticated upstream is unavailable.
      this.renderAccount();
      try {
        const payload = await this.requestJson(this.endpoints.account, {
          signal,
          timeoutMs: this.accountRequestTimeoutMs,
        });
        if (signal?.aborted) {
          this.accountLoading = false;
          this.renderAccount();
          return false;
        }
        this.applyAccountPayload(payload);
        return !this.errors.account;
      } catch (error) {
        if (signal?.aborted) {
          this.accountLoading = false;
          this.renderAccount();
          return false;
        }
        this.applyAccountFailure(error);
        return false;
      }
    }

    renderAccount() {
      const account = this.account;
      const loading = this.accountLoading === true;
      const stale = this.accountIsStale();
      const fresh = accountPayloadUsable(account) && !stale;
      // A complete authenticated snapshot stays on the cards after it crosses
      // 15 seconds. The source line says STALE, and readiness stays unmet.
      // A server-marked stale payload, including a stale zero, stays withheld.
      const displayable = Boolean(
        account
        && account.success !== false
        && account.authenticated === true
        && account.account_stale !== true
        && finiteNumber(account.collateral) !== null
        && finiteNumber(account.available_margin) !== null
        && Array.isArray(account.positions)
        && accountUnrealizedPnl(account) !== null
      );
      const unavailable = loading ? "UNAVAILABLE · STALE · LOADING" : stale ? "UNAVAILABLE · STALE" : "UNAVAILABLE";
      this.setText("accountCollateral", displayable ? usdDisplay(account.collateral) : unavailable);
      this.setText("accountAvailable", displayable ? usdDisplay(account.available_margin) : unavailable);
      const positions = displayable && Array.isArray(account.positions) ? account.positions : null;
      this.setText("accountPositionCount", positions ? String(positions.length) : unavailable);
      const unrealized = fresh ? accountUnrealizedPnl(account) : null;
      this.setText("accountUnrealized", unrealized === null ? unavailable : usdDisplay(unrealized));

      const body = this.refs.accountPositions;
      if (body) {
        if (!positions) {
          const unavailableDetail = loading
            ? "REFRESHING · CACHED VALUES MARKED STALE AND WITHHELD"
            : stale ? "STALE SNAPSHOT · VALUES WITHHELD" : "UNAVAILABLE";
          body.innerHTML = `<tr><td colspan="5" class="lm-unavailable">${unavailableDetail}</td></tr>`;
        } else if (!positions.length) {
          const flatLabel = stale
            ? "No open BTC positions · stale authenticated snapshot"
            : "No open BTC positions · authenticated fresh snapshot";
          body.innerHTML = `<tr><td colspan="5" class="lm-unavailable">${flatLabel}</td></tr>`;
        } else {
          body.innerHTML = positions.map((position) => {
            const amount = finiteNumber(position?.position_amt ?? position?.position ?? position?.size);
            const size = finiteNumber(position?.size) ?? (amount === null ? null : Math.abs(amount));
            const side = amount === null ? "UNAVAILABLE" : amount > 0 ? "LONG" : amount < 0 ? "SHORT" : "FLAT";
            const sideClass = side === "LONG" ? "long" : side === "SHORT" ? "short" : "";
            return `<tr>
              <td class="lm-position-side ${sideClass}">${side}</td>
              <td>${escapeHtml(displayValue(size, {digits: 8}))}</td>
              <td>${escapeHtml(finiteNumber(position?.entry_price) === null ? "UNAVAILABLE" : `$${Number(position.entry_price).toFixed(2)}`)}</td>
              <td>${escapeHtml(finiteNumber(position?.mark_price) === null ? "UNAVAILABLE" : `$${Number(position.mark_price).toFixed(2)}`)}</td>
              <td>${escapeHtml(usdDisplay(position?.unrealized_pnl))}</td>
            </tr>`;
          }).join("");
        }
      }
      const sourcePayload = account ? {
        source: account.account_source || account.venue || null,
        timestamp_ms: account.account_updated_ms,
      } : null;
      const age = accountAgeMilliseconds(account, this.wallNow());
      this.setText("accountSource", `${sourceLine("ACCOUNT", sourcePayload, {stale})}${age === null ? "" : ` · age ${Math.round(age)} ms`}${loading ? " · refresh pending" : ""}`);
      this.setText("accountError", loading && this.errors.account
        ? `ACCOUNT RETRYING · ${this.errors.account}`
        : loading
          ? "ACCOUNT REFRESHING · retained values are stale and withheld until a fresh authenticated response arrives"
        : this.errors.account ? `ACCOUNT ${stale ? "STALE/ERROR" : "ERROR"} · ${this.errors.account}`
          : stale ? `ACCOUNT STALE · source age exceeds ${ACCOUNT_FRESHNESS_MS} ms or timestamp is unavailable` : "");
      if (!fresh && this.readiness.accountMs !== null) {
        this.readiness.accountMs = null;
        this.renderReadiness();
      }
      if (fresh) this.recordAccountReady();
    }

    async refreshChart(options = {}) {
      this.mount();
      const signal = options.signal || null;
      const interval = this.interval;
      const request = ++this.chartRequest;
      const path = `${this.endpoints.candles}${this.endpoints.candles.includes("?") ? "&" : "?"}symbol=BTC&interval=${encodeURIComponent(interval)}&limit=180`;
      this.chartLoading = !options.background || this.chartIsStale();
      if (this.errors.chart || this.chartPayload || this.bars.length) {
        this.renderChartMeta();
      } else {
        this.setText("chartSource", `CHART · loading Lighter BTC ${interval} candles`);
        this.setText("chartError", "CHART LOADING · waiting for the first candle response");
      }
      try {
        const payload = await this.requestJson(path, {signal, timeoutMs: this.chartRequestTimeoutMs});
        if (signal?.aborted) {
          this.chartLoading = false;
          this.renderChartMeta();
          return false;
        }
        if (request !== this.chartRequest || interval !== this.interval) return false;
        if (validChartInterval(payload?.interval) !== interval) {
          throw new Error(`Candle response interval mismatch: expected ${interval}`);
        }
        const bars = normalizeCandleBars(payload);
        if (!bars.length) throw new Error("No valid BTC candle prices returned");
        const ma7 = movingAverageSeries(bars, 7);
        const ma24 = movingAverageSeries(bars, 24);
        const stale = chartPayloadStale(payload, bars, interval, this.wallNow());
        const rendered = this.renderChartSeries(bars, ma7, ma24, interval);
        this.bars = bars;
        this.ma7 = ma7;
        this.ma24 = ma24;
        this.chartRendered = rendered;
        this.chartPayload = {...payload, stale, latest_candle_time: bars.at(-1).time};
        this.chartLoading = false;
        const missingSeries = !rendered ? "Chart renderer unavailable"
          : !ma7.length ? "MA7 unavailable: fewer than 7 valid candles"
          : !ma24.length ? "MA24 unavailable: fewer than 24 valid candles"
          : null;
        this.setChartError(stale ? "BTC candle data is stale" : missingSeries);
        this.renderChartMeta();
        if (!this.errors.chart) this.recordChartReady();
        return !this.errors.chart;
      } catch (error) {
        if (request !== this.chartRequest || interval !== this.interval) return false;
        if (signal?.aborted) {
          this.chartLoading = false;
          this.renderChartMeta();
          return false;
        }
        this.chartLoading = false;
        this.setChartError(error?.message || String(error));
        if (this.chartPayload) this.chartPayload = {...this.chartPayload, stale: true, refresh_pending: false};
        this.renderChartMeta();
        return false;
      }
    }

    renderChartMeta() {
      const payload = this.chartPayload;
      const loading = this.chartLoading === true;
      const stale = this.chartIsStale();
      const latest = payload?.latest_candle_time ?? this.bars.at(-1)?.time;
      const sourcePayload = latest ? {
        source: payload?.source || `Lighter BTC ${this.interval} candles`,
        timestamp_ms: Number(latest) * 1000,
      } : null;
      const ageMs = latest ? sourceAgeMilliseconds({timestamp_ms: Number(latest) * 1000}, this.wallNow()) : null;
      const completed = this.bars.findLast((bar) => (bar.time + INTERVAL_SECONDS[this.interval]) * 1000 <= this.wallNow());
      const forming = latest && completed?.time !== latest;
      for (const [name, series] of [["chartPrice", this.bars], ["chartMA7", this.ma7], ["chartMA24", this.ma24]]) {
        this.setText(name, displayValue(series.at(-1)?.value, {digits: 2}));
      }
      this.setText("chartSource", `${sourceLine("CHART", sourcePayload, {stale})} · interval ${this.interval} · ${forming ? "forming" : "closed"} · last closed candle started ${formatKstDateTime(completed?.time)}${ageMs === null ? "" : ` · age ${Math.round(ageMs)} ms`}${loading ? " · refresh pending" : ""}`);
      this.setText("chartError", loading && this.errors.chart
        ? `CHART RETRYING · ${this.errors.chart}`
        : loading
          ? "CHART REFRESHING · retained prices and moving averages are stale until fresh candles arrive"
        : this.errors.chart ? `CHART STALE/ERROR · ${this.errors.chart}`
          : stale ? `CHART STALE · latest ${this.interval} candle exceeds the three-interval freshness limit or timestamp is unavailable` : "");
      if (stale && this.readiness.chartMs !== null) {
        this.readiness.chartMs = null;
        this.renderReadiness();
      }
      this.renderIntervalButtons();
    }

    marketRequests(signal) {
      return [
        ["snapshot", () => this.requestJson(
          `${this.endpoints.snapshot}${this.endpoints.snapshot.includes("?") ? "&" : "?"}depth=${this.depth}`,
          {signal},
        )],
        ["status", () => this.requestJson(
          `${this.endpoints.status}${this.endpoints.status.includes("?") ? "&" : "?"}dashboard=true`, {signal},
        )],
      ];
    }

    applyMarketResponse(key, payload) {
      this[key] = payload;
      if (key === "status") this.statusReceivedAtMs = finiteNumber(this.wallNow()) ?? Date.now();
      this[`${key}Loading`] = false;
      this.errors[key] = null;
    }

    renderMarketLiveState(key) {
      if (!this.mounted) return;
      this.renderErrors();
      if (key === "snapshot") {
        this.renderMarket();
      } else if (key === "status") {
        this.renderOnlineModel();
        this.renderMandatoryPrerequisites();
        this.renderConditions();
        this.renderFixedAssumptions();
        this.renderSafeguards();
        if (!this.liveUnlocked) this.renderLiveControls();
        this.syncLiveControlAccess();
      }
      this.lastFreshnessSignature = this.freshnessSignature();
    }

    async refreshMarket() {
      this.mount();
      if (!this.active || this.fullRefreshOwnsMarket) return false;
      if (this.marketRefreshPromise) return this.marketRefreshPromise;
      const generation = ++this.marketRefreshGeneration;
      const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
      const signal = controller?.signal || null;
      this.marketRefreshController = controller;

      // Match activation. Keep one pair in flight and commit each response
      // independently, even if the other feed is waiting for a timeout.
      const superseded = () => signal?.aborted || generation !== this.marketRefreshGeneration
        || !this.active || this.fullRefreshOwnsMarket;
      const task = Promise.all(this.marketRequests(signal).map(async ([key, request]) => {
        if (superseded()) return false;
        try {
          const payload = await request();
          if (superseded()) return false;
          this.applyMarketResponse(key, payload);
        } catch (error) {
          if (superseded()) return false;
          if (this[key]) this[key] = {...this[key], stale: true, refresh_pending: false};
          this.errors[key] = error?.message || String(error || "Unavailable");
        }
        this.renderMarketLiveState(key);
        return !this.errors[key];
      })).then(results => results.every(Boolean));

      let trackedTask = null;
      trackedTask = task.finally(() => {
        if (this.marketRefreshPromise !== trackedTask) return;
        this.marketRefreshPromise = null;
        this.marketRefreshController = null;
      });
      this.marketRefreshPromise = trackedTask;
      return trackedTask;
    }

    cancelMarketRefresh() {
      this.marketRefreshGeneration += 1;
      this.marketRefreshController?.abort?.();
      return this.marketRefreshPromise;
    }

    beginReplayRefresh() {
      this.replayRecoveryPending = false;
      this.replayLoading = true;
      this.errors.replay = null;
      this.renderErrors();
      this.renderReplay();
      this.renderEntrySignalMarkers();
      this.renderMandatoryPrerequisites();
      this.renderConditions();
      this.lastFreshnessSignature = this.freshnessSignature();
    }

    resumeReplayIfMissing() {
      if (!this.replayRecoveryPending) return false;
      if (this.completedReplayAvailable()) {
        this.replayRecoveryPending = false;
        return false;
      }
      if (!this.active || this.replayLoading || this.refreshPromise || this.intervalChangePending
          || this.chartIsStale() || !this.chartRendered || this.chartDataInterval !== this.interval) return false;
      this.replayRecoveryPending = false;
      this.rerunReplay().catch((error) => {
        if (!this.active) return false;
        this.errors.replay = error?.message || String(error || "Replay unavailable");
        this.renderAll();
        return false;
      });
      return true;
    }

    async rerunReplay(options = {}) {
      const invalidateCurrent = options.invalidateCurrent === true;
      const activation = this.activationSequence;
      if (invalidateCurrent) {
        this.replayInvalidatedByConfig = true;
        if (this.refreshPromise) {
          this.cancelRefresh();
          await this.refreshPromise.catch(() => false);
        }
      }
      if (this.replayLoading) return this.refreshPromise || false;
      if (this.refreshPromise) await this.refreshPromise.catch(() => false);
      if (!this.active || activation !== this.activationSequence) return false;
      this.beginReplayRefresh();
      return this.refresh({
        includeReplay: true,
        includeAccount: false,
        includeChart: false,
        includeMarket: false,
        retryCritical: false,
      });
    }

    async refresh(options = {}) {
      this.mount();
      if (this.refreshPromise) return this.refreshPromise;
      this.refreshing = true;
      if (this.refs.refreshButton) this.refs.refreshButton.disabled = true;
      if (this.refs.rerunButton) this.refs.rerunButton.disabled = true;
      const includeReplay = options.includeReplay !== false;
      const includeAccount = options.includeAccount !== false;
      const includeChart = options.includeChart !== false;
      const includeMarket = options.includeMarket !== false;
      const retryCritical = options.retryCritical !== false;
      if (includeReplay) this.replayRecoveryPending = false;
      this.fullRefreshOwnsMarket = includeMarket;
      const pendingMarketRefresh = includeMarket ? this.cancelMarketRefresh() : null;
      const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
      const signal = controller?.signal || null;
      this.refreshController = controller;

      const task = (async () => {
        const results = [];
        if (pendingMarketRefresh) await pendingMarketRefresh.catch(() => false);
        if (signal?.aborted) return false;
        const runCritical = (operation) => retryCritical
          ? this.retryCritical(operation, signal)
          : operation();

        // Each feed has an independent freshness clock and failure state. Do
        // not let a slow candle/account request prevent the fast L2/status
        // snapshot from rendering (or vice versa). The backend and browser
        // both fail closed on stale values, so concurrent reads do not turn a
        // partial refresh into a trustworthy-looking account or quote.
        const runPart = async (key, request) => {
          if (signal?.aborted) return false;
          try {
            const payload = await request();
            if (signal?.aborted) return false;
            if (key === "replay" && !this.completedReplayAvailable(payload)) {
              throw new Error("Replay response did not contain a completed replay");
            }
            if (key === "snapshot" || key === "status") this.applyMarketResponse(key, payload);
            else this[key] = payload;
            if (key === "replay") {
              this.replayRecoveryPending = false;
              this.replayInvalidatedByConfig = false;
              this.replayLoading = false;
            }
            this.errors[key] = null;
            this.renderAll();
            return true;
          } catch (error) {
            if (signal?.aborted) return false;
            this[`${key}Loading`] = false;
            if (key !== "replay" && this[key]) {
              this[key] = {...this[key], stale: true, refresh_pending: false};
            }
            this.errors[key] = error?.message || String(error || "Unavailable");
            this.renderAll();
            return false;
          }
        };

        const parts = [];
        if (includeChart) {
          parts.push(runCritical(() => this.refreshChart({signal, background: options.background})));
        }
        if (includeAccount) {
          parts.push(runCritical(() => this.refreshAccount({signal})));
        }
        if (includeMarket) {
          const market = this.marketRequests(signal).map(([key, request]) => runPart(key, request));
          parts.push(Promise.all(market).then((completed) => {
            if (this.refreshController === controller) this.fullRefreshOwnsMarket = false;
            return completed.every(Boolean);
          }));
        }
        if (includeReplay) parts.push(runPart("replay", () => this.replayRequest({signal})));
        results.push(...await Promise.all(parts));
        return results.every(Boolean);
      })();

      let trackedTask = null;
      trackedTask = task.finally(() => {
        if (this.refreshPromise !== trackedTask) return;
        if (signal?.aborted) {
          if (includeAccount) {
            this.accountLoading = false;
            if (this.account?.refresh_pending) {
              this.account = {...this.account, account_stale: true, refresh_pending: false};
            }
          }
          if (includeChart) {
            this.chartLoading = false;
            if (this.chartPayload?.refresh_pending) {
              this.chartPayload = {...this.chartPayload, stale: true, refresh_pending: false};
            }
          }
          if (includeMarket) {
            this.snapshotLoading = false;
            this.statusLoading = false;
            if (this.snapshot?.refresh_pending) {
              this.snapshot = {...this.snapshot, stale: true, refresh_pending: false};
            }
            if (this.status?.refresh_pending) {
              this.status = {...this.status, stale: true, refresh_pending: false};
            }
          }
        }
        this.refreshing = false;
        this.refreshPromise = null;
        this.refreshController = null;
        this.fullRefreshOwnsMarket = false;
        if (includeReplay) this.replayLoading = false;
        if (this.refs.refreshButton) this.refs.refreshButton.disabled = false;
        if (this.refs.rerunButton) this.refs.rerunButton.disabled = false;
        this.renderAll();
        this.resumeReplayIfMissing();
      });
      this.refreshPromise = trackedTask;
      return trackedTask;
    }

    setText(ref, value) {
      if (this.refs[ref]) this.refs[ref].textContent = value;
    }

    setChartError(message) {
      this.errors.chart = message || null;
      this.renderErrors();
    }

    renderAll() {
      if (!this.mounted) return;
      this.renderErrors();
      this.renderReadiness();
      this.renderAccount();
      this.renderChartMeta();
      this.renderEntrySignalMarkers();
      this.renderMarket();
      this.renderReplay();
      this.renderPaperAccount();
      this.renderOnlineModel();
      this.renderMandatoryPrerequisites();
      this.renderConditions();
      this.renderFixedAssumptions();
      this.renderSafeguards();
      if (!this.liveUnlocked) this.renderLiveControls();
      this.syncLiveControlAccess();
      this.lastFreshnessSignature = this.freshnessSignature();
    }

    renderErrors() {
      const messages = Object.entries(this.errors)
        .filter(([, message]) => message)
        .map(([key, message]) => `${key}: ${message}`);
      this.setText("error", messages.join(" · "));
    }

    renderMarket() {
      const loading = this.snapshotLoading === true;
      const stale = this.snapshotIsStale();
      const age = sourceAgeMilliseconds(this.snapshot, this.wallNow());
      this.setText(
        "marketSource",
        `${sourceLine("MARKET", this.snapshot, {stale})}${age === null ? "" : ` · age ${Math.round(age)} ms`}${loading ? " · UPDATING · retained L2 withheld" : ""}`,
      );
      const visibleBook = normalizeBook(this.snapshot, this.depth);
      const showBook = !loading && !this.errors.snapshot && visibleBook.bids.length > 0 && visibleBook.asks.length > 0;
      const depthLevels = Math.max(1, Math.floor(finiteNumber(
        this.snapshot?.metric_context?.depth_levels
          ?? this.status?.config?.raw?.entry?.depth_levels,
      ) ?? this.depth));
      const decisionAt = this.snapshot?.metrics_timestamp_ms;
      const differentBook = this.snapshot && "metrics_timestamp_ms" in this.snapshot
        && decisionAt !== this.snapshot.timestamp_ms;
      const metrics = deriveBookMetrics(showBook ? this.snapshot : null, this.depth);
      if (showBook && differentBook) {
        const current = deriveBookMetrics({order_book: this.snapshot.order_book}, depthLevels);
        for (const field of ["spread", "spreadBps", "imbalance", "microprice"]) {
          metrics[field] = current[field];
          metrics.source[field] = current.source[field];
        }
        for (const field of ["tradeFlow", "momentum"]) {
          if (metrics[field] !== null) metrics.source[field] = `Evaluation · ${formatKstDateTime(decisionAt)}`;
        }
      }
      const spreadAbsolute = displayValue(metrics.spread, {digits: 6});
      const spreadBps = displayValue(metrics.spreadBps, {digits: 2, suffix: " bps"});
      this.setText("spread", spreadAbsolute === "UNAVAILABLE" ? spreadBps : `${spreadAbsolute}${spreadBps === "UNAVAILABLE" ? "" : ` · ${spreadBps}`}`);
      const imbalanceValue = metricNumeric(metrics.imbalance);
      this.setText("imbalance", imbalanceValue === null ? displayValue(metrics.imbalance) : `${(imbalanceValue * 100).toFixed(2)}%`);
      this.setText("microprice", displayValue(metrics.microprice, {digits: 6}));
      this.setText("tradeFlow", displayValue(metrics.tradeFlow, {digits: 6}));
      this.setText("momentum", displayValue(metrics.momentum, {digits: 6}));
      this.setText("spreadSource", metrics.source.spread);
      this.setText("imbalanceLabel", `Top ${depthLevels} depth imbalance`);
      this.setText("imbalanceSource", `${metrics.source.imbalance} · top ${depthLevels} levels / side`);
      this.setText("micropriceSource", metrics.source.microprice);
      this.setText("tradeFlowSource", metrics.source.tradeFlow);
      this.setText("momentumSource", metrics.source.momentum);
      this.renderLadder("asks", metrics.book.asks, "ask");
      this.renderLadder("bids", metrics.book.bids, "bid");
    }

    renderLadder(ref, levels, side) {
      const target = this.refs[ref];
      if (!target) return;
      if (!Array.isArray(levels) || !levels.length) {
        target.innerHTML = '<tr><td colspan="4" class="lm-unavailable">UNAVAILABLE</td></tr>';
        return;
      }
      target.innerHTML = levels.map((level, index) => `<tr class="lm-${side}">
        <td>${index + 1}</td><td>${escapeHtml(displayValue(level.price, {digits: 2}))}</td>
        <td>${escapeHtml(displayValue(level.size, {digits: 5}))}</td><td>${escapeHtml(displayValue(level.cumulative, {digits: 5}))}</td>
      </tr>`).join("");
    }

    renderReplay() {
      const loading = this.replayLoading === true;
      const stale = this.replayIsStale();
      const counts = normalizeReplayCounts(stale ? null : this.replay);
      this.setText("entrySignals", displayValue(counts.entrySignals));
      this.setText("exitSignals", displayValue(counts.exitSignals));
      this.setText("fills", displayValue(counts.fills));
      this.setText("trades", displayValue(counts.trades));
      const latestEvaluation = Array.isArray(this.replay?.evaluations) ? this.replay.evaluations.at(-1) : null;
      const replaySourcePayload = this.replay?.source ? this.replay : (latestEvaluation || this.replay);
      const lifecycle = loading
        ? stale && this.replayInvalidatedByConfig
          ? " · UPDATING AFTER CONFIG CHANGE · prior replay withheld"
          : stale ? " · UPDATING · no completed replay available" : " · UPDATING · showing last completed replay"
        : this.replayInvalidatedByConfig
          ? this.errors.replay
            ? " · CONFIG CHANGED · RERUN FAILED · prior replay withheld"
            : " · CONFIG CHANGED · rerun required · prior replay withheld"
        : this.errors.replay && !stale ? " · RERUN FAILED · showing last completed replay" : "";
      this.setText(
        "replaySource",
        `${sourceLine("PAPER", replaySourcePayload, {stale})}${lifecycle}`,
      );
    }

    renderPaperAccount() {
      const stale = this.replayIsStale();
      const account = stale ? null : this.replay?.paper_account;
      const refs = [
        "paperInitial", "paperEquity", "paperNet", "paperOpenPnl", "paperRealized",
        "paperFees", "paperWinRate", "paperOpenPositions",
      ];
      if (!account || typeof account !== "object") {
        refs.forEach((ref) => this.setText(ref, "UNAVAILABLE"));
        if (this.refs.paperPositionsRows) {
          this.refs.paperPositionsRows.innerHTML = '<tr><td colspan="5" class="lm-unavailable">PAPER REPLAY UNAVAILABLE</td></tr>';
        }
        if (this.refs.paperLedgerRows) {
          this.refs.paperLedgerRows.innerHTML = '<tr><td colspan="5" class="lm-unavailable">PAPER REPLAY UNAVAILABLE</td></tr>';
        }
        this.setText(
          "paperAccountSource",
          `${sourceLine("PAPER ACCOUNT", this.replay || {}, {stale: true})} · retained values withheld until a completed replay is available`,
        );
        return;
      }

      const initial = finiteNumber(account.initial_equity_usd);
      const equity = finiteNumber(account.equity_usd);
      const realized = finiteNumber(account.realized_pnl_usd);
      const unrealized = finiteNumber(account.unrealized_pnl_usd);
      const fees = finiteNumber(account.fees_paid_usd);
      const net = initial !== null && equity !== null ? equity - initial : null;
      const wins = finiteNumber(account.wins);
      const losses = finiteNumber(account.losses);
      const closed = wins !== null && losses !== null ? wins + losses : null;
      const winRate = closed > 0 && wins !== null ? `${(wins / closed * 100).toFixed(1)}%` : (closed === 0 ? "0.0%" : "UNAVAILABLE");
      this.setText("paperInitial", usdDisplay(initial));
      this.setText("paperEquity", usdDisplay(equity));
      this.setText("paperNet", signedUsdDisplay(net));
      this.setText("paperOpenPnl", signedUsdDisplay(unrealized));
      this.setText("paperRealized", signedUsdDisplay(realized));
      this.setText("paperFees", usdDisplay(fees));
      this.setText("paperWinRate", winRate);
      this.setText("paperOpenPositions", displayValue(account.open_positions));

      const positions = Array.isArray(this.replay?.paper_positions) ? this.replay.paper_positions : [];
      if (this.refs.paperPositionsRows) {
        this.refs.paperPositionsRows.innerHTML = positions.length
          ? positions.slice(-12).reverse().map((position) => `<tr>
              <td class="${Number(position?.side) > 0 ? "lm-positive" : "lm-negative"}">${escapeHtml(paperSideLabel(position?.side))}</td>
              <td>${escapeHtml(displayValue(position?.quantity, {digits: 8}))}</td>
              <td>${escapeHtml(displayValue(position?.entry_price, {digits: 2}))}</td>
              <td>${escapeHtml(displayValue(account.mark_price, {digits: 2}))}</td>
              <td class="lm-muted">aggregate</td>
            </tr>`).join("")
          : '<tr><td colspan="5" class="lm-muted">No open paper positions</td></tr>';
      }

      const fills = Array.isArray(this.replay?.fills)
        ? this.replay.fills
        : (Array.isArray(this.replay?.paper_fills) ? this.replay.paper_fills : []);
      const trades = Array.isArray(this.replay?.trades)
        ? this.replay.trades
        : (Array.isArray(this.replay?.paper_trades) ? this.replay.paper_trades : []);
      const ledger = [
        ...fills.map((fill) => ({
          timestamp_ms: fill?.timestamp_ms ?? fill?.time,
          event: fill?.action || "FILL",
          side: paperSideLabel(fill?.side),
          price: fill?.average_price,
          pnl: null,
        })),
        ...trades.map((trade) => ({
          timestamp_ms: trade?.exit_timestamp_ms ?? trade?.timestamp_ms ?? trade?.time,
          event: "TRADE",
          side: paperSideLabel(trade?.side),
          price: trade?.exit_price,
          pnl: trade?.net_pnl_usd,
        })),
      ].filter((row) => timestampMilliseconds(row.timestamp_ms) !== null)
        .sort((left, right) => timestampMilliseconds(right.timestamp_ms) - timestampMilliseconds(left.timestamp_ms))
        .slice(0, 16);
      if (this.refs.paperLedgerRows) {
        this.refs.paperLedgerRows.innerHTML = ledger.length
          ? ledger.map((row) => `<tr>
              <td>${escapeHtml(formatKstDateTime(row.timestamp_ms))}</td>
              <td>${escapeHtml(row.event)}</td>
              <td class="${row.side === "LONG" ? "lm-positive" : "lm-negative"}">${escapeHtml(row.side)}</td>
              <td>${escapeHtml(displayValue(row.price, {digits: 2}))}</td>
              <td class="${finiteNumber(row.pnl) === null ? "lm-muted" : (Number(row.pnl) >= 0 ? "lm-positive" : "lm-negative")}">${escapeHtml(row.pnl === null ? "—" : signedUsdDisplay(row.pnl))}</td>
            </tr>`).join("")
          : '<tr><td colspan="5" class="lm-muted">No simulated fills or closed trades yet</td></tr>';
      }
      const sourcePayload = this.replay || {};
      this.setText("paperAccountSource", `${sourceLine("PAPER ACCOUNT", sourcePayload)} · replay-only accounting · no exchange orders`);
    }

    selectedModels() {
      const selected = this.refs.modelFilter.value;
      if (selected === "hybrids") return ["hybrid","hybrid_multi"];
      return MODEL_IDS.includes(selected) ? [selected] : MODEL_IDS;
    }

    selectedForecasters(data) {
      const selected = this.selectedModels().map(k => k === "hybrid_multi" ? "hybrid" : k);
      return [...new Set(selected)].filter(k => (data.matched || data).models?.[k]);
    }

    renderEquity() {
      const d = this.status?.online_model?.comparison;
      const refs = this.refs;
      const cohort = d?.wallet_matched || d?.matched;
      const matched = Boolean(cohort?.models && this.equityPeriod === "matched");
      refs.equityMatched.disabled = !cohort?.models;
      refs.equityLifetime.disabled = !d?.models;
      refs.equityMatched.setAttribute("aria-pressed", String(matched));
      refs.equityLifetime.setAttribute("aria-pressed", String(!matched && !!d?.models));
      const ids = this.selectedModels().filter(k => d?.models?.[k]);
      const target = refs.equityPlot;
      if (!ids.length || !["adaptive","anchor","frozen"].every(k => d.models[k])) {
        target.innerHTML = refs.equityTable.innerHTML = "";
        this.setText("equitySummary", d ? "Waiting for the selected wallet" : "Waiting for wallet history");
        this.setText("equityWarning", "");
        this.setText("equityAsOf", "");
        return;
      }
      this.setText("equityAsOf", `${this.comparisonStale ? "STALE · last known " : ""}Lighter BTC · ${formatKstDateTime(d.as_of_ms)} · includes open P&L`);
      const width = target.clientWidth;
      const key = [matched, width, ...ids].join();
      if (target.firstChild && target.data === d && target.plotKey === key) return;
      const view = equityView(d, ids, matched ? "matched" : "lifetime");
      const headers = matched ? ["Model", "Start equity", "Equity now", "Period P&L"]
        : ["Model", "Available", "Equity", "Net P&L"];
      const rows = view.rows.map(r => [nameTag(r.key), usd(matched ? r.base : r.available),
        r.end === null ? "Delayed" : usd(r.end), r.pnl === null ? "—" : pnlText(r.pnl)]);
      this.setText("equitySummary", matched
        ? `Period P&L in USD · all models start at $0 on ${formatKstDateTime(view.since)}`
        : `Equity in USD · each wallet starts at ${usd(d.initial_usd,0)} on its own launch date`);
      const warnings = [];
      if (view.longestGap > 300000) {
        const minutes = Math.round(view.longestGap / 60000);
        const duration = minutes >= 60 ? Math.floor(minutes / 60)+"h "+minutes%60+"m" : minutes+"m";
        warnings.push(`// Missing history · gaps over 5m compressed · longest ${duration}`);
      }
      if (view.rows.some(r => r.end === null)) warnings.push("Delayed · waiting for an executable book");
      if (view.rows.some(r => r.base === null)) warnings.push("Missing starting equity");
      this.setText("equityWarning", warnings.join(" · "));
      target.innerHTML = paperPlot(d, "equity", ids, width, view);
      refs.equityTable.innerHTML = paperTable(headers, rows, "", matched ? 3 : 2);
      target.data = d;
      target.plotKey = key;
    }

    renderPaperPlots() {
      const d = this.status?.online_model?.comparison;
      if (!d) return;
      const ids = this.selectedForecasters(d);
      const scores = d.matched || d;
      this.renderEquity();
      const target = this.refs.accuracyPlot;
      const width = target.clientWidth;
      if (!target.firstChild || target.curve !== d.curve || target.width !== width || target.models !== ids.join()) {
        target.innerHTML = d.curve?.length ? paperPlot(d, "accuracy", ids, width)
          : '<div class="lm-empty-plot">Waiting for more observations</div>';
        target.curve = d.curve;
        target.width = width;
        target.models = ids.join();
      }
      const hitMissTarget = this.refs.hitMissPlot;
      const hitMissWidth = hitMissTarget.clientWidth;
      if (!hitMissTarget.firstChild || hitMissTarget.data !== d || hitMissTarget.width !== hitMissWidth || hitMissTarget.models !== ids.join()) {
        hitMissTarget.innerHTML = paperHitMissPlot(scores, ids, hitMissWidth);
        hitMissTarget.data = d;
        hitMissTarget.width = hitMissWidth;
        hitMissTarget.models = ids.join();
      }
      const classTarget = this.refs.classHistograms;
      const classWidth = classTarget.clientWidth;
      if (!classTarget.firstChild || classTarget.data !== d || classTarget.width !== classWidth || classTarget.models !== ids.join()) {
        classTarget.innerHTML = paperMoveHitMissPlots(scores, ids, classWidth, d.move_buckets_bps);
        classTarget.data = d;
        classTarget.width = classWidth;
        classTarget.models = ids.join();
      }
      const moveCoverage = finiteNumber(scores.move_stats_coverage) ?? 0;
      const moveScope = moveCoverage < scores.scored
        ? `Price-move buckets · ${moveCoverage.toLocaleString("en-US")} of ${scores.scored.toLocaleString("en-US")} scored forecasts counted · older labels were not backfilled`
        : `Price-move buckets · ${moveCoverage.toLocaleString("en-US")} scored forecasts counted`;
      const flat = d.move_buckets_bps?.find(b => b.low < 0 && b.high > 0);
      this.setText("classHistogramNote", flat
        ? `${moveScope} · 1 bp = 0.01% · flat ±${flat.high} bps · green = hit · red = miss · outer bars include larger moves`
        : "Waiting for basis-point ranges");
    }

    renderWalletComparison(d) {
      const paired = d?.wallet_matched, panel = this.refs.walletComparison;
      panel.hidden = !paired;
      if (!paired) { panel.innerHTML = ""; return; }
      const keys = this.selectedModels().filter(k => paired.models[k]);
      const rows = keys.map(key => {
        const w = paired.models[key];
        return [nameTag(key), w.signals, w.entries, w.closed,
          w.closed ? pctScore(w.wins / w.closed) : "—",
          w.equity_change == null ? "Delayed" : pnlText(w.equity_change)];
      });
      const counts = [5, 15, 30, 60].map(s => {
        const n = paired.by_horizon[s * 1000];
        return `<span><b>${s}s</b> &nbsp;${n?.signals || 0} / ${n?.entries || 0}</span>`;
      }).join("");
      const multi = paired.models.hybrid_multi;
      panel.innerHTML = `<div class="lm-chart-head"><h3>Paper execution</h3>
          <small class="lm-source">${this.comparisonStale ? "STALE · " : ""}Lighter BTC · ${formatKstDateTime(d.as_of_ms)}</small></div>
        <div class="lm-source">Matched wallets since ${formatKstDateTime(paired.started_ms)} · includes open P&amp;L</div>
        <div class="scroll">${paperTable(["Wallet","Signals","Entries","Closed","Won","Period P&L"],rows,"Waiting for wallets")}</div>
        ${keys.includes("hybrid_multi") ? `<div class="lm-multi-counts">
          <strong>Hybrid · multi</strong> ${displayValue(paired.forecasts)} forecasts · ${displayValue(paired.eligible)} with an eligible direction · ${displayValue(multi.signals)} signals
          <div><span>Signals / entries</span>${counts}</div>
        </div>` : ""}`;
    }

    renderComparison() {
      const model = this.status?.online_model, d = model?.comparison;
      const refs = this.refs;
      this.renderHistory();
      this.renderWalletComparison(d);
      if (!d || !["adaptive", "anchor", "frozen"].every(k => d.models?.[k])) {
        this.renderEquity();
        for (const ref of ["wallets", "matchedResults", "hybridProgress", "accuracyPlot", "hitMissPlot", "classHistograms", "progressTable"]) {
          refs[ref].innerHTML = "";
        }
        for (const ref of ["matchedNote", "progressNote", "progressSummary", "walletTerms", "classHistogramNote"]) this.setText(ref, "");
        this.setText("walletSource", "Paper wallets unavailable · waiting for a fresh validated book");
        this.setText("comparisonSummary", "Waiting for matched predictions");
        return;
      }
      const scores = d.matched || d;
      const ids = this.selectedForecasters(d), {adaptive, anchor} = scores.models;
      const launch = d.matched?.models?.hybrid ? "hybrid" : "MLP";
      const h = model.hybrid;
      refs.hybridProgress.innerHTML = "";
      if (model.hybrid_error) {
        refs.hybridProgress.innerHTML = '<div class="lm-delayed">Hybrid learning unavailable · ' + escapeHtml(model.hybrid_error) + '</div>';
      } else if (h?.scores && ["all","hybrid","hybrid_multi","hybrids",""].includes(refs.modelFilter.value)) {
        const info = h.pretrain, change = h.last_change || {};
        const deltas = ["cnn","gru","tcn"].map(k => k.toUpperCase()+" "+(finiteNumber(change[k])?.toExponential(1) ?? "—")).join(" · ");
        refs.hybridProgress.innerHTML = `<h4>Hybrid learning · ${displayValue(h.steps)} online updates</h4>
          <div class="lm-source">${this.comparisonStale ? "STALE · " : ""}${displayValue(info.train_windows)} training windows · ${displayValue(info.test_windows)} later test windows · ${h.latest ? "latest update " + formatKstDateTime(h.last_update_ms) : "warming up " + Number(h.context) + " / " + Number(h.window)} · last weight change (L2) · ${deltas}</div>
          <div class="scroll">${paperTable(["Horizon","Scored","Missed","Up vs down","Balanced","Test balanced","Brier ↓","Size MAE · bps","Volatility MAE · bps"],
            h.scores.map(s => [Number(s.horizon_ms)/1000+"s", displayValue(s.scored), displayValue(s.missed), pctScore(s.up_down_accuracy),
              pctScore(s.balanced),pctScore(info.holdout?.[s.horizon_ms]?.balanced), finiteNumber(s.brier)?.toFixed(4) ?? "—",
              finiteNumber(s.magnitude_mae_bps)?.toFixed(2) ?? "—", finiteNumber(s.volatility_mae_bps)?.toFixed(2) ?? "—"]), "")}</div>
          <div class="lm-source">Live scores use continuous book paths since training began. Gaps over 5s invalidate a path. Test scores use the reserved end of the historical tape. MAE is mean absolute error.</div>`;
      }
      refs.matchedResults.innerHTML = d.matched ? paperTable(
        ["5s forecast", "Down / flat / up", "Up vs down", "Balanced", "Brier ↓", ...(d.wallet_matched ? [] : ["Signals", "Entries", "Equity change"])],
        ids.map(key => {
          const w = scores.models[key];
          return [nameTag(key), pctScore(w.accuracy), key === "frozen" ? "Tie" : pctScore(w.up_down_accuracy), pctScore(w.balanced_direction),
            w.brier?.toFixed(4) ?? "—", ...(d.wallet_matched ? [] : [w.signals, w.entries, w.equity_change == null ? "Delayed" : pnlText(w.equity_change)])];
        })) : "";
      this.setText("matchedNote", d.matched
        ? `Up vs down compares probabilities on ${scores.moves} non-flat moves, including skipped trades. Ties count half. Balanced gives both directions equal weight. ${d.wallet_matched ? "The two hybrid wallets share one network. Scores here cover its 5s head only." : `Wallet changes include all activity since the ${launch} joined.`}${this.comparisonStale ? " Last known results · feed stale." : ""}`
        : "Waiting for the Sequence MLP wallet’s first eligible book");
      refs.wallets.innerHTML = paperWallets(d);
      this.setText("walletSource", `Lighter BTC · book ${formatKstDateTime(d.as_of_ms)} · ${usd(d.initial_usd, 0)} each at launch · lifetime totals`);
      this.setText("walletTerms", `Each wallet tracks the model’s directional signals with one position up to ${usd(d.stake_usd, 0)}. Wallet entries cross the observed signal-time spread at the touch; prediction accuracy is scored separately against the delayed executable-entry target shown above. Exits use the first fresh book with enough depth at or after the forecast horizon (${model.horizon_ms / 1000}s for the original wallets, 5 / 15 / 30 / 60s for Hybrid · multi). Fees ${model.exchange_fee_bps} bps. Delayed fills can outlive a missed label. Uniform assigns equal probabilities, breaks ties down for accuracy and never signals. Strategy replay and real balances are separate.`);
      this.setText("comparisonSummary", `${d.matched ? "Matched since " + launch + " launch" : "Since"} ${formatKstDateTime(scores.started_ms)} · ${scores.scored} scored · ${scores.pending} pending · ${scores.missed} missed · 5s forecasts`);
      this.setText("progressSummary", `Rolling accuracy · last ${Math.min(scores.scored, d.window)} labels · Adaptive vs Frozen ${pctDelta(adaptive.recent_accuracy, anchor.recent_accuracy)}${d.matched ? " · MLP vs Adaptive " + pctDelta(scores.models.sequence_mlp.recent_accuracy, adaptive.recent_accuracy) : ""}`);
      this.renderPaperPlots();
      refs.progressTable.innerHTML = paperTable(["Model", "Recent", "Previous", "All", "Directional", "Brier ↓"], ids.map(k => {
        const w = scores.models[k];
        return [nameTag(k), pctScore(w.recent_accuracy), pctScore(w.previous_accuracy), pctScore(w.accuracy),
          `${pctScore(w.direction_accuracy)} (${w.direction_calls})`, w.brier?.toFixed(4) ?? "—"];
      }));
      this.setText("progressNote", `Directional shows accuracy on long/short calls (count). Uniform ties score as down. ${scores.scored < 2*d.window ? `Previous window available after ${2*d.window} labels.` : `Adaptive change vs previous ${d.window} labels · ${pctDelta(adaptive.recent_accuracy, adaptive.previous_accuracy)}.`}`);
    }

    renderHistoryHealth() {
      const stale = this.historyView === "prints"
        ? this.errors.status || this.statusLoading || !this.status?.stream?.markets?.["1"]?.tape_ready
          || this.wallNow() - (this.status?.server_time_ms || 0) > 5000
        : this.comparisonStale;
      this.setText("historyHealth", !this.heldHistory && stale ? "STALE · " : "");
    }

    renderHistory() {
      this.renderHistoryHealth();
      const {historyView: view, heldHistory, refs} = this;
      const status = heldHistory || this.status, d = status?.online_model?.comparison;
      const ids = this.selectedModels().filter(k => !d || d.models?.[k]);
      refs.holdHistory.disabled = !status;
      this.setText("holdHistory", heldHistory ? "Resume history" : "Pause history");
      refs.holdHistory.setAttribute("aria-pressed", String(Boolean(heldHistory)));
      for (const key of ["predictions", "trades", "prints"]) {
        refs[key].setAttribute("aria-pressed", String(key === view));
      }
      const last = view === "prints" ? status?.server_time_ms : d?.as_of_ms;
      refs.outcomeFilter.hidden = view !== "predictions";
      const outcome = refs.outcomeFilter.value || "scored";
      const cache = [status, view, ids.join(), Boolean(heldHistory), outcome];
      if (cache.every((v, i) => v === this.historyRenderKey?.[i])) return;
      this.historyRenderKey = cache;
      let description, table;
      if (view === "prints") {
        const tape = status?.market_trades || [];
        description = "Lighter BTC · latest public trades on this connection · exchange and receipt times";
        table = paperTable(["Exchange · KST", "Received · KST", "Taker", "BTC price", "Size · BTC", "Value · USD", "Trade ID"],
          tape.map(t => [kstClock(t.exchange_timestamp_ms), kstClock(t.received_at_ms),
            t.aggressor_side === "buy" ? '<b class="lm-positive">Buy</b>' : '<b class="lm-negative">Sell</b>',
            usd(t.price, 2), t.size.toFixed(6), usd(t.price * t.size, 2), escapeHtml(t.trade_id_str)]),
          "Waiting for a validated trade stream and public prints");
      } else if (view === "trades") {
        description = "Paper only · open positions and up to 30 recent closed trades per wallet · late exits flagged";
        const trades = ids.flatMap(k => {
          const w = d?.models?.[k];
          if (!w) return [];
          return [...w.trades, ...(w.position ? [{...w.position, pnl: w.unrealized}] : [])].map(t => ({...t, model:k}));
        }).sort((a,b) => b.opened_ms - a.opened_ms);
        table = paperTable(["Model", "Side", "Horizon", "Est. net · bps", "Opened · KST", "Exit · KST", "BTC", "Entry", "Exit / mark", "Held", "P&L"],
          trades.map(t => [nameTag(t.model), sideText(t.side),
            (t.horizon_ms ?? (t.due_ms - t.opened_ms)) > 0 ? (t.horizon_ms ?? (t.due_ms - t.opened_ms))/1000+"s" : "—",
            finiteNumber(t.expected_edge_bps)?.toFixed(3) ?? "—", kstClock(t.opened_ms),
            t.closed_ms ? `${kstClock(t.closed_ms)}${t.late ? " · late" : ""}` : "Open",
            t.qty.toFixed(7), usd(t.entry, 2), usd(t.exit ?? t.mark, 2),
            `${((Number(t.closed_ms || t.marked_ms) - t.opened_ms) / 1000).toFixed(1)}s`, pnlText(t.pnl)]),
          d ? "No paper fills for the selected models" : "Paper trade history unavailable");
      } else {
        description = "Latest 60 forecasts · ✓ / × and outcomes apply to 5s only · multi shows its chosen hold and estimated net edge";
        const labels = ["Down", "Flat", "Up"];
        const reason = {filled: "filled", occupied: "busy", depth: "thin book", stale: "stale", capacity: "capacity", edge: "edge below threshold"};
        const visible = (d?.predictions || []).filter(p => {
          if (outcome === "scored") return Number.isInteger(p.actual);
          if (outcome === "pending") return !p.resolved_ms;
          if (outcome === "missed") return p.resolved_ms && p.actual === null;
          if (outcome === "signals") return ids.some(k => p[k]?.action);
          return true;
        });
        table = paperTable(["Forecast · KST", "Actual · 5s", "Move · bps", ...ids.map(nameTag), "Mid", "Resolved · KST"],
          visible.map(p => {
            const scored = Number.isInteger(p.actual);
            const cells = ids.map(k => {
              const call = p[k];
              if (!call) return "No forecast";
              if (k === "hybrid_multi") {
                if (!call.raw_action) return "No eligible direction";
                const entry = call.action ? `${sideText(call.action)} · ${reason[call.execution] || "unfilled"}` : "Below expected edge";
                return `${call.horizon_ms/1000}s · ${signed(call.expected_edge_bps,3)} bps<small>${entry}</small>`;
              }
              const hit = !scored ? "" : call.class === p.actual ? '<b class="lm-positive">✓</b>' : '<b class="lm-negative">×</b>';
              const action = call.action ? `${sideText(call.action)} · ${reason[call.execution] || "—"}` : call.execution === "edge" ? "Below expected edge" : "No signal";
              return `${hit} ${labels[call.class]} ${pctScore(call.probabilities[call.class])}<small>${action}</small>`;
            });
            const clock = kstClock(p.time_ms);
            const stamp = (this.inspector.historyFrames || this.inspector.rows).some(r => r.time_ms === p.time_ms) ? `<button class="lm-trace-link" type="button" data-trace-time="${Number(p.time_ms)}" aria-label="Inspect forecast at ${clock} KST">${clock}</button>` : clock;
            return [stamp, scored ? labels[p.actual] : p.resolved_ms ? "Missed" : "Pending",
              scored ? p.move_bps.toFixed(3) : "—", ...cells, usd(p.mid, 2), kstClock(p.resolved_ms)];
          }), d ? "No forecasts match this filter yet" : "Waiting for the first forecast");
      }
      this.setText("historySource", `${heldHistory ? "PAUSED · " : ""}${description} · as of ${formatKstDateTime(last)}`);
      refs.historyRows.innerHTML = table;
    }

    renderModelClock() {
      const model = this.status?.online_model;
      // Quote and forecast tiles follow the streamed book. Account, wallet and
      // learning summaries keep their own status response freshness checks.
      const statusObserved = timestampMilliseconds(model?.last_observation_timestamp_ms);
      const lastFrame = this.inspector.rows.at(-1);
      const pushed = lastFrame && this.inspector.streamTime === lastFrame.time_ms
        && lastFrame.time_ms >= (statusObserved || 0);
      const observed = pushed ? lastFrame.time_ms : statusObserved;
      const updated = timestampMilliseconds(model?.last_update_timestamp_ms);
      const now = this.wallNow();
      const age = observed === null ? null : now - observed;
      const horizon = model?.horizon_ms || 5000;
      const unavailable = this.statusLoading || this.errors.status || model?.collector_active === false
        || model?.collector_error || this.status?.stream?.connected === false;
      const stale = unavailable || statusObserved === null || statusObserved - now > FUTURE_TIMESTAMP_TOLERANCE_MS
        || now - statusObserved > horizon;
      const forecastStale = pushed ? age < -FUTURE_TIMESTAMP_TOLERANCE_MS || age > horizon : stale;
      const scoring = updated !== null && now - updated <= horizon + (model?.max_label_lag_ms ?? 5000)
        && updated <= now + FUTURE_TIMESTAMP_TOLERANCE_MS;
      const state = !model ? "WAITING" : stale ? "STALE" : !scoring ? "WAITING" : model.warmup ? "WARMING" : "LEARNING";
      this.setText("modelHeadline", forecastStale ? state : "CONNECTED");
      this.setText("onlineLearningState", state);
      if (this.comparisonStale !== Boolean(stale)) {
        this.comparisonStale = Boolean(stale);
        this.renderEquity();
        this.renderWalletComparison(model?.comparison);
      }
      this.inspector.clock();
      this.renderHistoryHealth();
      const comparison = model?.comparison;
      const walletState = !comparison ? "WAITING" : stale ? "STALE"
        : Object.values(comparison.models || {}).some(w => w.marked_ms !== comparison.as_of_ms) ? "MARK DELAYED" : "PAPER ONLY";
      this.setText("walletState", walletState);
      this.refs.walletState.className = `lm-badge ${walletState === "PAPER ONLY" ? "pass" : "waiting"}`;
      if (this.refs.onlineLearningState) {
        this.refs.onlineLearningState.className = `lm-badge ${state === "LEARNING" ? "pass" : "waiting"}`;
      }
      this.setText("modelObservationAge", age === null || age < -FUTURE_TIMESTAMP_TOLERANCE_MS
        ? "—" : `${(Math.max(0, age) / 1000).toFixed(1)}s ago`);
      this.setText("modelObservation", formatKstDateTime(observed));
      const recent = model?.recent;
      const gap = finiteNumber(recent?.max_gap_ms);
      const info = recent ? `${recent.observations} books${gap === null ? "" : ` · longest gap ${(gap / 1000).toFixed(2)}s`}` : "Waiting for books";
      this.setText("modelHeadlineHelp", pushed && !forecastStale && stale ? "Forecast stream · awaiting summary"
        : this.errors.status || model?.collector_error || (stale && model ? "Waiting for a fresh book" : info));
      const accuracyGuard = model?.accuracy_guard;
      const accuracyClass = accuracyGuard?.class || model?.last_prediction?.class;
      const accuracyProbabilityObject = accuracyGuard?.probabilities || model?.last_prediction?.probabilities;
      const accuracyProbabilities = Array.isArray(accuracyProbabilityObject)
        ? accuracyProbabilityObject
        : MOVE_CLASSES.map(name => finiteNumber(accuracyProbabilityObject?.[name]) ?? 0);
      const accuracyFallback = !forecastStale && accuracyGuard?.active && accuracyClass
        ? {class: MOVE_CLASSES.indexOf(accuracyClass), probabilities: accuracyProbabilities || MOVE_CLASSES.map(name => name === accuracyClass ? 1 : 0), action: 0}
        : null;
      const prediction = accuracyFallback || (!forecastStale && (pushed ? lastFrame.adaptive : model?.last_prediction));
      const predicted = prediction && (pushed || accuracyFallback ? MOVE_CLASSES[prediction.class] : prediction.class);
      const probability = finiteNumber(prediction?.probabilities?.[prediction?.class]);
      if (pushed) this.setText("modelHorizon", `${this.inspector.horizon / 1000}s`);
      this.setText("modelDirection", predicted ? `${predicted.toUpperCase()}${probability === null ? "" : ` · ${(probability * 100).toFixed(1)}%`}` : "—");
      const guardPolicy = accuracyGuard?.policy === "regime_prior" ? "rolling regime prior"
        : accuracyGuard?.policy === "sequence_mlp" ? "Sequence MLP"
        : accuracyGuard?.policy === "majority_floor" ? "class baseline" : "adaptive";
      this.setText("onlineAction", accuracyFallback ? `Accuracy selector · ${guardPolicy} · no paper action` : !predicted ? "Forecast unavailable" : prediction.action === 0 ? "No paper action"
        : prediction.action > 0 ? "Long signal" : prediction.action < 0 ? "Short signal" : "Action unavailable");
      const scored = finiteNumber(recent?.labeled_samples);
      const late = finiteNumber(recent?.late_labels);
      const coverage = scored !== null && late !== null && scored + late > 0
        ? 100 * scored / (scored + late) : null;
      this.setText("recentCoverage", coverage === null ? "—" : `${coverage.toFixed(1)}%`);
      this.setText("recentCounts", coverage === null ? "Waiting for outcomes"
        : `${scored} scored · ${late} missed${stale ? " · stale" : ""}`);
      if (this.refs.coverageBar) {
        this.refs.coverageBar.hidden = coverage === null;
        this.refs.coverageBar.value = coverage ?? 0;
      }
      this.setText("onlineSource", sourceLine("LAST UPDATE", {
        source: model?.source || "Lighter BTC", timestamp_ms: updated,
      }, {stale: Boolean(stale || !scoring)}));
    }

    renderOnlineModel() {
      const model = this.status?.online_model;
      this.inspector.fromStatus(model);
      this.renderModelClock();
      this.renderComparison();
      if (!model) {
        ["onlineRecorded", "onlineLabels", "onlineAdaptiveAccuracy", "onlineAccuracyDelta",
          "onlineMlpAccuracy", "onlineMlpDelta", "onlineLate", "onlineLifetimeCoverage", "onlineMajority", "onlineMajorityHelp"]
          .forEach((ref) => this.setText(ref, "—"));
        this.setText("modelHorizon", "—");
        this.setText("onlineLearningStateHelp", "Waiting for live model status");
        if (this.refs.onlineLearningRows) {
          this.refs.onlineLearningRows.innerHTML = '<tr><td colspan="7" class="lm-unavailable">Learning results unavailable</td></tr>';
        }
        this.setText("onlineSource", "MODEL · no persisted tape or completed labels available");
        this.setText("onlineFeatureSource", "MODEL FEATURES · unavailable");
        return;
      }
      const frozen = model.frozen || {};
      const adaptive = model.adaptive || {};
      const sequenceMlp = model.sequence_mlp || {};
      const improvement = model.improvement || {};
      const recorded = model.recorded_events;
      const labels = finiteNumber(model.labeled_samples);
      const pending = model.pending_labels;
      const late = finiteNumber(model.late_labels);
      const pct = (value) => finiteNumber(value) === null ? "—" : `${(Number(value) * 100).toFixed(2)}%`;
      const metric = (value, suffix = "") => finiteNumber(value) === null ? "—" : `${Number(value).toFixed(2)}${suffix}`;
      const deltaPp = finiteNumber(improvement.accuracy_delta_pp);
      this.setText("modelHorizon", model.horizon_ms ? `${model.horizon_ms / 1000}s` : "—");
      this.setText("onlineRecorded", `${displayValue(pending)} pending`);
      this.setText("onlineLabels", displayValue(labels));
      this.setText("onlineLate", displayValue(late));
      this.setText("onlineLifetimeCoverage", labels !== null && late !== null && labels + late > 0
        ? `${pct(labels / (labels + late))} lifetime coverage` : "Awaiting labels");
      this.setText("onlineMajority", pct(model.majority_accuracy));
      this.setText("onlineMajorityHelp", model.majority_class ? `Always predict ${model.majority_class}` : "Waiting for labels");
      this.setText("onlineAdaptiveAccuracy", pct(adaptive.accuracy));
      this.setText("onlineAccuracyDelta", deltaPp === null ? "—" : `${deltaPp >= 0 ? "+" : ""}${deltaPp.toFixed(2)} pp vs uniform`);
      this.setText("onlineMlpAccuracy", pct(sequenceMlp.accuracy));
      const mlpDelta = finiteNumber(improvement.sequence_mlp_accuracy_delta_pp);
      this.setText("onlineMlpDelta", !model.sequence_mlp_comparison_ready || mlpDelta === null
        ? "Different start dates · see matched comparison"
        : `${mlpDelta >= 0 ? "+" : ""}${mlpDelta.toFixed(2)} pp vs linear`);
      this.setText("onlineLearningStateHelp", `${displayValue(labels)} labels scored · ${displayValue(pending)} pending · ${displayValue(recorded)} events persisted`);
      if (this.refs.onlineLearningRows) {
        const rows = [["Frozen baseline · uniform", frozen], ["Adaptive online", adaptive]];
        if (sequenceMlp.samples !== undefined) rows.push(["Sequence MLP · online", sequenceMlp]);
        if (model.regime_prior?.samples !== undefined) rows.push([`Rolling regime prior · ${model.regime_prior_window || 160} labels`, model.regime_prior]);
        const baseRate = model.majority_accuracy;
        if (baseRate !== null && baseRate !== undefined) {
          rows.push(["Class base rate", {
            samples: labels,
            accuracy: baseRate,
            brier: null,
            net_bps: null,
            trades: null,
            win_rate: null,
          }]);
        }
        this.refs.onlineLearningRows.innerHTML = rows.map(([name, metrics]) => `<tr>
          <td>${escapeHtml(name)}</td>
          <td>${escapeHtml(displayValue(metrics.samples))}</td>
          <td>${escapeHtml(pct(metrics.accuracy))}</td>
          <td>${escapeHtml(name === "Class base rate" ? "—" : metric(metrics.brier))}</td>
          <td>${escapeHtml(name === "Class base rate" ? "—" : metric(metrics.net_bps, " bps"))}</td>
          <td>${escapeHtml(name === "Class base rate" ? "—" : displayValue(metrics.trades))}</td>
          <td>${escapeHtml(name === "Class base rate" ? "—" : pct(metrics.win_rate))}</td>
        </tr>`).join("");
      }
      const edge = model.edge_filter || {};
      const architecture = model.architecture || {};
      const executionDelay = finiteNumber(model.entry_execution_delay_ms);
      const labelTarget = model.label_definition || "executable delayed-entry target";
      this.setText("onlineFeatureSource", `LINEAR · ${(model.features || []).join(" · ") || "unavailable"} · PAPER · ${architecture.sequence_mlp || "sequence MLP unavailable"} · target ${escapeHtml(labelTarget)} · delay ${executionDelay === null ? "—" : executionDelay + " ms"} · fee ${displayValue(model.exchange_fee_bps)} bps · spread included · expected-edge gate ${edge.enabled ? `ON ≥ ${displayValue(edge.min_expected_edge_bps)}` : "OFF"}`);
    }

    paperConditionPayload() {
      const latestEvaluation = Array.isArray(this.replay?.evaluations) ? this.replay.evaluations.at(-1) : null;
      return this.replay?.paper?.conditions
        || this.replay?.paper_conditions
        || latestEvaluation?.conditions
        || this.replay?.latest_evaluation
        || this.replay?.latest_conditions
        || this.snapshot?.paper?.conditions
        || this.snapshot?.paper_conditions
        || null;
    }

    liveConditionPayload() {
      return this.status?.live?.conditions
        || this.status?.live_conditions
        || this.status?.last_evaluation
        || null;
    }

    paperPrerequisitePayload() {
      const latestEvaluation = Array.isArray(this.replay?.evaluations) ? this.replay.evaluations.at(-1) : null;
      return this.replay?.paper?.prerequisites
        || this.replay?.paper_prerequisites
        || latestEvaluation?.prerequisites
        || this.snapshot?.paper?.prerequisites
        || this.snapshot?.paper_prerequisites
        || null;
    }

    livePrerequisitePayload() {
      return this.status?.live?.prerequisites
        || this.status?.live_prerequisites
        || this.status?.last_evaluation?.prerequisites
        || this.status?.mandatory_prerequisites?.live
        || null;
    }

    conditionMeta(kind) {
      const latestReplayEvaluation = Array.isArray(this.replay?.evaluations) ? this.replay.evaluations.at(-1) : null;
      const payload = kind === "paper"
        ? (this.replay?.paper || latestReplayEvaluation || this.replay)
        : (this.status?.live || this.status?.last_evaluation || this.status);
      const error = kind === "paper" ? this.errors.replay : this.errors.status;
      const stale = kind === "paper" ? this.replayIsStale() : this.statusIsStale();
      return {
        available: !(kind === "live" && error) && !stale && payload?.stale !== true,
        source: payload?.source || payload?.condition_source || null,
        timestamp: payload?.timestamp_ms ?? payload?.condition_timestamp_ms ?? payload?.latest_condition_time ?? payload?.time,
      };
    }

    renderMandatoryPrerequisites() {
      const target = this.refs.mandatoryPrerequisites;
      if (!target) return;
      const paperMeta = this.conditionMeta("paper");
      const liveMeta = this.conditionMeta("live");
      const rows = combineConditionStreams(
        this.paperPrerequisitePayload(),
        this.livePrerequisitePayload(),
        paperMeta,
        liveMeta,
      ).filter((row) => row.key === "entry_direction");
      if (!rows.length) {
        target.innerHTML = `<tr>
          <td>Directional edge available</td>
          <td><span class="lm-badge unavailable">PAPER · UNAVAILABLE</span></td>
          <td><span class="lm-badge unavailable">LIVE · UNAVAILABLE</span></td>
          <td>The fixed edge model must produce a non-zero direction; this prerequisite cannot be disabled</td>
        </tr>`;
        return;
      }
      target.innerHTML = rows.map((row) => {
        const cell = (kind, condition) => {
          const value = condition || {state: "UNAVAILABLE", source: null, timestamp: null};
          const line = sourceLine(kind, {source: value.source, timestamp_ms: value.timestamp}, {stale: value.state === "UNAVAILABLE"});
          return `<span class="lm-badge ${value.state.toLowerCase()}">${kind.toUpperCase()} · ${value.state}</span><small style="display:block;color:#64748b;margin-top:3px">${escapeHtml(line)}</small>`;
        };
        const requirement = row.paper?.requirement || row.live?.requirement
          || "The fixed edge model must produce a non-zero direction; this prerequisite cannot be disabled";
        return `<tr>
          <td>${escapeHtml(row.label || "Directional edge available")}</td>
          <td>${cell("paper", row.paper)}</td>
          <td>${cell("live", row.live)}</td>
          <td>${escapeHtml(requirement)}</td>
        </tr>`;
      }).join("");
    }

    renderConditions() {
      const target = this.refs.conditions;
      if (!target) return;
      const paperMeta = this.conditionMeta("paper");
      const liveMeta = this.conditionMeta("live");
      const rows = combineConditionStreams(
        this.paperConditionPayload(), this.liveConditionPayload(), paperMeta, liveMeta,
      ).filter((row) => row.key !== "entry_direction");
      if (!rows.length) {
        target.innerHTML = '<tr><td colspan="4" class="lm-unavailable">No backend condition verdicts available</td></tr>';
      } else {
        target.innerHTML = rows.map((row) => {
          const paper = row.paper || {state: "UNAVAILABLE"};
          const live = row.live || {state: "UNAVAILABLE"};
          const statusCell = (kind, condition) => {
            const line = sourceLine(kind, {source: condition.source, timestamp_ms: condition.timestamp}, {stale: condition.state === "UNAVAILABLE"});
            return `<span class="lm-badge ${condition.state.toLowerCase()}">${kind.toUpperCase()} · ${condition.state}</span><small style="display:block;color:#64748b;margin-top:3px">${escapeHtml(line)}</small>`;
          };
          const detail = (kind, condition) => {
            if (!condition || condition.state === "UNAVAILABLE") return null;
            const unit = condition.unit ? ` ${condition.unit}` : "";
            const parts = [];
            if (condition.measured !== undefined && condition.measured !== null && condition.measured !== "") {
              parts.push(`measured ${displayValue(condition.measured)}${unit}`);
            }
            if (condition.threshold !== undefined && condition.threshold !== null && condition.threshold !== "") {
              parts.push(`${condition.operator || "threshold"} ${displayValue(condition.threshold)}${unit}`);
            }
            return parts.length ? `${kind.toUpperCase()} ${parts.join(" · ")}` : null;
          };
          const details = [detail("paper", row.paper), detail("live", row.live)].filter(Boolean);
          return `<tr>
            <td>${escapeHtml(row.label)}</td>
            <td>${statusCell("paper", paper)}</td>
            <td>${statusCell("live", live)}</td>
            <td>${escapeHtml(details.join(" | ") || "UNAVAILABLE")}</td>
          </tr>`;
        }).join("");
      }
      const paperSourcePayload = this.replay?.paper
        || (Array.isArray(this.replay?.evaluations) ? this.replay.evaluations.at(-1) : null)
        || this.replay;
      const liveSourcePayload = this.status?.live || this.status?.last_evaluation || this.status;
      this.setText("paperConditionSource", sourceLine("PAPER", paperSourcePayload, {stale: !paperMeta.available}));
      this.setText("liveConditionSource", sourceLine("LIVE", liveSourcePayload, {stale: !liveMeta.available}));
    }

    renderFixedAssumptions() {
      const target = this.refs.fixedAssumptions;
      if (!target) return;
      const assumptions = this.status?.config?.fixed_assumptions;
      const groups = Array.isArray(assumptions?.groups) ? assumptions.groups : [];
      if (!groups.length) {
        target.innerHTML = '<div class="lm-unavailable">Fixed assumptions unavailable</div>';
        this.setText("fixedAssumptionSource", "FIXED ASSUMPTIONS · source unavailable");
        return;
      }
      const format = (item) => {
        const value = typeof item?.value === "boolean"
          ? (item.value ? "ENABLED" : "DISABLED")
          : displayValue(item?.value);
        return `${value}${item?.unit ? ` ${item.unit}` : ""}`;
      };
      target.innerHTML = `<div class="lm-assumption-groups">${groups.map((group) => `
        <section class="lm-assumption-group" data-assumption-group="${escapeHtml(group.key || "group")}">
          <h4>${escapeHtml(group.label || humanizeKey(group.key))}</h4>
          ${(Array.isArray(group.items) ? group.items : []).map((item) => `<div class="lm-assumption-row" data-assumption-key="${escapeHtml(item.key || "item")}">
            <span>${escapeHtml(item.label || humanizeKey(item.key))}</span>
            <strong>${escapeHtml(format(item))}${item.detail ? `<small class="lm-assumption-detail">${escapeHtml(item.detail)}</small>` : ""}</strong>
          </div>`).join("")}
        </section>`).join("")}</div>`;
      const stale = this.configEnvelopeIsStale();
      this.setText(
        "fixedAssumptionSource",
        `FIXED ASSUMPTIONS · ${stale ? "STALE · " : ""}${assumptions.source || "source unavailable"} · read-only`,
      );
    }

    renderSafeguards() {
      const target = this.refs.safeguards;
      if (!target) return;
      const statusStale = this.statusIsStale();
      const available = !statusStale
        && this.status?.authenticated === true
        && this.status?.safeguards_stale !== true
        && !this.accountIsStale();
      const rawSafeguards = this.status?.safeguards;
      const safeguards = !available ? [] : Array.isArray(rawSafeguards) ? rawSafeguards
        : rawSafeguards && typeof rawSafeguards === "object"
          ? Object.entries(rawSafeguards).map(([key, value]) => ({key, ...(value || {})}))
          : [];
      if (!safeguards.length) {
        target.innerHTML = '<div class="lm-unavailable">UNAVAILABLE</div>';
      } else {
        target.innerHTML = safeguards.map((safeguard, index) => {
          const raw = String(safeguard?.state || safeguard?.status || "UNAVAILABLE").toUpperCase();
          const state = ["PASS", "WAITING", "BLOCKED", "UNAVAILABLE"].includes(raw) ? raw : "UNAVAILABLE";
          const label = safeguard?.label || safeguard?.name || (safeguard?.key ? humanizeKey(safeguard.key) : `Safeguard ${index + 1}`);
          return `<div class="lm-safeguard"><div><strong>${escapeHtml(label)}</strong><small>${escapeHtml(safeguard?.detail || safeguard?.reason || "Detail unavailable")}</small></div><span class="lm-badge ${state.toLowerCase()}">${state}</span></div>`;
        }).join("");
      }
      this.setText(
        "safeguardSource",
        `${sourceLine("LIVE SAFEGUARDS", this.status?.safeguards_meta || this.status, {stale: !available})}${this.statusLoading ? " · UPDATING · retained safeguards withheld" : ""}`,
      );
    }

    renderLiveControls() {
      const target = this.refs.liveControls;
      const controls = configConditions(this.status);
      if (!target) return;
      if (!controls.length) {
        target.innerHTML = '<div class="lm-unavailable">Authenticated configuration unavailable</div>';
        return;
      }
      target.innerHTML = controls.map((condition) => {
        const key = String(condition.key || condition.id);
        const threshold = condition.threshold && typeof condition.threshold === "object"
          ? condition.threshold
          : {value: condition.threshold, min: condition.min, max: condition.max, step: condition.step, unit: condition.unit};
        const thresholdValue = finiteNumber(threshold.value);
        const editableThreshold = condition.editable_threshold === true && thresholdValue !== null;
        const attributes = [
          thresholdValue !== null ? `value="${escapeHtml(thresholdValue)}"` : "",
          finiteNumber(threshold.min) !== null ? `min="${escapeHtml(threshold.min)}"` : "",
          finiteNumber(threshold.max) !== null ? `max="${escapeHtml(threshold.max)}"` : "",
          finiteNumber(threshold.step) !== null ? `step="${escapeHtml(threshold.step)}"` : "",
        ].filter(Boolean).join(" ");
        return `<label class="lm-control-row" data-condition-key="${escapeHtml(key)}">
          <span>${escapeHtml(condition.label || condition.name || humanizeKey(key))}</span>
          <input type="checkbox" data-live-condition-enabled="${escapeHtml(key)}" ${condition.enabled === true ? "checked" : ""} disabled>
          <span class="lm-threshold">${editableThreshold
            ? `<input type="number" aria-label="${escapeHtml(condition.label || key)} threshold" data-live-condition-threshold="${escapeHtml(key)}" ${attributes} disabled> ${escapeHtml(threshold.unit || "")}`
            : escapeHtml(thresholdValue === null ? "Threshold unavailable" : `${thresholdValue}${threshold.unit ? ` ${threshold.unit}` : ""}`)}
          </span>
        </label>`;
      }).join("");
    }

    syncLiveControlAccess() {
      const statusAuthenticated = this.status?.authenticated === true;
      const statusStale = this.configEnvelopeIsStale();
      const authenticated = statusAuthenticated && !statusStale;
      const tokenAvailable = Boolean(this.tokenProvider());
      if ((!authenticated || !tokenAvailable) && this.liveUnlocked) {
        this.liveUnlocked = false;
        this.draftDirty = false;
        this.renderLiveControls();
      }
      const editable = authenticated && tokenAvailable && this.liveUnlocked;
      this.setText("executionLockStatus", "LOCKED");
      this.setText("executionLockHelp", "Shadow/paper only · no live order submitter or arm route");
      this.refs.liveControls?.querySelectorAll?.("input").forEach((input) => { input.disabled = !editable; });
      if (this.refs.saveLive) this.refs.saveLive.disabled = !editable;
      if (this.refs.unlockLive) {
        this.refs.unlockLive.disabled = !authenticated || !tokenAvailable;
        this.refs.unlockLive.checked = editable;
      }
      let badge = "READ-ONLY · NOT AUTHENTICATED";
      let message = "READ-ONLY · authenticated bot status unavailable";
      if (statusAuthenticated && statusStale) {
        badge = "READ-ONLY · STATUS STALE";
        message = this.statusLoading
          ? "READ-ONLY · authenticated status update in progress"
          : "READ-ONLY · authenticated status source is stale";
      } else if (authenticated && !tokenAvailable) {
        badge = "READ-ONLY · TERMINAL LOCKED";
        message = "READ-ONLY · unlock the authenticated terminal first";
      } else if (authenticated && tokenAvailable && !this.liveUnlocked) {
        badge = "READ-ONLY · UNLOCK TO EDIT";
        message = "READ-ONLY · unlock shared evaluator threshold/toggle edits";
      } else if (editable) {
        badge = "EVALUATOR SETTINGS EDITING";
        message = "Editing PAPER/LIVE shared evaluator settings · live execution remains locked";
      }
      this.setText("accessBadge", badge);
      this.setText("liveMessage", this.errors.config ? `SAVE FAILED · ${this.errors.config}` : message);
      if (this.refs.accessBadge?.classList) this.refs.accessBadge.classList.toggle("editing", editable);
    }

    collectLiveConfig() {
      const conditions = [];
      this.refs.liveControls?.querySelectorAll?.("[data-condition-key]").forEach((row) => {
        const key = row.getAttribute("data-condition-key");
        const toggle = row.querySelector(`[data-live-condition-enabled="${typeof CSS !== "undefined" && CSS.escape ? CSS.escape(key) : key}"]`);
        const input = row.querySelector(`[data-live-condition-threshold="${typeof CSS !== "undefined" && CSS.escape ? CSS.escape(key) : key}"]`);
        const condition = {key, enabled: toggle?.checked === true};
        if (input) {
          const threshold = finiteNumber(input.value);
          if (threshold === null) throw new Error(`${humanizeKey(key)} threshold is required`);
          const minimum = finiteNumber(input.min);
          const maximum = finiteNumber(input.max);
          if (minimum !== null && threshold < minimum) throw new Error(`${humanizeKey(key)} threshold is below ${minimum}`);
          if (maximum !== null && threshold > maximum) throw new Error(`${humanizeKey(key)} threshold exceeds ${maximum}`);
          condition.threshold = threshold;
        }
        conditions.push(condition);
      });
      return {conditions};
    }

    async saveLiveConfig() {
      this.errors.config = null;
      if (this.status?.authenticated !== true || this.configEnvelopeIsStale()) throw new Error("Authenticated Lighter status is required and must be fresh");
      const token = this.tokenProvider();
      if (!token) throw new Error("Unlock the authenticated terminal first");
      if (!this.liveUnlocked) throw new Error("Explicitly unlock evaluator setting edits first");
      const payload = this.collectLiveConfig();
      const confirmed = this.confirmImpl("Save these shared microstructure evaluator settings? This does not enable live execution or place an order.");
      if (!confirmed) return false;
      try {
        const result = await this.requestJson(this.endpoints.config, {
          method: "POST",
          headers: {Authorization: `Bearer ${token}`},
          body: payload,
          timeoutMs: 15000,
        });
        if (result.config && typeof result.config === "object") {
          this.status = {...(this.status || {}), config: result.config, authenticated: true};
        }
        this.liveUnlocked = false;
        this.draftDirty = false;
        if (this.refs.unlockLive) this.refs.unlockLive.checked = false;
        this.errors.config = null;
        this.renderLiveControls();
        this.syncLiveControlAccess();
        await this.rerunReplay({invalidateCurrent: true});
        return true;
      } catch (error) {
        this.errors.config = error?.message || String(error);
        this.renderErrors();
        this.syncLiveControlAccess();
        throw error;
      }
    }

    startPolling() {
      if (this.pollTimer) return;
      this.pollTimer = setInterval(() => {
        if (this.active && !root.document?.hidden && !this.refreshing && !this.intervalChartController) {
          this.refresh({
            includeReplay: false,
            background: true,
            includeChart: this.chartIsStale() || this.wallNow() >=
              (this.bars.at(-1)?.time + INTERVAL_SECONDS[this.interval]) * 1000,
            includeAccount: true,
            includeMarket: false,
            retryCritical: false,
          });
        }
      }, this.pollIntervalMs);
    }

    freshnessSignature() {
      return [
        this.accountLoading, this.accountIsStale(),
        this.chartLoading, this.chartIsStale(),
        this.snapshotLoading, this.snapshotIsStale(),
        this.statusLoading, this.statusIsStale(), this.configEnvelopeIsStale(),
        this.replayLoading, this.replayIsStale(),
        Boolean(this.tokenProvider()), this.liveUnlocked,
      ].map((value) => value ? "1" : "0").join("");
    }

    renderFreshnessState(options = {}) {
      if (!this.mounted) return false;
      this.renderModelClock();
      const signature = this.freshnessSignature();
      if (options.force !== true && signature === this.lastFreshnessSignature) return false;
      this.renderAccount();
      this.renderChartMeta();
      this.renderMarket();
      this.renderReplay();
      this.renderEntrySignalMarkers();
      this.renderMandatoryPrerequisites();
      this.renderConditions();
      this.renderFixedAssumptions();
      this.renderSafeguards();
      this.syncLiveControlAccess();
      this.lastFreshnessSignature = this.freshnessSignature();
      return true;
    }

    startFreshnessTimer() {
      if (this.freshnessTimer || this.options.autoFreshness === false) return;
      this.freshnessTimer = setInterval(() => {
        if (this.active) this.renderFreshnessState();
      }, this.freshnessIntervalMs);
    }

    stopFreshnessTimer() {
      if (!this.freshnessTimer) return;
      clearInterval(this.freshnessTimer);
      this.freshnessTimer = null;
    }

    stopPolling() {
      if (!this.pollTimer) return;
      clearInterval(this.pollTimer);
      this.pollTimer = null;
    }

    startMarketPolling() {
      if (this.marketPollTimer) return;
      this.inspector.start();
      this.marketPollTimer = setInterval(() => {
        if (this.active && !root.document?.hidden && !this.fullRefreshOwnsMarket && !this.marketRefreshPromise) {
          this.refreshMarket().catch(() => false);
        }
      }, this.marketPollIntervalMs);
    }

    stopMarketPolling() {
      this.inspector?.stop();
      if (this.marketPollTimer) clearInterval(this.marketPollTimer);
      this.marketPollTimer = null;
      this.cancelMarketRefresh();
    }

    cancelRefresh() {
      this.refreshController?.abort?.();
      this.intervalChartController?.abort?.();
      this.replayController?.abort?.();
      this.cancelMarketRefresh();
      this.chartRequest += 1;
    }

    async onTabActivated() {
      this.mount();
      const activation = ++this.activationSequence;
      this.active = true;
      this.stopPolling();
      this.stopMarketPolling();
      const includeReplay = !this.completedReplayAvailable();
      this.beginReadinessCycle({includeReplay});
      this.startFreshnessTimer();
      if (this.refreshPromise) {
        this.cancelRefresh();
        await this.refreshPromise.catch(() => false);
        if (this.active && activation === this.activationSequence) this.markCriticalDataLoading({includeReplay});
      }
      if (!this.active || activation !== this.activationSequence) return false;
      root.TerminalCommon?.revealChartSection?.(this.refs.terminal);
      this.ensureChart();
      this.resizeChart();
      // Paint the account, candles, and book before the paper replay. The
      // replay holds the single API worker long enough that a parallel
      // snapshot or account read misses its freshness limit and the cards
      // stay blank.
      const marketPollingEnabled = this.options.autoMarketPoll === true
        || (this.options.autoMarketPoll !== false && this.options.autoPoll !== false);
      if (marketPollingEnabled) this.startMarketPolling();
      const result = await this.refresh({
        includeReplay: false,
        includeChart: true,
        includeAccount: true,
        includeMarket: true,
      });
      if (this.active && activation === this.activationSequence) {
        if (this.options.autoPoll !== false) this.startPolling();
      }
      if (!includeReplay || !this.active || activation !== this.activationSequence
          || this.intervalChangePending || this.replayRecoveryPending) return result;
      const replayController = typeof AbortController !== "undefined" ? new AbortController() : null;
      this.replayController = replayController;
      let replayOk = false;
      try {
        const payload = await this.replayRequest({signal: replayController?.signal || null});
        if (replayController?.signal?.aborted || !this.active || activation !== this.activationSequence) return result;
        if (!this.completedReplayAvailable(payload)) {
          throw new Error("Replay response did not contain a completed replay");
        }
        this.replay = payload;
        this.replayRecoveryPending = false;
        this.replayInvalidatedByConfig = false;
        this.errors.replay = null;
        replayOk = true;
      } catch (error) {
        if (replayController?.signal?.aborted || !this.active) return result;
        this.errors.replay = error?.message || String(error || "Unavailable");
        // Retry the initial replay once after the next healthy refresh.
        // A failed explicit rerun keeps its previous results and error.
        this.replayRecoveryPending = !this.completedReplayAvailable();
      } finally {
        if (this.replayController === replayController) {
          this.replayController = null;
          this.replayLoading = false;
          this.renderAll();
        }
      }
      return result && replayOk;
    }

    onTabDeactivated() {
      this.active = false;
      this.activationSequence += 1;
      this.intervalChangeSequence += 1;
      this.intervalChangePending = false;
      this.captureChartRange();
      this.stopPolling();
      this.stopMarketPolling();
      this.stopFreshnessTimer();
      this.cancelRefresh();
    }

    destroy() {
      this.active = false;
      this.activationSequence += 1;
      this.intervalChangeSequence += 1;
      this.intervalChangePending = false;
      this.stopPolling();
      this.stopMarketPolling();
      this.stopFreshnessTimer();
      this.cancelRefresh();
      this.inspector?.destroy();
      this.resizeObserver?.disconnect?.();
      this.resizeObserver = null;
      this.chart?.remove?.();
      this.chart = null;
      this.entryMarkers = [];
      this.externalEntryMarkers = [];
      this.entryMarkerPrimitive = null;
      this.host.replaceChildren?.();
      this.mounted = false;
      this.refs = {};
    }
  }

  function createLighterMicroTab(host, options = {}) {
    const element = typeof host === "string" ? root.document?.querySelector?.(host) : host;
    if (!element) throw new Error("Lighter micro tab host not found");
    return new LighterMicroTab(element, options).mount();
  }

  function autoMount() {
    const document = root.document;
    if (!document?.querySelectorAll) return;
    const hosts = Array.from(document.querySelectorAll("[data-lighter-micro-tab]"));
    const fallback = document.getElementById?.("tabContentLighterMicro");
    if (fallback && !hosts.includes(fallback)) hosts.push(fallback);
    hosts.forEach((host) => {
      if (host.dataset?.lighterMicroMounted === "true") return;
      const instance = createLighterMicroTab(host);
      host.lighterMicroTab = instance;
      if (!root.lighterMicroEngine) root.lighterMicroEngine = instance;
      if (host.style?.display !== "none" && host.dataset?.microAutoActivate !== "false") {
        instance.onTabActivated().catch((error) => {
          instance.errors.snapshot = error?.message || String(error);
          instance.renderAll();
        });
      }
    });
  }

  if (root.document) {
    if (root.document.readyState === "loading") root.document.addEventListener("DOMContentLoaded", autoMount);
    else autoMount();
  }

  return {
    LighterMicroTab,
    createLighterMicroTab,
    DEFAULT_ENDPOINTS,
    utils: {
      finiteNumber,
      timestampMilliseconds,
      formatKstDateTime,
      displayValue,
      normalizeBook,
      deriveBookMetrics,
      conditionState,
      normalizeConditionCollection,
      combineConditionStreams,
      normalizeReplayCounts,
      normalizeCandleBars,
      movingAverageSeries,
      accountUnrealizedPnl,
      accountPayloadUsable,
      sourceTimestampMilliseconds,
      sourceAgeMilliseconds,
      payloadStaleByAge,
      accountAgeMilliseconds,
      accountPayloadStale,
      chartPayloadStale,
      entrySignalTimestampSeconds,
      entrySignalSide,
      containingCandleTime,
      replayEntrySignalMarkers,
      usdDisplay,
      validChartInterval,
      sourceLine,
      apiPrefixFromLocation,
    },
  };
});
