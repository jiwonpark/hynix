(function (root, factory) {
  const instance = factory();
  if (typeof module === "object" && module.exports) module.exports = instance;
  if (root) root.upbitArbTab = instance;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const STORAGE_KEY = "skhynix_upbit_arb_cfg_v1";
  const VALID_PLAYBOOKS = ["ALL", "TRANSFER_SQUEEZE", "INVENTORY_BURST"];
  const DEFAULT_CFG = Object.freeze({
    trade_size_usd: 1000,
    min_net_pct: 0.80,
    include_krw_to_usdt: true,
    binance_spot_fee_bps: 10.0,
    upbit_spot_fee_bps: 5.0,
    use_max_withdraw_fee: true,
    max_withdraw_fee_usd: 3.0,
    use_min_vol_krw_b: false,
    min_vol_krw_b: 0.5,
    require_hedge_venue: false,
    playbook_filter: "ALL",
    max_fut_basis_pct: -1.0,
    max_funding_8h_pct: -0.05,
    show_blocked: true,
    chime_enabled: true,
  });

  function esc(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function clamp(num, lo, hi, fallback) {
    const v = Number(num);
    if (!Number.isFinite(v)) return fallback;
    return Math.max(lo, Math.min(hi, v));
  }

  function normalizeConfig(raw) {
    const src = raw && typeof raw === "object" ? raw : {};
    const pfRaw = String(src.playbook_filter || DEFAULT_CFG.playbook_filter).toUpperCase().trim();
    const playbook_filter = VALID_PLAYBOOKS.includes(pfRaw) ? pfRaw : DEFAULT_CFG.playbook_filter;
    return {
      trade_size_usd: clamp(src.trade_size_usd, 50, 50000, DEFAULT_CFG.trade_size_usd),
      min_net_pct: clamp(src.min_net_pct, 0, 50, DEFAULT_CFG.min_net_pct),
      include_krw_to_usdt: src.include_krw_to_usdt !== undefined ? Boolean(src.include_krw_to_usdt) : DEFAULT_CFG.include_krw_to_usdt,
      binance_spot_fee_bps: clamp(src.binance_spot_fee_bps, 0, 50, DEFAULT_CFG.binance_spot_fee_bps),
      upbit_spot_fee_bps: clamp(src.upbit_spot_fee_bps, 0, 25, DEFAULT_CFG.upbit_spot_fee_bps),
      use_max_withdraw_fee: src.use_max_withdraw_fee !== undefined ? Boolean(src.use_max_withdraw_fee) : DEFAULT_CFG.use_max_withdraw_fee,
      max_withdraw_fee_usd: clamp(src.max_withdraw_fee_usd, 0, 100, DEFAULT_CFG.max_withdraw_fee_usd),
      use_min_vol_krw_b: src.use_min_vol_krw_b !== undefined ? Boolean(src.use_min_vol_krw_b) : DEFAULT_CFG.use_min_vol_krw_b,
      min_vol_krw_b: clamp(src.min_vol_krw_b, 0, 1000, DEFAULT_CFG.min_vol_krw_b),
      require_hedge_venue: src.require_hedge_venue !== undefined ? Boolean(src.require_hedge_venue) : DEFAULT_CFG.require_hedge_venue,
      playbook_filter,
      max_fut_basis_pct: clamp(src.max_fut_basis_pct, -20.0, 5.0, DEFAULT_CFG.max_fut_basis_pct),
      max_funding_8h_pct: clamp(src.max_funding_8h_pct, -5.0, 1.0, DEFAULT_CFG.max_funding_8h_pct),
      show_blocked: src.show_blocked !== undefined ? Boolean(src.show_blocked) : DEFAULT_CFG.show_blocked,
      chime_enabled: src.chime_enabled !== undefined ? Boolean(src.chime_enabled) : DEFAULT_CFG.chime_enabled,
    };
  }

  function loadStoredConfig() {
    try {
      if (typeof localStorage === "undefined") return normalizeConfig(DEFAULT_CFG);
      const saved = localStorage.getItem(STORAGE_KEY);
      if (!saved) return normalizeConfig(DEFAULT_CFG);
      return normalizeConfig(JSON.parse(saved));
    } catch (error) {
      return normalizeConfig(DEFAULT_CFG);
    }
  }

  function saveStoredConfig(cfg) {
    try {
      if (typeof localStorage !== "undefined") {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(cfg));
      }
    } catch (error) {}
  }

  function fmtSignedPct(val, digits = 2) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "—";
    return `${n > 0 ? "+" : ""}${n.toFixed(digits)}%`;
  }

  function fmtSignedUsd(val) {
    const n = Number(val);
    if (!Number.isFinite(n)) return "—";
    return `${n >= 0 ? "+" : "-"}$${Math.abs(n).toFixed(2)}`;
  }

  function fmtDuration(sec) {
    const s = Math.max(0, Math.round(Number(sec) || 0));
    if (s < 60) return `${s}s`;
    const m = Math.floor(s / 60);
    const rem = s % 60;
    if (m < 60) return `${m}m ${rem}s`;
    const h = Math.floor(m / 60);
    return `${h}h ${m % 60}m`;
  }

  function fmtAge(ms) {
    const n = Number(ms);
    if (!Number.isFinite(n) || n < 0) return "warming up";
    if (n < 1000) return "just now";
    if (n < 60000) return `${Math.round(n / 1000)}s ago`;
    return `${Math.round(n / 60000)}m ago`;
  }

  function buildQueryParams(cfg) {
    const params = new URLSearchParams({
      trade_size_usd: String(cfg.trade_size_usd),
      min_net_pct: String(cfg.min_net_pct),
      include_krw_to_usdt: String(cfg.include_krw_to_usdt),
      binance_spot_fee_bps: String(cfg.binance_spot_fee_bps),
      upbit_spot_fee_bps: String(cfg.upbit_spot_fee_bps),
      use_max_withdraw_fee: String(cfg.use_max_withdraw_fee),
      max_withdraw_fee_usd: String(cfg.max_withdraw_fee_usd),
      use_min_vol_krw_b: String(cfg.use_min_vol_krw_b),
      min_vol_krw_b: String(cfg.min_vol_krw_b),
      require_hedge_venue: String(cfg.require_hedge_venue),
      playbook_filter: String(cfg.playbook_filter || "ALL"),
      max_fut_basis_pct: String(cfg.max_fut_basis_pct),
      max_funding_8h_pct: String(cfg.max_funding_8h_pct),
      show_blocked: String(cfg.show_blocked),
      limit: "40",
    });
    return params.toString();
  }

  function playbookBadgeHtml(emp) {
    if (!emp || typeof emp !== "object") return `<span class="uab-pill muted">—</span>`;
    const pb = String(emp.playbook || "UNCLASSIFIED");
    const tip = esc(emp.rationale || "");
    const surv = emp.empirical_survival_120s_pct !== null && emp.empirical_survival_120s_pct !== undefined
      ? ` ${Math.round(Number(emp.empirical_survival_120s_pct))}% ≥2m`
      : "";
    if (pb === "TRANSFER_SQUEEZE") {
      return `<span class="uab-pill good" title="${tip}">TRANSFER SQUEEZE${surv}</span>`;
    }
    if (pb === "INVENTORY_BURST") {
      return `<span class="uab-pill wait" title="${tip}">INVENTORY ONLY${surv}</span>`;
    }
    return `<span class="uab-pill muted" title="${tip}">NO PERP DATA</span>`;
  }

  function hedgeBadgeHtml(venue, funding8h, futBasisPct) {
    let cls = "uab-pill muted";
    let label = "NO HEDGE";
    if (venue === "LIGHTER_0BP") {
      cls = "uab-pill good";
      label = "LIGHTER 0bp";
    } else if (venue === "BINANCE_FUT") {
      cls = "uab-pill info";
      label = "BN FUT";
    }
    let frHtml = "";
    if (funding8h !== null && funding8h !== undefined && funding8h !== "" && Number.isFinite(Number(funding8h))) {
      const fr = Number(funding8h);
      const warn = fr <= -0.05 ? " warn" : "";
      frHtml = ` <span class="uab-fr${warn}" title="Binance Futures 8h funding rate">${fr > 0 ? "+" : ""}${fr.toFixed(3)}%/8h</span>`;
    }
    let basisHtml = "";
    if (futBasisPct !== null && futBasisPct !== undefined && futBasisPct !== "" && Number.isFinite(Number(futBasisPct))) {
      const b = Number(futBasisPct);
      const signed = `${b >= 0 ? "+" : ""}${b.toFixed(1)}%`;
      if (b <= -1.0) {
        basisHtml = ` <span class="uab-pill bad" title="Backwardated Binance Futures vs Spot (${b.toFixed(2)}%) — shorting perp locks in basis loss; spot-only transit risk or spot-margin hedge">${signed} basis</span>`;
      } else if (b >= 1.0) {
        basisHtml = ` <span class="uab-pill good" title="Contango Binance Futures vs Spot (${signed}) — favorable short-perp hedge tailwind">${signed} basis</span>`;
      } else if (Math.abs(b) < 0.5) {
        basisHtml = ` <span class="uab-pill good" title="Clean futures basis (${b.toFixed(2)}%) — perp-hedgeable without large basis drag">clean ${signed}</span>`;
      } else {
        basisHtml = ` <span class="uab-pill wait" title="Moderate futures basis vs Spot (${b.toFixed(2)}%)">${signed} basis</span>`;
      }
    }
    return `<span class="${cls}">${label}</span>${venue==="LIGHTER_0BP" && (frHtml || basisHtml)?" · Binance":""}${frHtml}${basisHtml}`;
  }

  function condPillHtml(status, label) {
    const st = String(status || "WAITING");
    const cls = st === "PASS" ? "good" : st === "OFF" ? "muted" : st === "BLOCKED" || st === "UNAVAILABLE" ? "bad" : "wait";
    return `<span class="uab-pill ${cls}">${esc(label)}: ${esc(st)}</span>`;
  }

  function playAlertChime() {
    try {
      if (typeof window === "undefined") return false;
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return false;
      const ctx = new AudioCtx();
      const notes = [659.25, 880.0, 1174.66];
      notes.forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.value = freq;
        const t0 = ctx.currentTime + idx * 0.11;
        gain.gain.setValueAtTime(0.0001, t0);
        gain.gain.exponentialRampToValueAtTime(0.14, t0 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.32);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(t0);
        osc.stop(t0 + 0.34);
      });
      setTimeout(() => { try { ctx.close(); } catch (e) {} }, 1200);
      return true;
    } catch (error) {
      return false;
    }
  }

  const trialNames = {four:"Four pairs", basket:"Broad basket", rotation:"Rotation", basket_rotation:"Basket + rotation", transfer:"Transfer loop", sequential:"All-in transfer"};
  const trialColors = {four:"#2563eb", basket:"#0f766e", rotation:"#9333bf", basket_rotation:"#c2500a", transfer:"#be185d", sequential:"#03687b"};
  const trialKeys = t=>Object.keys(trialNames).filter(k=>t[k]);
  const trackerNames = {...trialNames, standalone:"Original · $1k quotes"};
  const trackerStorage = "kimchi.carry.method";
  function storedMethod() {
    try {
      const key = localStorage.getItem(trackerStorage);
      if (Object.hasOwn(trackerNames, key)) return key;
    } catch (_) {}
    return "four";
  }

  function accountCards(accounts, stale, method) {
    const {upbit=accounts.spot, hedge, combined} = accounts;
    const money = n => Number.isFinite(n) ? "$" + n.toFixed(2) : "—";
    const pnl = n => Number.isFinite(n) ? fmtSignedUsd(n) : "—";
    const equity = n => stale ? "Stale" : money(n);
    return `<div class="uab-carry-accts">
      <div class="uab-carry-acct upbit">
        <div class="uab-carry-acct-title">${accounts.spot?"Upbit + Binance":"Upbit"} spot <span class="uab-pill info">Long</span></div>
        <div class="uab-carry-acct-eq">${equity(upbit.equity_usd)}</div>
        <div class="uab-carry-acct-rows">Cash ${money(upbit.cash_usd)} · Spot ${equity(upbit.spot_value_usd)}<br>
          P&amp;L ${stale ? "—" : pnl(upbit.pnl_usd)} · Fees ${money(upbit.fees_usd)}</div>
      </div>
      <div class="uab-carry-acct hedge">
        <div class="uab-carry-acct-title">${accounts.spot?"Binance":"Lighter / Binance"} perpetual <span class="uab-pill info">Short</span></div>
        <div class="uab-carry-acct-eq">${equity(hedge.equity_usd)}</div>
        <div class="uab-carry-acct-rows">Free ${money(hedge.free_collateral_usd)} · Margin ${money(hedge.margin_used_usd)}<br>
          P&amp;L ${stale ? "—" : pnl(hedge.pnl_usd)} · Funding ${pnl(hedge.funding_usd)} · Min margin ${stale || !Number.isFinite(hedge.min_margin_ratio_pct) ? "—" : hedge.min_margin_ratio_pct.toFixed(1)+"%"}</div>
      </div>
      <div class="uab-carry-acct total">
        <div class="uab-carry-acct-title">Combined equity <span class="uab-pill good">Paper only</span></div>
        <div class="uab-carry-acct-eq">${equity(combined.equity_usd)}
          <span class="uab-sub">${stale || !Number.isFinite(combined.pnl_pct) ? "" : fmtSignedPct(combined.pnl_pct, 3)}</span></div>
        <div class="uab-carry-acct-rows">
          <strong>Net if closed ${stale ? "—" : pnl(combined.net_if_closed_usd)}</strong> · Est. exit fees ${stale ? "—" : money(combined.est_close_fees_usd)}<br>
          Realized ${pnl(combined.realized_pnl_usd)} · Unrealized ${stale ? "—" : pnl(combined.unrealized_pnl_usd)}<br>
          Open ${combined.open_positions_count ?? "—"} · ${method==="sequential"?"Settled legs":accounts.spot?"Settled cycles":"Closed"} ${combined.closed_trades_count ?? "—"} · Win rate ${Number.isFinite(combined.win_rate_pct) ? combined.win_rate_pct.toFixed(1)+"%" : "—"}
        </div>
      </div>
    </div>`;
  }

  function comparisonPlot(curve) {
    if (!curve || curve.length < 2 || curve[0][0] === curve[curve.length - 1][0]) {
      return '<p class="uab-sub">Waiting for a second fully priced scan…</p>';
    }
    const start = curve[0][0], end = curve[curve.length - 1][0];
    const values = curve.flatMap(p => p.slice(1));
    const low = Math.min(-0.01, ...values), high = Math.max(0.01, ...values);
    const x = ts => 73 + (ts - start) * 429 / (end - start);
    const y = n => 18 + (high - n) * 146 / (high - low);
    const kst = ts => new Date(ts + 32400000).toISOString().slice(11, 19);
    const line = (i, color) => {
      const last = curve[curve.length - 1][i];
      const points = curve.map(p => `${x(p[0])},${y(p[i])}`).join(" ");
      return `<polyline points="${points}" stroke="${color}" fill="none" stroke-width="1.8" stroke-linejoin="round"/>
        <circle cx="${x(end)}" cy="${y(last)}" r="3" fill="${color}"/>`;
    };
    return `<svg viewBox="0 0 520 202" role="img" aria-label="Estimated net dollar P&L over the last ${fmtDuration((end - start)/1000)}" style="width:100%;display:block">
      ${[high,(high + low)/2,low].map(n => `<line x1="73" x2="502" y1="${y(n)}" y2="${y(n)}" stroke="#e2e8f0"/><text x="64" y="${y(n)+4}" text-anchor="end">${fmtSignedUsd(n)}</text>`).join("")}
      <line x1="73" x2="502" y1="${y(0)}" y2="${y(0)}" stroke="#94a3b8" stroke-dasharray="4 4"/>
      ${Object.values(trialColors).slice(0,curve[0].length-1).map((color,i)=>line(i+1,color)).join("")}
      <text x="73" y="190">${kst(start)}</text><text x="502" y="190" text-anchor="end">${kst(end)} KST</text>
      </svg>`;
  }

  function comparisonSummary(t) {
    const keys = trialKeys(t), names = trialNames, colors = trialColors;
    const changes = t.matched?.changes;
    const ranked = changes && keys.every(k=>Number.isFinite(changes[k])) ?
      [...keys].sort((a,b)=>changes[b]-changes[a]) : [];
    const delta = t.net_difference_usd;
    const basketDelta = ranked.length && t.basket_rotation ? changes.basket_rotation-changes.basket : null;
    const stale = [...new Set(keys.flatMap(k=>t[k].stale_symbols))];
    const pending = !!(t.transfer?.active.length || t.sequential?.active.length);
    const warning = t.transfer_error || t.sequential_error;
    const diff = warning ? esc(warning) : pending && !t.sequential ? "In transit · ranking paused" : stale.length ? `Missing books or settlements · ${esc(stale.join(", "))}` :
      t.rotation ? (!ranked.length ? "Awaiting matched quotes" : changes[ranked[0]]-changes[ranked[1]] < .005 ?
        "Leaders within one cent" : `${names[ranked[0]]} leads by $${(changes[ranked[0]]-changes[ranked[1]]).toFixed(2)}`) :
      Math.abs(delta) < .005 ? "Level to the nearest cent" :
      `${delta > 0 ? "Basket" : "Four pairs"} ahead by $${Math.abs(delta).toFixed(2)}`;
    const row = (label, get) => `<tr><td>${label}</td>${keys.map(k =>
      `<td class="uab-num">${get(t[k], t[k].accounts.combined,k)}</td>`).join("")}</tr>`;
    const rate = (n,total=t.spike_count) => `${n} / ${total}${total ? ` · ${(100*n/total).toFixed(0)}%` : ""}`;
    const usd = (v, precision = 2) => {
      if (!Number.isFinite(v)) return "—";
      const n = Number(v.toFixed(precision));
      const signed = `${n < 0 ? "−" : n > 0 ? "+" : ""}$${Math.abs(n).toFixed(precision)}`;
      return `<span class="${n < 0 ? "uab-neg" : n > 0 ? "uab-pos" : ""}">${precision === 2 ? fmtSignedUsd(n) : signed}</span>`;
    };
    return `<h3><span>Inventory Carry · Forward comparison</span><span class="uab-badge-ro">PAPER ONLY · $1,000 EACH</span></h3>
      <div class="uab-sub">$500 spot · $500 short collateral at 1× · Four pairs and basket since ${esc(t.started_at_kst)}
      ${t.rotation ? ` · Rotation since ${esc(t.rotation.started_at_kst)}` : ""}
      ${t.basket_rotation ? ` · Basket + rotation since ${esc(t.basket_rotation.started_at_kst)}` : ""}
      ${t.transfer ? ` · Transfer loop since ${esc(t.transfer.started_at_kst)}` : ""}
      ${t.sequential ? ` · All-in transfer since ${esc(t.sequential.started_at_kst)}` : ""}</div>
      <div class="uab-trial-grid">
        <div class="uab-table-wrap"><table class="uab-table" id="uabTrialScore"><thead><tr><th>Since each start</th>${keys.map(k=>`<th class="uab-num"><button type="button" class="uab-method-link" style="color:${colors[k]}" data-view-method="${k}" title="Open ${names[k]} in the tracker">${names[k]} ↓</button></th>`).join("")}</tr></thead>
        <tbody>
          ${row("P&amp;L if closed", a => a.stale_symbols.length ? "Stale" : a.active?.length ? "In transit" : usd(a.net_if_closed_usd))}
          ${row("At $1,000 quotes", a => usd(a.exit_pricing?.fixed_net_usd))}
          ${row("Exit sizing impact", a => usd(a.exit_pricing?.delta_usd, 4))}
          ${t.rotation ? row(t.sequential?"<strong>Same period · marked</strong>":"<strong>Same period P&amp;L</strong>", (_,c,k)=>usd(changes?.[k])) : ""}
          ${row("Realized P&amp;L", (_, c) => usd(c.realized_pnl_usd))}
          ${row("Max drawdown", a => `${a.max_dd_pct.toFixed(3)}%`)}
          ${row("Open / closed", a => `${a.open_positions.length} / ${a.closed}`)}
          ${row("Win rate", (a, c) => a.closed ? `${c.win_rate_pct}%` : "—")}
          ${row("Signals / fills", a => `${a.signal_count} / ${a.fills}`)}
          ${row("Spikes covered", (a,c,k) => ["transfer","sequential"].includes(k) ? "—" : rate(a.covered,a.spike_count))}
          ${row("Spikes captured", (a,c,k) => ["transfer","sequential"].includes(k) ? "—" : rate(a.captured,a.spike_count))}
          ${row("Used now / avg", a => `${a.utilization_pct.toFixed(1)}% / ${a.mean_utilization_pct.toFixed(1)}%`)}
          ${row("Fees / funding", (_, c) => `$${c.total_fees_usd.toFixed(3)} / ${c.total_funding_usd.toFixed(3)}`)}
        </tbody></table></div>
        <div class="uab-trial-plot">
          <strong>${diff}${t.sequential && pending && ranked.length?" · estimated":""}</strong>
          <div class="uab-sub">${t.sequential?"Change in marked P&amp;L after estimated exit fees":"Change in net P&amp;L if closed"} · USD · 5 min samples and latest priced scan</div>
          ${t.matched ? `<div class="uab-sub">Same period from ${esc(t.matched.started_at_kst)}</div>` : ""}
          ${comparisonPlot(t.rotation ? t.matched?.curve : t.curve)}
          <div class="uab-sub">${keys.map(k=>`<b style="color:${colors[k]}">● ${names[k]}</b>`).join(" &nbsp; ")}</div>
          ${t.basket_rotation ? `<div class="uab-basket-delta">Basket + rotation vs. broad basket &nbsp; ${usd(basketDelta)} <small>· same period</small></div>
            <div class="uab-sub">${t.sequential?"All-in transfer":t.transfer?"Transfer loop":"The new basket"} starts flat and pays opening costs. Earlier portfolios carry their existing positions into this period.</div>` : ""}
          ${t.transfer ? `<p class="uab-sub"><b style="color:${colors.transfer}">Transfer loop</b> · ${t.transfer.stopped?"Safety stop · ":!t.transfer.route_count?"No verified routes · ":""}${t.transfer.active.length} in transit · ${t.transfer.closed} settled · ${usd(t.transfer.settled_usd,4)} cycle profit. Signals count matching routes. Fills are dispatches. Open counts hedged lots, closed counts settled cycles. ${t.sequential?"":"Ranking waits for delivery."}</p>` : ""}
          ${t.sequential ? `<p class="uab-sub"><b style="color:${colors.sequential}">All-in transfer</b> · ${t.sequential.active.length?esc(t.sequential.active[0].symbol)+" in transit":"Waiting"} · ${t.sequential.closed} legs settled · ${t.sequential.cycles} round trips · ${usd(t.sequential.settled_usd)} realized. In-transit estimates use the receiving bid and short cover ask. Settlement uses fresh quotes after delivery.</p>` : ""}
          ${keys.filter(k=>k.endsWith("rotation")).map(k=>`<div class="uab-sub">${names[k]} · ${t[k].scans} scans · ${t[k].switch_count} switches · Market median ${t[k].median_pct==null?"—":fmtSignedPct(t[k].median_pct,3)}</div>`).join("")}
          <div class="uab-sub">${t.quoted_books} / ${t.expected_books} two-way books · ${t.eligible_books} pass market safeguards</div>
          <p class="uab-sub">Exit sizing impact compares selling the coins held and covering the same quantity with the old $1,000 Upbit quote and best hedge ask. Both estimates keep the same entries, funding and closed trades.</p>
          <div class="uab-sub">Drawdown uses each fully priced scan. Capital used includes spot and short margin.</div>
        </div>
      </div>
      <div class="uab-sub">For the original methods, signals count matching coins on every scan. A covered spike starts while the coin is held. A capture requires that pair to take profit during the spike. Counted once when the quoted Upbit sell premium over the perp ask reaches ${Number(t.spike_premium_pct).toFixed(2)}%, even when transfers are paused.</div>
      <div class="uab-sub">New entries use the funded amount. Open P&amp;L includes both spreads and estimated closing fees. Historical entries retain their recorded fills. ${nativeFundingNote} Binance inventory shorts accrue every eight hours. Transfer methods use announced funding times. Exchange minimums and actual fills are not modeled.</div>`;
  }

  function coinLink(symbol) {
    return `<button type="button" class="kp-link" data-premium-coin="${esc(symbol)}" title="View ${esc(symbol)} Korean premium">${esc(symbol)}</button>`;
  }

  function sequentialDetails(a, cfg, table) {
    const p = a.active[0], stale = a.stale_symbols.length>0;
    const qty = n=>Number(n.toPrecision(9)).toString();
    const usd = n=>Number.isFinite(n)?"$"+n.toFixed(4):"—";
    const kst = ms=>new Date(ms+32400000).toISOString().slice(5,19).replace("T"," ")+" KST";
    const direction = side=>side==="out"?"Upbit → Binance":"Binance → Upbit";
    const check = q=>condPillHtml(q.check,q.side==="out"?"≤ "+cfg.max_out_pct+"%":"≥ "+cfg.min_in_pct+"%");
    const leaders = side=>a.candidates.filter(q=>q.side===side).map((q,i)=>`<tr>
      <td>${i+1} · ${coinLink(q.symbol)}</td><td>${fmtSignedPct(q.premium_pct,4)}</td>
      <td>${esc(q.network)} · ${q.minutes} min</td><td>${usd(q.fee_usd)}</td>
      <td class="${q.quote_net_usd < 0?"uab-neg":"uab-pos"}">${fmtSignedUsd(q.quote_net_usd)}</td>
      <td>${check(q)} ${i===0 && q.check!=="WAITING"?"· Signal":""}</td></tr>`);
    const listing = side=>table(["Rank · coin","Premium","Network · delay","Withdrawal","Net at scan","Premium limit"],leaders(side),"Waiting for a full-size quote and verified route");
    const closed = a.closed_trades.map(c=>`<tr>
      <td>${coinLink(c.symbol)} · ${direction(c.side)}</td><td>${esc(c.entry_kst)}<br>${esc(c.exit_kst)}</td>
      <td>${esc(c.network)} · ${fmtDuration((c.exit_ms-c.entry_ms)/1000)}</td>
      <td>${fmtSignedPct(c.premium_pct,4)}</td><td>${usd(c.cost)} / ${usd(c.sale)}</td>
      <td>${usd(c.trade_fees)} / ${usd(c.fee_usd)}</td><td>${fmtSignedUsd(c.funding)}</td>
      <td>${fmtSignedUsd(c.quote_net_usd)} / ${fmtSignedUsd(c.net_usd)}</td>
      <td>${Number.isFinite(c.cycle_usd)?fmtSignedUsd(c.cycle_usd):"—"}</td></tr>`);
    return `<div class="uab-score-strip">
        <b>${a.stopped?"Margin safety stop":p?p.delivered_ms?"Delivered · awaiting quotes":"In transit":"Waiting for entry"} · ${direction(a.side)}</b>
        · ${a.fills} dispatched · ${a.closed} legs settled · ${a.cycles} round trips
        · ${fmtSignedUsd(a.settled_usd)} realized
        <button type="button" class="uab-btn" data-view-rules="sequential">View trial rules</button>
      </div>
      ${p?`<div class="uab-carry-subh">${coinLink(p.symbol)} via ${esc(p.network)} · sent ${esc(p.entry_kst)} · ${p.delivered_ms?"received "+kst(p.delivered_ms):"earliest arrival "+kst(p.due_ms)}</div>
      ${table(["Spot cost","Premium","Travelling units","Short units","Trading / network","Projected at entry","Current estimate"],
        [`<tr><td>${usd(p.cost)}</td><td>${fmtSignedPct(p.premium_pct,4)}</td><td>${qty(p.qty)}</td>
        <td>${qty(p.short_qty)}</td><td>${usd(p.spot_fee+p.hedge_fee)} / ${usd(p.fee_usd)}</td>
        <td>${fmtSignedUsd(p.quote_net_usd)}</td><td>${stale?"Stale":fmtSignedUsd(a.marked_usd-a.settled_usd)}</td></tr>`],"")}`:""}
      <p class="uab-sub">Upbit cash ${usd(a.cash.Upbit)} · Binance cash ${usd(a.cash.Binance)} · Paid trading fees ${usd(a.trade_usd)} · Withdrawals ${usd(a.network_usd)} · Net portfolio estimate ${Number.isFinite(a.marked_usd)?fmtSignedUsd(a.marked_usd):"—"}</p>
      <p class="uab-sub">One shipment at a time. Spend all available source cash that can be hedged at 1×. Each short matches the units arriving after the withdrawal fee. Sell and cover together on delivery, then recheck the opposite direction using the latest books. Unused cash stays at its venue.</p>
      <div class="uab-carry-subh">Settled legs · latest ${closed.length} of ${a.closed}</div>
      ${table(["Coin · direction","Sent / settled","Actual wait","Entry premium","Bought / sold","Trading / network","Funding","Expected / actual net","Round trip"],closed,"No legs settled yet")}
      <div class="uab-carry-subh">Lowest buy premium · ${a.eligible.out} eligible · Upbit → Binance</div>
      ${listing("out")}
      <div class="uab-carry-subh">Highest sell premium · ${a.eligible.in} eligible · Binance → Upbit</div>
      ${listing("in")}
      <div class="uab-sub">${a.entry_signals.length} signals on the latest scan. Both rankings use $500 reference sizes on every scan. Only the first eligible coin per side signals. Each leg uses the available wallet at dispatch. Prices include the spread. Ranking uses premium before fees, so even the best quote can lose money. Fee coverage expands as verified terms arrive.</div>
      <div class="uab-footnote">Paper only · ${cfg.upbit_bps} bp Upbit spot · ${cfg.binance_bps} bp Binance spot · ${cfg.perp_bps} bp Binance perpetual per fill. Earliest arrival uses the longer of network ETA and ${cfg.out_minutes} min out / ${cfg.in_minutes} min back. The destination must accept the network. Funding uses observed rates at announced times. A margin ratio below 35% stops new dispatches. Simulates fractional units, simultaneous hedge fills and USDT-equivalent cash. Actual delivery, compliance holds and liquidation are outside the model.</div>`;
  }

  function transferDetails(a, cfg, table) {
    const qty = n=>Number(n.toPrecision(8)).toString();
    const money = n=> "$"+n.toFixed(4);
    const stamp = ms=>new Date(ms+32400000).toISOString().slice(5,19).replace("T"," ");
    const path = leg=>`${coinLink(leg.symbol)} · ${esc(leg.network)}`;
    const cost = p=>money(p.out.trade_fees+p.in.trade_fees)+" / "+money(p.out.fee_usd+p.in.fee_usd);
    const routeRows = items=>items.map(p=>`<tr>
      <td>${path(p.out)} · ${fmtSignedPct(p.out.premium_pct,3)}</td>
      <td>${path(p.in)} · ${fmtSignedPct(p.in.premium_pct,3)}</td>
      <td>${cost(p)}</td><td>${p.out.minutes} / ${p.in.minutes} min</td>
      <td>${fmtSignedUsd(p.net_usd)} · ${fmtSignedPct(p.net_pct,3)}</td>
      <td>${condPillHtml(p.edge_check,"Net ≥ "+cfg.min_edge_pct+"%")}</td></tr>`);
    const routes = (items,empty)=>table(["Out · buy premium","In · sell premium","Trading / network","Delay out / in","Cycle net","Paper rule"],routeRows(items),empty);
    const arrival = leg=>`${path(leg)} · ${qty(leg.qty)}<br>${leg.delivered_ms?"Received "+stamp(leg.delivered_ms):"Earliest "+stamp(leg.due_ms)}`;
    const events = [...a.active,...a.closed_trades].map(c=>`<tr><td>${esc(c.entry_kst)}</td>
      <td>${arrival(c.out)}</td><td>${arrival(c.in)}</td><td>${cost(c)}</td>
      <td>${c.exit_ms ? esc(c.exit_kst) : "In transit"}</td><td>${fmtSignedUsd(c.net_usd)}</td></tr>`);
    const positions = a.open_positions.map(p=>`<tr><td>${coinLink(p.symbol)} · ${esc(p.home)}</td>
      <td>${qty(p.qty-p.locked)}</td><td>${qty(p.locked)}</td><td>${qty(p.short_qty)}</td>
      <td>${a.stale_symbols.includes(p.symbol)?"Stale":money(p.sale)+" / "+money(p.cover)}</td>
      <td>${a.stale_symbols.includes(p.symbol)?"—":p.margin_ratio_pct.toFixed(1)+"%"}</td>
      <td>${fmtSignedUsd(p.funding)}</td><td>${esc(p.entry_kst)}</td></tr>`);
    const seeds = a.seeds.map(p=>`<tr><td>${coinLink(p.symbol)} · ${esc(p.home)}</td>
      <td>${p.spikes}</td><td>${money(p.network_cost)}</td>
      <td>${fmtSignedPct(p.seed_basis,3)} ${condPillHtml(p.basis_check,"≤ "+cfg.max_seed_basis_pct+"%")}</td>
      <td>${fmtSignedPct(p.seed_funding,4)} ${condPillHtml(p.rate_check,"≥ "+cfg.min_funding_pct+"%")}</td></tr>`);
    return `<div class="uab-score-strip">
        <b>${a.stopped?"Safety stop · no new cycles":a.open_positions.length?"$"+cfg.ticket_usd+" per cycle":"Waiting for eligible inventory"}</b>
        · ${a.scans} scans · ${a.fills} dispatched · ${a.active.length} in transit · ${a.closed} settled · ${fmtSignedUsd(a.settled_usd)} settled cycle profit
        <button type="button" class="uab-btn" data-view-rules="transfer">View trial rules</button>
      </div>
      <p class="uab-sub">Buy the lower premium coin on Upbit and sell it on Binance. Buy the higher premium coin on Binance and sell it on Upbit. Send both purchases to replace the coins sold. Each coin’s short covers available and travelling units throughout.</p>
      <div class="uab-carry-subh">Available routes · ${a.stocked_count} backed by inventory · top 8</div>
      ${routes(a.stocked,"No unlocked route with sufficient units on both venues")}
      <div class="uab-carry-subh">Transfers · latest ${events.length} · KST</div>
      ${table(["Dispatched","Upbit → Binance","Binance → Upbit","Trading / network","Settled","Cycle net"],events,"No cycles dispatched yet")}
      <p class="uab-sub">Cycle net includes four spot fills and two withdrawal fees. Inventory P&amp;L, opening costs, estimated closing fees and simulated funding affect the whole portfolio. In-transit marks use destination bids. Settlement waits for both arrivals.</p>
      <div class="uab-carry-subh">Hedged inventory · ${positions.length} of 10 lots</div>
      <div class="uab-sub">Cash · Upbit ${money(a.cash.Upbit)} · Binance ${money(a.cash.Binance)} · Paid trading fees ${money(a.trade_usd)} · Network fees ${money(a.network_usd)}</div>
      ${table(["Coin · home","Available units","In transit","Short units","Spot / cover","Margin","Funding","Stocked"],positions,"No inventory")}
      <div class="uab-carry-subh">Entry checks · ${a.entry_signals.length} signals from ${a.route_count} routes · top 8</div>
      ${routes(a.candidates,"Waiting for verified networks, withdrawal fees and two-sided quotes")}
      <div class="uab-carry-subh">Stocking checks · before capacity limits</div>
      ${table(["Coin · home","Past spikes","Network","Spot / short basis","Funding per settlement"],seeds,"Waiting for eligible markets")}
      <p class="uab-sub">Start with $400 on Upbit, $100 on Binance spot and $500 in Binance short collateral. Stock up to eight $48 Upbit lots by prior spikes and two $48 Binance lots by withdrawal cost. Use verified native XLM, ALGO, TRX or HBAR for the return trip. Each short matches its lot at 1× initial margin. A margin ratio below 35% halts new cycles and closes pairs as units become available.</p>
      <div class="uab-footnote">Paper only · ${cfg.upbit_bps} bp Upbit spot · ${cfg.binance_bps} bp Binance spot · ${cfg.perp_bps} bp Binance futures per fill. Funding uses the last observed rate at each announced settlement. Scans assume simultaneous fills, fractional units and USDT-equivalent cash. Delays use network estimates with ${cfg.out_minutes} / ${cfg.in_minutes} min floors. Actual transfer times, exchange compliance checks, rounding and liquidations are not simulated. No orders or withdrawals.</div>`;
  }

  const nativeFundingNote = "Lighter shorts use Lighter bids and asks converted at the USDC/USDT midpoint. Rules use the hourly rate × 8. P&amp;L uses each hourly settlement. Migrated pairs retain prior proxy P&amp;L through the switch.";
  function carryRate(p, rate) {
    if (!Number.isFinite(rate)) return "—";
    const hourly = p.perp_source === "LIGHTER_BOOK" ? `<br><small class="uab-muted">${fmtSignedPct(rate/8,4)} / 1h</small>` : "";
    return fmtSignedPct(rate,4) + hourly;
  }

  function syncStatus(source) {
    const sync = source?.quote_sync;
    if (!sync || sync.cutoff_ms !== source.last_eval_ms) return "";
    const b = sync.books;
    const time = new Date(sync.cutoff_ms + 32400000).toISOString().slice(11,23);
    return ` · Shared cutoff ${time} KST · ${sync.wait_ms} ms buffer · Books: Upbit ${b.upbit}, Binance spot ${b.spot}, futures ${b.futures}, Lighter ${b.lighter}`;
  }

  function carrySource(p) {
    const kst = ms=>new Date(ms+32400000).toISOString().slice(5,19).replace("T"," ")+" KST";
    const q = p.quote_times || p.exit_quotes;
    const venueMs = p.perp_source === "LIGHTER_BOOK" ? q?.lighter_ms : q?.futures_ms;
    const audit = q && venueMs ? `Last changes before cutoff · Upbit ${q.cutoff_ms-q.upbit_ms} ms · Hedge ${q.cutoff_ms-venueMs} ms · USDT/KRW ${q.cutoff_ms-q.krw_usdt_ms} ms` : "";
    if (p.perp_source === "LIGHTER_BOOK") {
      const times = p.book_ms && p.funding_ms ? "Book " + kst(p.book_ms) + " · Rate fetched " + kst(p.funding_ms) : "";
      const paid = p.last_settlement_ms ? " · Last settlement " + kst(p.last_settlement_ms) : "";
      const migrated = p.migrated_ms ? " · Migrated " + kst(p.migrated_ms) : "";
      return `<small class="uab-muted" title="${esc([audit,times+paid+migrated].filter(Boolean).join(" · "))}">Lighter${p.migrated_ms?" · migrated":""}</small>`;
    }
    if (p.hedge_venue === "LIGHTER_0BP") return '<small class="uab-muted">Binance proxy · legacy</small>';
    return '<small class="uab-muted" title="'+esc(audit)+'">'+esc(p.perp_source==="BINANCE_FUT_BOOK" || p.hedge_venue==="BINANCE_FUT" ? "Binance Futures" : p.perp_source)+"</small>";
  }

  function comparisonDetails(a, key, cfg) {
    const basket = key.startsWith("basket");
    const rotatingBasket = key === "basket_rotation";
    const table = (labels, rows, empty) => `<div class="uab-table-wrap"><table class="uab-table"><thead><tr>${labels.map(l=>`<th>${l}</th>`).join("")}</tr></thead><tbody>${rows.join("")||`<tr><td colspan="${labels.length}">${empty}</td></tr>`}</tbody></table></div>`;
    if (key==="sequential") return sequentialDetails(a,cfg,table);
    if (key==="transfer") return transferDetails(a,cfg,table);
    const status = (r, label) => condPillHtml(r ? r.status : "UNAVAILABLE", label);
    const tpLabel = "TP " + cfg.take_profit_spread_pct + "%";
    const rateLabel = "Rate " + cfg.funding_bleed_exit_8h_pct + "%";
    const pp = n=>Number.isFinite(n)?n.toFixed(3)+" pp":"—";
    const switchStatus = r=>!r?"":`<br>${status(r, "Switch ≥ "+r.threshold+" pp")}
      ${r.target ? `→ ${coinLink(r.target)} · ${pp(r.value)}` : ""}`;
    const candidates = a.candidates.map(c => {
      const rules = c.conditions;
      const budget = rules.spike_budget;
      return `<tr><td>${coinLink(c.symbol)} ${carrySource(c)}</td><td>${fmtSignedPct(c.entry_premium_pct,3)}</td>
        <td>${carryRate(c,c.funding_8h_pct)}</td>
        <td>$${Number(c.signal_ticket_usd).toFixed(2)}</td><td>${c.hist_spikes}</td><td>${status(rules.max_entry_premium,"Premium ≤ " + cfg.max_entry_premium_pct + "%")} ${status(rules.min_funding_8h,"Funding ≥ " + cfg.min_funding_8h_pct + "%")}
        ${rules.discount ? status(rules.discount,"Discount ≥ "+rules.discount.threshold+" pp")+" "+pp(rules.discount.value) : ""}
        ${budget ? status(budget,"History") + (budget.status === "OFF" ? "" : ` ≥ ${fmtSignedPct(budget.threshold,4)}`) : ""}</td>
        <td>${c.all_safeguards_pass ? "Pass" : "Blocked"}</td><td>${c.entry_signal ? "Signal" : "—"}</td>
        ${rotatingBasket ? `<td>${status(rules.switch_discount,"Discount ≥ "+cfg.min_discount_pct+" pp")} ${pp(rules.switch_discount?.value)}</td>` : ""}</tr>`;
    });
    const positions = a.open_positions.map(p => `<tr>
      <td>${coinLink(p.symbol)} · ${carrySource(p)}<br><small class="uab-muted">${esc(p.entry_kst)}</small></td><td>${fmtDuration(p.hold_sec)}</td><td>$${p.notional_usd.toFixed(2)}</td>
      <td>${fmtSignedPct(p.entry_premium_pct,3)} → ${p.exits ? fmtSignedPct(p.exit_premium_pct,3) : "—"}</td>
      <td>${p.funding_usd.toFixed(4)} · ${p.exits ? carryRate(p,p.cur_funding_8h_pct) : "—"}</td><td>${p.exits ? `${fmtSignedUsd(p.est_net_pnl_usd)} · ${fmtSignedPct(p.est_net_pnl_pct,3)}` : "Stale"}</td>
      <td class="uab-num">${p.exit_size_delta_usd == null ? "—" : `${p.exit_size_delta_usd < 0 ? "−" : "+"}$${Math.abs(p.exit_size_delta_usd).toFixed(4)}`}</td>
      <td>${p.exits && Number.isFinite(p.margin_ratio_pct) ? p.margin_ratio_pct.toFixed(1)+"%" : "—"}</td>
      <td>${p.exits ? `${condPillHtml(p.exits.TAKE_PROFIT,tpLabel)} ${condPillHtml(p.exits.FUNDING_BLEED_GUARD,rateLabel)}
        ${basket ? condPillHtml(p.exits.FUNDING_BUDGET,"Cost " + cfg.funding_budget_pct + "%") : ""}
        ${switchStatus(p.rotation)}` : "Quote or settlement unavailable"}</td></tr>`);
    const closes = a.closed_trades.map(p=>`<tr><td>${coinLink(p.symbol)} ${carrySource(p)}</td><td>${esc(p.exit_kst)}</td><td>${p.rotation ? switchStatus(p.rotation) : esc(p.exit_reason)}</td>
      <td>${fmtDuration(p.hold_sec)}</td><td>${fmtSignedUsd(p.net_pnl_usd)} · ${fmtSignedPct(p.net_pnl_pct,3)}</td></tr>`);
    return `<div class="uab-score-strip">
        <b>${!basket ? "4 slots · $125 target" : `All qualifying pairs · $${cfg.ticket_usd} base${cfg.weight_spikes ? " · spike weighted" : ""}`}</b>
        · ${a.scans?.toLocaleString() ?? "—"} scans · ${a.signal_count.toLocaleString()} signals · ${a.fills.toLocaleString()} fills
        · ${a.utilization_pct.toFixed(1)}% deployed · ${a.max_dd_pct.toFixed(3)}% max drawdown
        <button type="button" class="uab-btn" data-view-rules="${key}">View trial rules</button>
      </div>
      ${key.endsWith("rotation") ? `<p class="uab-sub">PAPER · ${a.switch_count} switches since ${esc(a.started_at_kst)}. Discount is the market median ${cfg.use_baseline?"plus each coin’s prior "+cfg.baseline_scans+"-scan EMA offset ":""}minus its buy premium.
        ${rotatingBasket ? "Regular entries follow the broad basket rules. The discount applies only to replacements. If cash cannot cover all new targets, compare held pairs with eligible coins outside this basket." : "Candidates rank by discount less round-trip fees. With all slots full, compare each sale with an eligible replacement at funded sizes."}
        Switch at most one pair per scan. The estimate deducts switching fees${cfg.use_funding_adjustment?" and any funding disadvantage over "+cfg.funding_hours+"h":""}. It is never credited to P&amp;L. Unavailable means no eligible priced replacement or no need to switch. A switch can realize a loss.</p>` : ""}
      <div class="uab-carry-subh">Open pairs (${positions.length}) · exit checks</div>
      ${table(["Pair / entered", "Held", "Spot", "Premium", "Funding $ / 8h equiv.", "Net if closed", "Size impact", "Margin", "Paper exits"], positions, "No open pairs")}
      <div class="uab-carry-subh">Latest exits · ${closes.length} of ${a.closed}</div>
      ${table(["Coin","Closed","Reason","Held","Net"], closes, "No closed pairs yet")}
      <div class="uab-carry-subh">Entry checks · ${a.entry_signals.length} signals on the latest scan</div>
      ${table(["Coin","Premium","Funding / 8h equiv.","Signal size","Spikes","Paper rules","Safeguards","Match",...(rotatingBasket?["Replacement only"]:[])],candidates, "No two-way books")}`;
  }

  function comparisonRules(t) {
    return trialKeys(t).map(key => {
      const cfg = t.rules[key];
      const input = (name, lo, hi, step) =>
        `<input type="number" required data-arm="${key}" data-rule="${name}" value="${cfg[name]}" min="${lo}" max="${hi}" step="${step}">`;
      const toggle = name =>
        `<input type="checkbox" data-arm="${key}" data-rule="${name}"${cfg[name] ? " checked" : ""}>`;
      const field = (label, name, toggleName, ...range) => `<div class="uab-field"><label>
        ${toggleName ? toggle(toggleName) : ""}${label}${name ? input(name, ...range) : ""}</label></div>`;
      if (key==="sequential") return `<h4 id="uabRules-sequential" tabindex="-1">All-in transfer
        <button type="button" class="uab-btn" data-view-method="sequential">Open tracker ↓</button></h4>
        <div class="uab-controls">
          ${field("Lowest buy premium ≤ %","max_out_pct","use_out_limit",-100,100,.0001)}
          ${field("Highest sell premium ≥ %","min_in_pct","use_in_limit",-100,100,.0001)}
          ${field("From Upbit · min","out_minutes",null,1,1440,1)}
          ${field("To Upbit · min","in_minutes",null,1,1440,1)}
          ${field("Upbit spot · bp","upbit_bps",null,0,100,.0001)}
          ${field("Binance spot · bp","binance_bps",null,0,100,.0001)}
          ${field("Binance perp · bp","perp_bps",null,0,100,.0001)}
        </div>
        <p class="uab-sub">With both limits off, the best available premium triggers a shipment even at a projected loss. Each limit applies to opening its leg. Delivery always settles a priced shipment first.</p>`;
      if (key==="transfer") return `<h4 id="uabRules-transfer" tabindex="-1">Transfer loop
        <button type="button" class="uab-btn" data-view-method="transfer">Open tracker ↓</button></h4>
        <div class="uab-controls">
          ${field("Stock basis ≤ %","max_seed_basis_pct","use_max_seed_basis",-5,5,.0001)}
          ${field("Stock funding ≥ %","min_funding_pct","use_min_funding",-5,5,.0001)}
          ${field("Cycle net ≥ %","min_edge_pct","use_edge",0,10,.0001)}
          ${field("Cycle $","ticket_usd",null,10,45,.0001)}
          ${field("From Upbit · min","out_minutes",null,1,1440,1)}
          ${field("To Upbit · min","in_minutes",null,1,1440,1)}
          ${field("Upbit spot · bp","upbit_bps",null,0,100,.0001)}
          ${field("Binance spot · bp","binance_bps",null,0,100,.0001)}
          ${field("Binance perp · bp","perp_bps",null,0,100,.0001)}
        </div>
        <p class="uab-sub">Turning off the net check allows losing transfers. Each leg waits at least its specified minutes and the network estimate, then needs a working route. Fee inputs apply per fill.</p>`;
      return `<h4 id="uabRules-${key}" tabindex="-1">${key === "rotation" ? "Relative rotation" : trialNames[key]}
          <button type="button" class="uab-btn" data-view-method="${key}">Open tracker ↓</button></h4>
        <div class="uab-controls">
        ${field("Entry premium ≤ %","max_entry_premium_pct","use_max_entry_premium",-5,2,0.001)}
        ${field("Funding ≥ % / 8h","min_funding_8h_pct","use_min_funding_8h",-2,1,0.0001)}
        ${field("Net TP %","take_profit_spread_pct","use_take_profit",0.25,25,0.001)}
        ${field("Exit at funding ≤ %","funding_bleed_exit_8h_pct","use_funding_bleed_exit",-5,0,0.0001)}
        ${field("Lead minutes","funding_exit_lead_min",null,0,480,1)}
        ${field("Immediate ≤ %","funding_exit_immediate_pct",null,-5,0,0.0001)}
        ${field("Cooldown seconds","reentry_cooldown_sec",null,0,3600,1)}
        ${key.endsWith("rotation") ? field("Coin baseline EMA · scans","baseline_scans","use_baseline",1,4320,1) +
          field(key==="basket_rotation"?"Replacement discount ≥ pp":"Entry discount ≥ pp","min_discount_pct","use_discount",-5,5,0.001) +
          field("Net switch advantage ≥ pp","min_rotation_pct","use_rotation",0,10,0.001) +
          field("Funding adjustment · hours","funding_hours","use_funding_adjustment",1,72,1) : ""}
        ${key.startsWith("basket") ? field("Base $","ticket_usd",null,1,500,0.01) +
          field("Weight by past spikes",null,"weight_spikes") +
          field("History must cover funding",null,"use_spike_budget") +
          field("Exit on net funding paid ≥ %","funding_budget_pct","use_funding_budget",0.01,5,0.01) : ""}
        </div>`;
    }).join("") + `<p class="uab-sub">Funding exits use the lead time before settlement, or the immediate threshold for a severe rate. A zero cooldown disables the wait. The 35% margin safety floor applies to all portfolios. Thresholds marked pp use percentage points.</p>
      <p class="uab-sub">Basket weights rise from 1× toward 2× as past spike counts increase. The history test compares negative funding with the average prior peak less entry premium and fees, capped at the enabled TP and scaled by spikes per eight hours. This estimate is never credited to P&amp;L. The funding cost exit uses net funding paid as a percentage of spot entry value.</p>
      <button type="button" class="uab-btn accent" data-action="trial-restart">Start new comparison</button>
      <span class="uab-sub">Unlock to replace all trial histories. The standalone tracker continues unchanged.</span>
      <div id="uabTrialMessage" role="status" class="uab-carry-msg"></div>`;
  }

  const CSS = `
    .uab { color: #0f172a; font-size: 13px; padding: 10px 4px 28px; }
    .uab-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; border-bottom: 1px solid #e2e8f0; padding-bottom: 12px; margin-bottom: 14px; }
    .uab-head h2 { margin: 0; font-size: 20px; font-weight: 700; display: flex; align-items: center; gap: 8px; }
    .uab-sub { color: #64748b; font-size: 12px; margin-top: 4px; }
    .uab-meta { text-align: right; font-size: 12px; color: #475569; line-height: 1.5; }
    .uab-stale { color: #b91c1c; font-weight: 700; }
    .uab-badge-ro { display: inline-block; font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; background: #0f766e; color: #fff; letter-spacing: 0.03em; }
    .uab-grid-kpi { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; margin-bottom: 14px; }
    .uab-kpi { background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 10px 12px; }
    .uab-kpi-label { font-size: 11px; color: #64748b; text-transform: uppercase; letter-spacing: 0.04em; }
    .uab-kpi-val { font-size: 18px; font-weight: 700; margin-top: 3px; color: #0f172a; }
    .uab-kpi-val.pos { color: #059669; }
    .uab-kpi-val.warn { color: #b45309; }
    .uab-panel { background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px 14px; margin-bottom: 14px; }
    .uab-panel h3 { margin: 0 0 6px; font-size: 14px; font-weight: 700; display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
    .uab-controls { display: flex; flex-wrap: wrap; gap: 12px 18px; align-items: flex-end; margin-top: 8px; }
    .uab-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: #334155; }
    .uab-field label { font-weight: 600; display: inline-flex !important; flex-direction: row !important; align-items: center !important; gap: 6px !important; width: auto !important; margin: 0 !important; text-transform: none !important; letter-spacing: 0 !important; white-space: nowrap; cursor: pointer; }
    .uab-field input[type="number"] { width: 92px !important; min-width: 92px; padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 13px; font-family: inherit; }
    .uab-field input[type="checkbox"] { width: 15px !important; min-width: 15px !important; height: 15px !important; margin: 0 !important; padding: 0 !important; flex: 0 0 auto !important; display: inline-block !important; accent-color: #0f766e; cursor: pointer; }
    .uab-presets { display: inline-flex; gap: 4px; margin-top: 2px; flex-wrap: wrap; }
    .uab-btn { width: auto !important; min-width: 0 !important; flex: 0 0 auto !important; display: inline-flex !important; align-items: center; justify-content: center; height: auto !important; padding: 5px 10px !important; border: 1px solid #cbd5e1; border-radius: 6px; background: #f8fafc; color: #0f172a; font-size: 12px; font-weight: 600; cursor: pointer; white-space: nowrap; }
    .uab-btn:hover { background: #e2e8f0; }
    .uab-btn.active { background: #0f172a; color: #fff; border-color: #0f172a; }
    .uab-btn.accent { background: #0f766e; color: #fff; border-color: #0f766e; }
    .uab-btn.accent:hover { background: #115e59; }
    .uab-safeguard-bar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; padding: 9px 12px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; margin-bottom: 14px; font-size: 11.5px; color: #334155; }
    .uab-error { background: #fef2f2; border: 1px solid #fecaca; color: #991b1b; padding: 9px 12px; border-radius: 8px; margin-bottom: 12px; font-size: 12.5px; display: flex; justify-content: space-between; align-items: center; gap: 10px; }
    .uab-alert-banner { background: #ecfdf5; border: 1px solid #6ee7b7; color: #065f46; padding: 10px 14px; border-radius: 8px; margin-bottom: 12px; font-weight: 600; }
    .uab-insights-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 10px; margin: 10px 0 12px; }
    .uab-insight-card { border: 1px solid #e2e8f0; border-left: 4px solid #0f766e; border-radius: 8px; padding: 10px 12px; background: #f8fafc; }
    .uab-insight-card.warning { border-left-color: #d97706; background: #fffbeb; }
    .uab-insight-card.info { border-left-color: #3b82f6; background: #f8fafc; }
    .uab-insight-title { font-weight: 700; font-size: 12.5px; color: #0f172a; margin-bottom: 4px; }
    .uab-insight-detail { font-size: 12px; color: #334155; line-height: 1.45; }
    .uab-insight-ev { font-size: 11px; color: #64748b; margin-top: 5px; font-weight: 600; }
    .uab-split-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 14px; margin-top: 8px; }
    .uab-score-strip { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; padding: 8px 10px; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; margin: 8px 0 10px; font-size: 11.5px; color: #334155; }
    .uab-score-pillar { display: inline-flex; align-items: center; gap: 5px; padding: 3px 8px; border-radius: 6px; background: #ffffff; border: 1px solid #e2e8f0; font-size: 11px; color: #334155; font-variant-numeric: tabular-nums; }
    .uab-score-pillar strong { color: #0f172a; }
    .uab-hour-strip { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-top: 10px; font-size: 11.5px; color: #475569; }
    .uab-table-wrap { overflow-x: auto; }
    .uab-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
    .uab-table th { text-align: left !important; padding: 8px 8px; border-bottom: 2px solid #e2e8f0; color: #475569; font-size: 11px; text-transform: uppercase; letter-spacing: 0.03em; white-space: nowrap; }
    .uab-table th.uab-num { text-align: right !important; }
    .uab-table td { text-align: left !important; padding: 8px 8px; border-bottom: 1px solid #f1f5f9; vertical-align: middle; white-space: nowrap; }
    .uab-table td.uab-num { text-align: right !important; font-variant-numeric: tabular-nums; }
    .uab-table tr.uab-row-hit { background: #ecfdf5; }
    .uab-pos { color: #059669; font-weight: 700; }
    .uab-neg { color: #dc2626; }
    .uab-muted { color: #64748b; }
    .uab-sym { font-weight: 700; color: #0f172a; }
    .uab-name { display: block; font-size: 11px; color: #64748b; font-weight: 400; max-width: 150px; overflow: hidden; text-overflow: ellipsis; }
    .uab-pill { display: inline-block; padding: 2px 6px; border-radius: 5px; font-size: 10.5px; font-weight: 700; letter-spacing: 0.02em; }
    .uab-pill.good { background: #dcfce7; color: #166534; }
    .uab-pill.wait { background: #fef3c7; color: #92400e; }
    .uab-pill.bad { background: #fee2e2; color: #991b1b; }
    .uab-pill.info { background: #dbeafe; color: #1e40af; }
    .uab-pill.muted { background: #f1f5f9; color: #64748b; }
    .uab-fr { font-size: 11px; color: #475569; font-variant-numeric: tabular-nums; }
    .uab-fr.warn { color: #b91c1c; font-weight: 700; }
    .uab-table td.uab-reasons { text-align: left !important; white-space: normal !important; max-width: none !important; min-width: 260px; font-size: 11.5px; color: #991b1b; line-height: 1.4; }
    .uab-footnote { font-size: 11.5px; color: #64748b; line-height: 1.55; margin-top: 8px; }
    #carry-comparison, #upbitCarryWrap, #uabTrialRules h4 { scroll-margin-top: 76px; }
    #uabTrialScore tr > :first-child { position:sticky; left:0; background:white; }
    #uabTrialScore thead tr > :first-child { z-index:1; }
    #uabTrialScore .uab-method-link { font:inherit; background:none; border:0; padding:0; cursor:pointer; width:auto; white-space:nowrap; text-decoration:underline; text-underline-offset:3px; }
    #uabCarryMethods { display:flex; flex-wrap:wrap; gap:5px; margin:10px 0; }
    #uabCarryMethods button { border-bottom:3px solid var(--method); }
    #uabCarryMethods button[aria-pressed="true"] { background:var(--method); color:white; border-color:var(--method); }
    #uabCarryMethods button:last-child { margin-left:auto; }
    #upbitCarryWrap .uab-sub { line-height:1.5; }
    #upbitCarryWrap .uab-score-strip button { margin-left:auto; }
    #upbitCarryWrap .uab-table-wrap { max-height:365px; overflow:auto; }
    #upbitCarryWrap .uab-table th { position:sticky; top:0; background:white; }
    #upbitCarryWrap .uab-split-2 { grid-template-columns:repeat(auto-fit,minmax(min(360px,100%),1fr)); }
    #upbitCarryWrap .uab-carry-acct-title { flex-wrap:wrap; gap:5px; }
    @media(max-width:670px) {
      #uabCarryMethods { display:grid; grid-template-columns: repeat(2,minmax(0,1fr)); }
      #uabCarryMethods button:last-child { grid-column:span 2; margin-left:0; }
      #uabCarryMethods button { padding:7px 4px !important; white-space:normal; }
    }
    #carry-comparison details { border-top: 1px solid #e2e8f0; padding: 9px 0 4px; margin-top: 8px; }
    #carry-comparison summary { cursor: pointer; font-weight: 650; color: #334155; }
    #carry-comparison .uab-sub { line-height: 1.5; }
    #carry-comparison .uab-table-wrap { max-height: 360px; overflow: auto; }
    #carry-comparison #uabTrialSummary .uab-table-wrap { max-height:none; }
    #carry-comparison .uab-table th { position: sticky; top: 0; background: white; }
    .uab-trial-grid { display:grid; grid-template-columns: minmax(0,1.6fr) minmax(0,1fr); align-items:center; gap:18px; margin-top:10px; }
    .uab-basket-delta { margin:10px 0 3px; font-weight:650; font-size:14px; }
    .uab-basket-delta small { color:#52647b; font-weight:500; }
    #uabTrialScore tbody tr:nth-child(4) { background:#f2f6ff; font-weight:650; }
    .uab-trial-plot { background:#f8fafc; padding:14px; border-radius:9px; font-variant-numeric:tabular-nums; }
    .uab-trial-plot svg { max-height:222px; font-size:12px; fill:#475569; }
    .uab-trial-plot strong { font-size:17px; }
    #uabTrialScore td, #uabTrialScore th { padding:6px 4px; font-variant-numeric:tabular-nums; }
    #uabTrialScore tbody tr:first-child { background:#f0fdfa; font-weight:700; }
    #uabTrialRules h4 { margin:14px 0 4px; display:flex; align-items:center; gap:12px; flex-wrap:wrap; }
    #uabTrialRules label { flex-wrap:wrap; }
    @media(max-width:1500px) { .uab-trial-grid { grid-template-columns: minmax(0,1fr); gap:10px; } }
    .uab-carry-panel { border-left: 4px solid #0f766e; }
    .uab-carry-accts { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; margin: 10px 0 12px; }
    .uab-carry-acct { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 9px; padding: 10px 12px; }
    .uab-carry-acct.upbit { border-top: 3px solid #2563eb; }
    .uab-carry-acct.hedge { border-top: 3px solid #7c3aed; }
    .uab-carry-acct.total { border-top: 3px solid #0f766e; background: #f0fdfa; }
    .uab-carry-acct-title { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: #475569; display: flex; justify-content: space-between; align-items: center; }
    .uab-carry-acct-eq { font-size: 20px; font-weight: 700; color: #0f172a; margin: 4px 0; font-variant-numeric: tabular-nums; }
    .uab-carry-acct-rows { font-size: 11.5px; color: #475569; line-height: 1.55; font-variant-numeric: tabular-nums; }
    .uab-carry-msg { font-size: 11.5px; font-weight: 600; color: #0f766e; margin-top: 6px; min-height: 16px; }
    .uab-carry-msg.err { color: #b91c1c; }
    .uab-carry-subh { margin: 12px 0 6px; font-size: 12.5px; font-weight: 700; color: #334155; display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
  `;

  class UpbitArbTab {
    constructor() {
      this.config = loadStoredConfig();
      this.payload = null;
      this.connected = false;
      this.openCount = 0;
      this.blockedCount = 0;
      this.qualifiedCount = 0;
      this.streamError = "";
      this.inflight = false;
      this._requestSeq = 0;
      this._abortController = null;
      this.timer = 0;
      this.mounted = false;
      this.chimeSeenIds = new Set();
      this.carryMethod = storedMethod();
      this.carryDraft = null;
      this.carryDirty = false;
      this.carrySaving = false;
      this.carryStatusMsg = "";
      this.carryStatusErr = false;
      this.normalizeConfig = normalizeConfig;
      this.buildQueryParams = buildQueryParams;
      this.hedgeBadgeHtml = hedgeBadgeHtml;
      this.playbookBadgeHtml = playbookBadgeHtml;
      this.fmtDuration = fmtDuration;
      this.fmtSignedPct = fmtSignedPct;
      this.fmtSignedUsd = fmtSignedUsd;
    }

    mount() {
      if (this.mounted || typeof document === "undefined") return;
      const host = document.getElementById("tabContentUpbitArb");
      if (!host) return;
      host.classList.remove("mainTabLoading");
      host.removeAttribute("aria-busy");
      host.innerHTML = "";
      const style = document.createElement("style");
      style.textContent = CSS;
      host.appendChild(style);
      const root = document.createElement("div");
      root.id = "upbitArbRoot";
      root.className = "uab";
      root.innerHTML = `
        <div id="upbitArbControlsWrap"></div>
        <section id="carry-comparison" class="uab-panel">
          <div id="uabTrialTime" class="uab-sub">Loading paper portfolios…</div>
          <div id="uabTrialBody" hidden>
            <div id="uabTrialSummary"></div>
            <p class="uab-sub">Select a portfolio name above to inspect both accounts, positions, exits and entry checks.</p>
            <details hidden><summary>First five portfolios · earlier comparison</summary><div id="uabFiveCurve"></div></details>
            <details hidden><summary>First four portfolios · earlier comparison</summary><div id="uabFourCurve"></div></details>
            <details hidden><summary>First three portfolios · earlier comparison</summary><div id="uabPreviousCurve"></div></details>
            <details><summary>Four pairs and basket · original P&amp;L history</summary><div id="uabOriginalCurve"></div></details>
            <details><summary>Trial rules and sizing</summary>
              <p class="uab-sub">Edits apply only when you start a new comparison. This replaces all paper histories after confirmation.</p>
              <div id="uabTrialRules"></div></details>
          </div>
        </section>
        <section id="korean-premium" class="uab-panel" aria-label="Korean premium by coin"></section>
        <section id="upbitCarryWrap" class="uab-panel uab-carry-panel" aria-label="Inventory Carry tracker">
          <h3>Inventory Carry · Portfolio tracker <span class="uab-badge-ro">PAPER ONLY · SPOT + HEDGE</span></h3>
          <div id="uabCarryMethods" role="group" aria-label="Paper portfolio">
            ${Object.entries(trackerNames).map(([key,name])=>`<button type="button" class="uab-btn" data-method="${key}"
              aria-pressed="${this.carryMethod===key}" style="--method:${trialColors[key] || "#475569"}">${name}</button>`).join("")}
          </div>
          <div id="upbitCarryControlsWrap" hidden></div>
          <div id="uabCarryTime" class="uab-sub" role="status">Loading paper accounts…</div>
          <div id="upbitCarryLiveWrap"></div>
        </section>
        <div id="upbitArbLiveWrap"><p class="uab-sub">Loading live Upbit KRW ↔ Binance Spot open-wallet scan…</p></div>
      `;
      host.appendChild(root);
      const premium = root.querySelector("#korean-premium");
      if (window.UpbitPremiumChart) this.premium = new window.UpbitPremiumChart(premium);
      else premium.textContent = "Premium chart unavailable. Reload to retry.";
      this.renderControls();
      this.renderCarryControls();
      root.addEventListener("change", (ev) => this.onControlChange(ev));
      root.addEventListener("click", (ev) => this.onClick(ev));
      this.mounted = true;
      this.renderLive();
    }

    renderControls() {
      if (typeof document === "undefined") return;
      const wrap = document.getElementById("upbitArbControlsWrap");
      if (!wrap) return;
      const c = this.config;
      const presets = [500, 1000, 2500, 5000]
        .map((sz) => `<button type="button" class="uab-btn${c.trade_size_usd === sz ? " active" : ""}" data-size-preset="${sz}">$${sz.toLocaleString()}</button>`)
        .join("");
      const pbBtns = [
        { k: "ALL", label: "All Open-Wallet" },
        { k: "TRANSFER_SQUEEZE", label: "Transfer Squeeze" },
        { k: "INVENTORY_BURST", label: "Inventory Burst" },
      ]
        .map((p) => `<button type="button" class="uab-btn${c.playbook_filter === p.k ? " active" : ""}" data-playbook="${p.k}">${p.label}</button>`)
        .join("");
      const pbActive = c.playbook_filter !== "ALL";
      wrap.innerHTML = `
        <div class="uab-head">
          <div>
            <h2>🌶️ Kimchi Squeeze <span class="uab-badge-ro">READ ONLY · NO ORDERS</span></h2>
            <div class="uab-sub">Upbit KRW ↔ Binance · <a href="#korean-premium">Korean premium charts</a> · <a href="#carry-comparison">Compare portfolios</a> · <a href="#upbitCarryWrap">Portfolio tracker</a></div>
          </div>
          <div class="uab-meta" id="upbitArbMeta">Connecting…</div>
        </div>
        <div class="uab-panel">
          <h3>
            <span>Strategy Conditions &amp; Fee Assumptions (Live Re-Evaluation)</span>
            <span style="display:inline-flex;gap:6px;align-items:center;flex-wrap:wrap;">
              <button type="button" class="uab-btn accent" data-action="apply-empirical" title="Apply empirically derived Transfer-Squeeze basis & funding cutoffs from logged spikes">Apply Empirical Squeeze Rules</button>
              <button type="button" class="uab-btn" data-action="test-chime">Test chime</button>
              <button type="button" class="uab-btn" data-action="refresh">Refresh now</button>
            </span>
          </h3>
          <div class="uab-controls">
            <div class="uab-field">
              <label for="uabTradeSize">Trade Size ($)</label>
              <input id="uabTradeSize" data-field="trade_size_usd" type="number" min="50" max="50000" step="100" value="${c.trade_size_usd}">
              <div class="uab-presets">${presets}</div>
            </div>
            <div class="uab-field">
              <label for="uabMinNet">Min Net Alert (%)</label>
              <input id="uabMinNet" data-field="min_net_pct" type="number" min="0" max="50" step="0.1" value="${c.min_net_pct}">
            </div>
            <div class="uab-field">
              <label for="uabBnFee">Binance Spot Fee (bps)</label>
              <input id="uabBnFee" data-field="binance_spot_fee_bps" type="number" min="0" max="50" step="0.5" value="${c.binance_spot_fee_bps}">
            </div>
            <div class="uab-field">
              <label><input type="checkbox" data-field="use_max_withdraw_fee" ${c.use_max_withdraw_fee ? "checked" : ""}> Max Gas ($)</label>
              <input id="uabMaxGas" data-field="max_withdraw_fee_usd" type="number" min="0" max="100" step="0.5" value="${c.max_withdraw_fee_usd}" ${c.use_max_withdraw_fee ? "" : "disabled"}>
            </div>
            <div class="uab-field">
              <label><input type="checkbox" data-field="use_min_vol_krw_b" ${c.use_min_vol_krw_b ? "checked" : ""}> Min 24h Vol (B KRW)</label>
              <input id="uabMinVol" data-field="min_vol_krw_b" type="number" min="0" max="1000" step="0.5" value="${c.min_vol_krw_b}" ${c.use_min_vol_krw_b ? "" : "disabled"}>
            </div>
            <div class="uab-field">
              <label>Empirical Playbook Filter</label>
              <div class="uab-presets">${pbBtns}</div>
            </div>
            <div class="uab-field">
              <label for="uabMaxBasis" title="Transfer-Squeeze rule passes when Futures basis <= threshold">Squeeze Basis ≤ (%)</label>
              <input id="uabMaxBasis" data-field="max_fut_basis_pct" type="number" min="-20" max="5" step="0.1" value="${c.max_fut_basis_pct}" ${pbActive ? "" : ""}>
            </div>
            <div class="uab-field">
              <label for="uabMaxFr" title="Transfer-Squeeze rule passes when 8h funding <= threshold">Squeeze 8h FR ≤ (%)</label>
              <input id="uabMaxFr" data-field="max_funding_8h_pct" type="number" min="-5" max="1" step="0.01" value="${c.max_funding_8h_pct}">
            </div>
            <div class="uab-field" style="gap:7px;">
              <label><input type="checkbox" data-field="include_krw_to_usdt" ${c.include_krw_to_usdt ? "checked" : ""}> Include KRW→USDT (+5bp + ask)</label>
              <label><input type="checkbox" data-field="require_hedge_venue" ${c.require_hedge_venue ? "checked" : ""}> Require short-hedge venue</label>
            </div>
            <div class="uab-field" style="gap:7px;">
              <label><input type="checkbox" data-field="chime_enabled" ${c.chime_enabled ? "checked" : ""}> Audio chime on qualified spike</label>
              <label><input type="checkbox" data-field="show_blocked" ${c.show_blocked ? "checked" : ""}> Show blocked safeguard audit</label>
            </div>
          </div>
        </div>
      `;
    }


    renderComparison() {
      if (typeof document === "undefined") return;
      const host = document.getElementById("carry-comparison");
      if (!host) return;
      const t = this.payload && this.payload.carry_comparison;
      const warn = host.querySelector("#uabTrialTime");
      const body = host.querySelector("#uabTrialBody");
      const lag = t && Date.now() - t.last_eval_ms;
      const stale = this.streamError || !this.connected || !t?.ok || lag > 65000 || lag < -10000;
      warn.className = stale ? "uab-error" : "uab-sub";
      warn.textContent = stale ? `${this.streamError || t?.error || "Comparison data is stale or unavailable"}${t?.last_eval_kst ? " · Last scan " + t.last_eval_kst : ""}` :
        `PAPER · ${t.last_eval_kst}${syncStatus(t)}`;
      body.hidden = !t?.ok;
      if (!t?.ok) return;
      const rules = host.querySelector("#uabTrialRules");
      const run = [t.started_at_ms,...Object.keys(t.rules)].join("/");
      if (!t.sequential_error && !t.transfer_error && rules.dataset.run !== run) {
        rules.dataset.run = run;
        rules.dataset.start = String(t.started_at_ms);
        rules.innerHTML = comparisonRules(t);
      }
      if (body.dataset.scan === String(t.last_eval_ms)) return;
      body.dataset.scan = String(t.last_eval_ms);
      host.querySelector("#uabTrialSummary").innerHTML = comparisonSummary(t);
      if (this.premium && !this.openedPremium && window.location.hash === "#korean-premium") {
        this.openedPremium = true;
        this.premium.host.scrollIntoView({block:"center"});
      }
      const history = host.querySelector("#uabOriginalCurve");
      if (history) history.innerHTML = '<div class="uab-sub">Four pairs in blue · Broad basket in teal · Net USD if closed</div>'+comparisonPlot(t.curve);
      const five = host.querySelector("#uabFiveCurve");
      if (five) {
        five.parentElement.hidden = !t.five_matched;
        if (t.five_matched) five.innerHTML = `<div class="uab-sub">Since ${esc(t.five_matched.started_at_kst)} · Net if closed · First five portfolios only</div>`+comparisonPlot(t.five_matched.curve);
      }
      const four = host.querySelector("#uabFourCurve");
      if (four) {
        four.parentElement.hidden = !t.four_matched;
        if (t.four_matched) four.innerHTML = `<div class="uab-sub">Since ${esc(t.four_matched.started_at_kst)} · Four pairs in blue · Broad basket in teal · Rotation in purple · Basket + rotation in orange</div>`+comparisonPlot(t.four_matched.curve);
      }
      const previous = host.querySelector("#uabPreviousCurve");
      if (previous) {
        previous.parentElement.hidden = !t.previous_matched;
        if (t.previous_matched) previous.innerHTML = `<div class="uab-sub">Since ${esc(t.previous_matched.started_at_kst)} · Four pairs in blue · Broad basket in teal · Rotation in purple</div>`+comparisonPlot(t.previous_matched.curve);
      }
      if (!this.openedTracker && typeof window !== "undefined" && window.location.hash === "#upbitCarryWrap") {
        this.openedTracker = true;
        document.getElementById("upbitCarryWrap")?.scrollIntoView({block:"start"});
      }
    }

    async restartComparison(button) {
      const wrap = document.getElementById("uabTrialRules");
      const msg = document.getElementById("uabTrialMessage");
      if (this.payload.carry_comparison.transfer_error || this.payload.carry_comparison.sequential_error) {
        msg.textContent = "Wait for the next complete scan before restarting.";
        return;
      }
      const rules = Object.fromEntries(Object.keys(this.payload.carry_comparison.rules).map(k=>[k,{}]));
      for (const el of wrap.querySelectorAll("input[data-rule]")) {
        if (!el.reportValidity()) return;
        rules[el.dataset.arm][el.dataset.rule] = el.type === "checkbox" ? el.checked : Number(el.value);
      }
      if (!window.confirm(`Replace all ${Object.keys(rules).length} paper trial histories with $1,000 each? The standalone tracker is unaffected.`)) return;
      button.disabled = true;
      msg.textContent = "Starting a new paper trial…";
      const ctrl = new AbortController();
      const timeout = setTimeout(() => ctrl.abort(), 15000);
      try {
        const token = window.terminalLockManager?.token;
        const headers = {"Content-Type":"application/json"};
        if (token) headers.Authorization = `Bearer ${token}`;
        const resp = await fetch("api/upbit/open-wallet-arb/inventory-carry/comparison/restart", {
          method:"POST", headers, signal:ctrl.signal, body:JSON.stringify({rules, started_at_ms:Number(wrap.dataset.start)})
        });
        const reply = await resp.json();
        if (!resp.ok || !reply.ok) throw new Error(reply.error || `HTTP ${resp.status}`);
        msg.textContent = "Waiting for the next scan…";
        this.refresh(true);
      } catch (err) {
        msg.textContent = err.name === "AbortError" ? "Request timed out. Check the start time before retrying." : String(err.message);
      } finally {
        clearTimeout(timeout);
        button.disabled = false;
      }
    }

    getCarryConfig() {
      const serverCfg = (this.payload && this.payload.inventory_carry && this.payload.inventory_carry.config) || {};
      const defaults = {
        paper_enabled: true,
        upbit_capital_usd: 500,
        hedge_capital_usd: 500,
        max_positions: 4,
        hedge_leverage: 1.0,
        use_min_funding_8h: true,
        min_funding_8h_pct: 0.0,
        use_max_entry_premium: true,
        max_entry_premium_pct: 0.0,
        use_take_profit: true,
        take_profit_spread_pct: 0.80,
        use_funding_bleed_exit: true,
        funding_bleed_exit_8h_pct: -0.15,
        prefer_lighter_0bp: true,
        require_empirical_history: false,
      };
      return Object.assign({}, defaults, serverCfg, this.carryDraft || {});
    }

    renderCarryControls(keepEdits = false) {
      if (typeof document === "undefined") return;
      const wrap = document.getElementById("upbitCarryControlsWrap");
      if (!wrap) return;
      const visible = this.carryMethod === "standalone" && this.payload?.inventory_carry?.config;
      if (visible && keepEdits && this.carryDirty && !wrap.hidden) return;
      wrap.hidden = !visible;
      if (wrap.hidden) return;
      const c = this.getCarryConfig();
      const presets = [
        { u: 500, h: 500, label: "$500 + $500" },
        { u: 1000, h: 1000, label: "$1k + $1k" },
        { u: 2500, h: 2500, label: "$2.5k + $2.5k" },
        { u: 1000, h: 500, label: "$1k UP + $500 Hedge" },
      ]
        .map((p) => `<button type="button" class="uab-btn${Number(c.upbit_capital_usd) === p.u && Number(c.hedge_capital_usd) === p.h ? " active" : ""}" data-carry-preset="${p.u}:${p.h}">${p.label}</button>`)
        .join("");
      const levWarn = Number(c.hedge_leverage) > 1.25
        ? `<span class="uab-pill wait" title="Short leverage >1.25x increases perp liquidation risk if an Upbit altcoin pumps sharply">Hedge Lev ${Number(c.hedge_leverage).toFixed(2)}×</span>`
        : "";
      const dirtyTag = this.carryDirty ? `<span class="uab-pill wait">Unsaved edits</span>` : "";
      wrap.innerHTML = `
        <h3>
          <span>
            Original standalone tracker
            <span class="uab-pill ${this.payload.inventory_carry.config.paper_enabled ? "good" : "muted"}">${this.payload.inventory_carry.config.paper_enabled ? "PAPER TRACKER ON" : "PAPER PAUSED"}</span>
            ${levWarn}
            ${dirtyTag}
          </span>
          <span style="display:inline-flex;gap:6px;align-items:center;flex-wrap:wrap;">
            <span class="uab-presets">${presets}</span>
            <button type="button" class="uab-btn accent" data-action="carry-save"${this.carrySaving ? " disabled" : ""}>${this.carrySaving ? "Saving…" : "Save Paper Rules"}</button>
            <button type="button" class="uab-btn" data-action="carry-reset"${this.carrySaving ? " disabled" : ""}>Reset Paper Accounts</button>
          </span>
        </h3>
        <div class="uab-sub">Independent accounts with $1,000 reference quotes. Saving or resetting here affects only the original tracker. The comparison portfolios keep running.</div>
        <div class="uab-controls">
          <div class="uab-field">
            <label for="uabCarryUpbitCap">Upbit Account ($)</label>
            <input id="uabCarryUpbitCap" data-carry-field="upbit_capital_usd" type="number" min="50" max="50000" step="50" value="${Number(c.upbit_capital_usd)}">
          </div>
          <div class="uab-field">
            <label for="uabCarryHedgeCap">Hedge Account ($)</label>
            <input id="uabCarryHedgeCap" data-carry-field="hedge_capital_usd" type="number" min="50" max="50000" step="50" value="${Number(c.hedge_capital_usd)}">
          </div>
          <div class="uab-field">
            <label for="uabCarrySlots">Max Slots</label>
            <input id="uabCarrySlots" data-carry-field="max_positions" type="number" min="1" max="10" step="1" value="${Number(c.max_positions)}">
          </div>
          <div class="uab-field">
            <label for="uabCarryLev">Hedge Lev (×)</label>
            <input id="uabCarryLev" data-carry-field="hedge_leverage" type="number" min="1.0" max="2.0" step="0.1" value="${Number(c.hedge_leverage)}">
          </div>
          <div class="uab-field">
            <label><input type="checkbox" data-carry-field="use_min_funding_8h"${c.use_min_funding_8h ? " checked" : ""}> Min 8h FR (%)</label>
            <input data-carry-field="min_funding_8h_pct" type="number" min="-2.0" max="1.0" step="0.01" value="${Number(c.min_funding_8h_pct)}"${c.use_min_funding_8h ? "" : " disabled"}>
          </div>
          <div class="uab-field">
            <label><input type="checkbox" data-carry-field="use_max_entry_premium"${c.use_max_entry_premium ? " checked" : ""}> Max Entry Prem (%)</label>
            <input data-carry-field="max_entry_premium_pct" type="number" min="-5.0" max="2.0" step="0.05" value="${Number(c.max_entry_premium_pct)}"${c.use_max_entry_premium ? "" : " disabled"}>
          </div>
          <div class="uab-field">
            <label><input type="checkbox" data-carry-field="use_take_profit"${c.use_take_profit ? " checked" : ""}> Take-Profit Net (%)</label>
            <input id="uabCarryTp" data-carry-field="take_profit_spread_pct" type="number" min="0.25" max="25.0" step="0.1" value="${Number(c.take_profit_spread_pct)}"${c.use_take_profit ? "" : " disabled"}>
          </div>
          <div class="uab-field">
            <label><input type="checkbox" data-carry-field="use_funding_bleed_exit"${c.use_funding_bleed_exit ? " checked" : ""}> FR Bleed Exit (%)</label>
            <input data-carry-field="funding_bleed_exit_8h_pct" type="number" min="-5.0" max="0.0" step="0.05" value="${Number(c.funding_bleed_exit_8h_pct)}"${c.use_funding_bleed_exit ? "" : " disabled"}>
          </div>
          <div class="uab-field">
            <label><input type="checkbox" data-carry-field="prefer_lighter_0bp"${c.prefer_lighter_0bp ? " checked" : ""}> Prefer Lighter 0bp</label>
            <label><input type="checkbox" data-carry-field="require_empirical_history"${c.require_empirical_history ? " checked" : ""}> Require Spike History</label>
          </div>
          <div class="uab-field">
            <label><input type="checkbox" data-carry-field="paper_enabled"${c.paper_enabled ? " checked" : ""}> Paper Tracking Active</label>
          </div>
        </div>
        <div class="uab-carry-msg${this.carryStatusErr ? " err" : ""}" id="uabCarryStatusMsg">${esc(this.carryStatusMsg || "")}</div>
      `;
    }

    selectCarryMethod(key) {
      if (!Object.hasOwn(trackerNames, key)) return;
      this.carryMethod = key;
      try { localStorage.setItem(trackerStorage,key); } catch (_) {}
      this.renderCarryControls();
      this.renderCarryLive();
    }

    renderCarryLive() {
      if (typeof document === "undefined") return;
      const wrap = document.getElementById("upbitCarryLiveWrap");
      if (!wrap) return;
      const key = this.carryMethod;
      const original = key === "standalone";
      const source = original ? this.payload?.inventory_carry : this.payload?.carry_comparison;
      const snap = original ? source : source?.[key];
      const status = document.getElementById("uabCarryTime");
      const methods = document.getElementById("uabCarryMethods");
      methods.querySelectorAll("[data-method]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.method===key)));
      const age = Date.now() - source?.last_eval_ms;
      const acct = snap?.accounts;
      const ready = source?.ok && (acct?.upbit || acct?.spot) && acct.hedge && acct.combined &&
        Array.isArray(snap.open_positions) && Array.isArray(snap.closed_trades) && Array.isArray(snap.candidates) &&
        (original ? source.config : source.rules?.[key] && Array.isArray(snap.entry_signals) && Array.isArray(snap.stale_symbols));
      const unavailable = this.streamError || !this.connected || !ready || !Number.isFinite(age) || age > 65000 || age < -10000;
      const missing = original ? snap?.open_positions?.filter(p=>p.last_seen_ms !== source.last_eval_ms).map(p=>p.symbol) : snap?.stale_symbols;
      const stamp = source?.last_eval_kst ? " · Last scan " + source.last_eval_kst : "";
      status.className = unavailable || missing?.length ? "uab-error" : "uab-sub";
      if (unavailable) {
        status.textContent = trackerNames[key] + " · " + (this.streamError || source?.error ||
          (ready ? "Paper data is stale" : "Paper accounts unavailable")) + stamp;
        wrap.innerHTML = '<button type="button" class="uab-btn" data-action="refresh">Retry scan</button>';
        delete wrap.dataset.scan;
        return;
      }
      status.textContent = trackerNames[key] + " · Paper since " + snap.started_at_kst + stamp + syncStatus(source) +
        (missing.length ? " · Missing quotes or settlements for " + missing.join(", ") : "");
      const same = wrap.dataset.method === key;
      if (same && !original && wrap.dataset.scan === String(source.last_eval_ms)) return;
      const offsets = same ? Array.from(wrap.querySelectorAll(".uab-table-wrap"),n=>[n.scrollLeft,n.scrollTop]) : [];
      wrap.dataset.method = key;
      wrap.dataset.scan = String(source.last_eval_ms);
      const cards = accountCards(acct, missing.length > 0, key);
      wrap.innerHTML = cards + (original ? this.originalDetails(snap) :
        ["transfer","sequential"].includes(key) ? `<div data-trial="${key}">${comparisonDetails(snap,key,source.rules[key])}</div>` :
        `<div data-trial="${key}">${comparisonDetails(snap,key,source.rules[key])}</div>
         <div class="uab-footnote">Same paper accounts as the forward comparison. Long Upbit spot and short perpetual, priced at funded sizes. ${nativeFundingNote} Net if closed includes estimated exit fees. No live orders.</div>`);
      wrap.querySelectorAll(".uab-table-wrap").forEach((n,i)=>{
        if (offsets[i]) [n.scrollLeft, n.scrollTop] = offsets[i];
      });
    }

    originalDetails(snap) {
      const candidates = Array.isArray(snap.candidates) ? snap.candidates : [];
      const positions = Array.isArray(snap.open_positions) ? snap.open_positions : [];
      const trades = Array.isArray(snap.closed_trades) ? snap.closed_trades : [];
      const signals = Array.isArray(snap.entry_signals) ? snap.entry_signals : [];
      const lastEval = snap.last_eval_kst || "—";
      const candidateRows = candidates.length
        ? candidates.map((c) => {
            const cond = c.conditions || {};
            const signal = c.entry_signal;
            const guard = c.all_safeguards_pass;
            const status = signal ? `<span class="uab-pill good">ENTRY SIGNAL</span>` : guard ? `<span class="uab-pill wait">WAITING</span>` : `<span class="uab-pill bad">BLOCKED</span>`;
            return `<tr class="${signal ? "uab-row-hit" : ""}">
              <td>${coinLink(c.symbol)} ${carrySource(c)}</td>
              <td class="uab-num">${Number(c.rank_score || 0).toFixed(1)}</td>
              <td class="uab-num">${fmtSignedPct(c.entry_premium_pct, 3)}</td>
              <td class="uab-num">${carryRate(c,c.funding_8h_pct)}</td>
              <td>${condPillHtml(cond.max_entry_premium && cond.max_entry_premium.status, "PREM")} ${condPillHtml(cond.min_funding_8h && cond.min_funding_8h.status, "FR")} ${condPillHtml(cond.empirical_history && cond.empirical_history.status, "HIST")}</td>
              <td>${status}</td>
            </tr>`;
          }).join("")
        : `<tr><td colspan="6" class="uab-muted">No two-way Upbit/perp quotes available yet.</td></tr>`;
      const positionRows = positions.length
        ? positions.map((p) => `<tr>
            <td>${coinLink(p.symbol)} ${carrySource(p)}</td>
            <td>${esc(p.entry_kst || "—")}</td>
            <td class="uab-num">${fmtDuration(p.hold_sec)}</td>
            <td class="uab-num">${fmtSignedPct(p.entry_premium_pct, 3)} → ${p.last_seen_ms === snap.last_eval_ms ? fmtSignedPct(p.exit_premium_pct, 3) : "—"}</td>
            <td class="uab-num ${Number(p.est_net_pnl_usd) >= 0 ? "uab-pos" : "uab-neg"}">${p.last_seen_ms === snap.last_eval_ms ? fmtSignedUsd(p.est_net_pnl_usd) : "Stale"}</td>
            <td class="uab-num">${p.last_seen_ms === snap.last_eval_ms ? p.margin_ratio_pct.toFixed(1)+"%" : "—"}</td>
          </tr>`).join("")
        : `<tr><td colspan="6" class="uab-muted">No open paper positions. Entry signals are still evaluated independently.</td></tr>`;
      const tradeRows = trades.length
        ? trades.map((t) => `<tr>
            <td>${coinLink(t.symbol)} ${carrySource(t)}</td>
            <td>${esc(t.exit_kst || t.entry_kst || "—")}</td>
            <td>${esc(t.exit_reason || "—")}</td>
            <td class="uab-num ${Number(t.net_pnl_usd) >= 0 ? "uab-pos" : "uab-neg"}">${fmtSignedUsd(t.net_pnl_usd)}</td>
            <td class="uab-num">${fmtSignedPct(t.net_pnl_pct, 3)}</td>
          </tr>`).join("")
        : `<tr><td colspan="5" class="uab-muted">No closed paper trades yet.</td></tr>`;

      return `
        <div class="uab-panel" style="margin:10px 0 0;">
          <h3><span>Live Candidate Ranker</span><span class="uab-sub" style="margin:0;">Position-independent entry signals · evaluated ${esc(lastEval)} · ${Number(snap.eval_count || 0).toLocaleString()} scans</span></h3>
          <div class="uab-table-wrap"><table class="uab-table"><thead><tr><th>Coin / Hedge</th><th class="uab-num">Score</th><th class="uab-num">Entry Prem</th><th class="uab-num">8h equiv.</th><th>Strategy Conditions</th><th>Status</th></tr></thead><tbody>${candidateRows}</tbody></table></div>
        </div>
        <div class="uab-split-2" style="margin-top:10px;">
          <div class="uab-panel"><h3><span>Open Carry Positions (${positions.length})</span><span class="uab-sub" style="margin:0;">Long Upbit ask + short perp bid · live MTM</span></h3><div class="uab-table-wrap"><table class="uab-table"><thead><tr><th>Coin / Hedge</th><th>Entered</th><th>Hold</th><th>Premium</th><th class="uab-num">Net P&amp;L</th><th class="uab-num">Margin</th></tr></thead><tbody>${positionRows}</tbody></table></div></div>
          <div class="uab-panel"><h3><span>Recent Harvests</span><span class="uab-sub" style="margin:0;">${signals.length} entry signals logged · ${trades.length} closed shown</span></h3><div class="uab-table-wrap"><table class="uab-table"><thead><tr><th>Coin</th><th>Closed</th><th>Reason</th><th class="uab-num">Net P&amp;L</th><th class="uab-num">Return</th></tr></thead><tbody>${tradeRows}</tbody></table></div></div>
        </div>
        <div class="uab-footnote">Paper source · <code>/api/upbit/open-wallet-arb/inventory-carry</code> snapshot · ${nativeFundingNote} Strict defaults are entry premium ≤ 0.0% and 8h funding ≥ 0.0%. Replay/paper state cannot model exchange fills, order reconciliation, transfer latency, or account liquidation; those remain execution safeguards. Last tracker evaluation: ${esc(lastEval)}.</div>
      `;
    }

    async saveCarryConfig(resetAccounts = false) {
      if (typeof fetch !== "function" || this.carrySaving || this.carryMethod !== "standalone") return;
      const cfg = this.getCarryConfig();
      const headers = { "Content-Type": "application/json", Accept: "application/json" };
      const token = (typeof window !== "undefined" && window.terminalLockManager && window.terminalLockManager.token) || null;
      if (token) headers.Authorization = `Bearer ${token}`;
      this.carrySaving = true;
      this.carryStatusErr = false;
      this.carryStatusMsg = resetAccounts ? "Resetting paper accounts…" : "Saving paper rules…";
      this.renderCarryControls();
      try {
        const endpoint = resetAccounts
          ? "api/upbit/open-wallet-arb/inventory-carry/reset"
          : "api/upbit/open-wallet-arb/inventory-carry/config";
        const body = resetAccounts
          ? { upbit_capital_usd: cfg.upbit_capital_usd, hedge_capital_usd: cfg.hedge_capital_usd }
          : Object.assign({}, cfg);
        const resp = await fetch(endpoint, { method: "POST", headers, body: JSON.stringify(body) });
        const data = await resp.json().catch(() => null);
        if (!resp.ok || !data || !data.ok) {
          throw new Error((data && data.error) || `HTTP ${resp.status}`);
        }
      if (this.payload && data.inventory_carry) {
          this.payload.inventory_carry = data.inventory_carry;
        }
        this.carryDraft = null;
        this.carryDirty = false;
        this.carryStatusErr = false;
        this.carryStatusMsg = resetAccounts
          ? `Reset paper accounts to $${Number(cfg.upbit_capital_usd).toLocaleString()} Upbit + $${Number(cfg.hedge_capital_usd).toLocaleString()} Hedge.`
          : "Saved dual-account Inventory Carry paper rules.";
      } catch (err) {
        this.carryStatusErr = true;
        this.carryStatusMsg = String((err && err.message) || err);
      } finally {
        this.carrySaving = false;
        this.renderCarryControls();
        this.renderCarryLive();
      }
    }

    onControlChange(event) {
      const el = event.target;
      if (!el || !el.getAttribute) return;
      const carryField = el.getAttribute("data-carry-field");
      if (carryField) {
        const nextCarry = this.getCarryConfig();
        nextCarry[carryField] = el.type === "checkbox" ? Boolean(el.checked) : Number(el.value);
        this.carryDraft = nextCarry;
        this.carryDirty = true;
        this.carryStatusMsg = "Click Save Paper Rules (requires unlocked terminal) to apply to live 24/7 tracker.";
        this.carryStatusErr = false;
        if (
          carryField === "use_min_funding_8h"
          || carryField === "use_max_entry_premium"
          || carryField === "use_take_profit"
          || carryField === "use_funding_bleed_exit"
          || carryField === "hedge_leverage"
          || carryField === "paper_enabled"
        ) {
          this.renderCarryControls();
        } else {
          const msgEl = document.getElementById("uabCarryStatusMsg");
          if (msgEl) {
            msgEl.className = "uab-carry-msg";
            msgEl.textContent = this.carryStatusMsg;
          }
        }
        return;
      }
      const field = el.getAttribute("data-field");
      if (!field) return;
      const next = Object.assign({}, this.config);
      if (el.type === "checkbox") {
        next[field] = Boolean(el.checked);
      } else {
        next[field] = Number(el.value);
      }
      this.config = normalizeConfig(next);
      saveStoredConfig(this.config);
      if (field === "use_max_withdraw_fee" || field === "use_min_vol_krw_b") {
        this.renderControls();
      }
      this.refresh(true);
    }

    onClick(event) {
      const target = event.target;
      if (!target || !target.closest) return;
      const method = target.closest("button[data-method], button[data-view-method]");
      if (method) {
        this.selectCarryMethod(method.dataset.method || method.dataset.viewMethod);
        if (method.dataset.viewMethod) {
          document.getElementById("upbitCarryWrap").scrollIntoView({block:"start"});
          document.querySelector("#uabCarryMethods [aria-pressed=true]")?.focus({preventScroll:true});
        }
        return;
      }
      const ruleButton = target.closest("[data-view-rules]");
      if (ruleButton) {
        const heading = document.getElementById("uabRules-"+ruleButton.dataset.viewRules);
        if (heading) {
          heading.closest("details").open = true;
          heading.focus({preventScroll:true});
          heading.scrollIntoView({block:"start"});
        }
        return;
      }
      const coin = target.closest("[data-premium-coin]");
      if (coin && this.premium) {
        this.premium.input.value = "";
        this.premium.choose(coin.dataset.premiumCoin);
        this.premium.host.scrollIntoView({block:"center"});
        return;
      }
      const restart = target.closest("[data-action='trial-restart']");
      if (restart) {
        this.restartComparison(restart);
        return;
      }
      const carryPreset = target.closest("[data-carry-preset]");
      if (carryPreset) {
        const [u, h] = String(carryPreset.getAttribute("data-carry-preset") || "").split(":").map(Number);
        if (Number.isFinite(u) && Number.isFinite(h)) {
          const nextCarry = this.getCarryConfig();
          nextCarry.upbit_capital_usd = u;
          nextCarry.hedge_capital_usd = h;
          this.carryDraft = nextCarry;
          this.carryDirty = true;
          this.carryStatusErr = false;
          this.carryStatusMsg = `Selected $${u.toLocaleString()} Upbit + $${h.toLocaleString()} Hedge — click Save Paper Rules or Reset Paper Accounts.`;
          this.renderCarryControls();
        }
        return;
      }
      if (target.closest("[data-action='carry-save']")) {
        this.saveCarryConfig(false);
        return;
      }
      if (target.closest("[data-action='carry-reset']")) {
        this.saveCarryConfig(true);
        return;
      }
      const preset = target.closest("[data-size-preset]");
      if (preset) {
        this.config = normalizeConfig(Object.assign({}, this.config, {
          trade_size_usd: Number(preset.getAttribute("data-size-preset")),
        }));
        saveStoredConfig(this.config);
        this.renderControls();
        this.refresh(true);
        return;
      }
      const pbBtn = target.closest("[data-playbook]");
      if (pbBtn) {
        this.config = normalizeConfig(Object.assign({}, this.config, {
          playbook_filter: pbBtn.getAttribute("data-playbook"),
        }));
        saveStoredConfig(this.config);
        this.renderControls();
        this.refresh(true);
        return;
      }
      if (target.closest("[data-action='apply-empirical']")) {
        const derived = (this.payload && this.payload.empirical_insights && this.payload.empirical_insights.derived_strategy_rules) || {};
        this.config = normalizeConfig(Object.assign({}, this.config, {
          playbook_filter: derived.recommended_playbook_filter || "TRANSFER_SQUEEZE",
          max_fut_basis_pct: Number.isFinite(Number(derived.max_fut_basis_pct)) ? Number(derived.max_fut_basis_pct) : -1.0,
          max_funding_8h_pct: Number.isFinite(Number(derived.max_funding_8h_pct)) ? Number(derived.max_funding_8h_pct) : -0.05,
        }));
        saveStoredConfig(this.config);
        this.renderControls();
        this.refresh(true);
        return;
      }
      if (target.closest("[data-action='refresh']")) {
        this.premium?.load();
        this.refresh(true);
        return;
      }
      if (target.closest("[data-action='test-chime']")) {
        playAlertChime();
      }
    }

    checkChime(payload) {
      if (!this.config.chime_enabled || !payload) return [];
      const rows = Array.isArray(payload.open_opportunities) ? payload.open_opportunities : [];
      const triggered = [];
      for (const row of rows) {
        if (!row.alert_qualified) continue;
        const key = `${row.symbol}:${Math.floor(Number(payload.last_scan_ms || 0) / 300000)}`;
        if (!this.chimeSeenIds.has(key)) {
          this.chimeSeenIds.add(key);
          triggered.push(row.symbol);
        }
      }
      if (triggered.length > 0) playAlertChime();
      return triggered;
    }

    applyPayload(payload) {
      this.payload = payload && typeof payload === "object" ? payload : null;
      const body = this.payload || {};
      const sum = body.summary || {};
      this.connected = Boolean(body.connected);
      this.openCount = Number(sum.open_wallet_book_swept) || 0;
      this.blockedCount = Number(sum.blocked_count) || 0;
      this.qualifiedCount = Number(sum.alert_qualified) || 0;
      this.streamError = !body.ok && body.error
        ? String(body.error)
        : (!this.connected && this.openCount === 0 ? (body.error || "Scanner warming up…") : "");
      this.renderCarryControls(true);
      this.renderComparison();
      this.renderCarryLive();
      this.checkChime(this.payload);
    }

    async refresh(userTriggered = false) {
      if (typeof fetch !== "function") return;
      if (this.inflight && !userTriggered) return;
      if (this._abortController) {
        try { this._abortController.abort(); } catch (_) {}
      }
      const seq = ++this._requestSeq;
      const ctrl = typeof AbortController === "function" ? new AbortController() : null;
      this._abortController = ctrl;
      let timedOut = false;
      const timeoutId = ctrl ? setTimeout(() => { timedOut = true; try { ctrl.abort(); } catch (_) {} }, 15000) : 0;
      this.inflight = true;
      try {
        const qs = buildQueryParams(this.config);
        const resp = await fetch(`api/upbit/open-wallet-arb?${qs}`, ctrl ? { signal: ctrl.signal } : {});
        if (!resp.ok) throw new Error(`Upbit arb HTTP ${resp.status}`);
        const data = await resp.json();
        if (seq !== this._requestSeq) return;
        this.applyPayload(data);
      } catch (error) {
        if (seq !== this._requestSeq) return;
        if (!timedOut && error && error.name === "AbortError") return;
        this.streamError = timedOut || (error && error.name === "TimeoutError")
          ? "Scanner request timed out (15s)"
          : String((error && error.message) || error);
      } finally {
        if (timeoutId) clearTimeout(timeoutId);
        if (seq === this._requestSeq) {
          this.inflight = false;
          this._abortController = null;
        }
      }
      if (seq !== this._requestSeq) return;
      if (this.streamError) {
        this.renderComparison();
        this.renderCarryLive();
      }
      this.renderLive();
      if (typeof window !== "undefined" && window.updateMainTabLoading) {
        window.updateMainTabLoading("upbitArb");
      }
    }

    renderLive() {
      if (typeof document === "undefined") return;
      const metaEl = document.getElementById("upbitArbMeta");
      const liveEl = document.getElementById("upbitArbLiveWrap");
      if (!liveEl) return;

      const body = this.payload || {};
      const sum = body.summary || {};
      const usdt = body.usdt_krw || null;
      const stale = Number(body.data_age_ms) > 45000;
      if (metaEl) {
        metaEl.innerHTML = `
          <div>${esc(body.server_time_kst || "Waiting for KST clock")}</div>
          <div class="${stale ? "uab-stale" : ""}">Last scan: ${esc(fmtAge(body.data_age_ms))} (${Number(body.scan_duration_ms) || 0}ms · #${Number(body.scan_count) || 0})</div>
          <div>KRW-USDT: ${usdt ? `${usdt.bid.toLocaleString()} / ${usdt.ask.toLocaleString()} KRW (${usdt.spread_bps.toFixed(1)} bp)` : "—"}</div>
        `;
      }

      const openRows = Array.isArray(body.open_opportunities) ? body.open_opportunities : [];
      const blockedRows = Array.isArray(body.blocked_audit) ? body.blocked_audit : [];
      const activeSpikes = Array.isArray(body.active_spikes) ? body.active_spikes : [];
      const historySpikes = Array.isArray(body.spike_history) ? body.spike_history : [];
      const bestOpen = openRows[0] || null;

      const errHtml = this.streamError
        ? `<div class="uab-error"><span>${esc(this.streamError)}</span><button type="button" class="uab-btn" data-action="refresh">Retry</button></div>`
        : "";

      const qualifiedRows = openRows.filter((r) => r.alert_qualified);
      const alertBanner = qualifiedRows.length > 0
        ? `<div class="uab-alert-banner">OPEN-WALLET SPIKE QUALIFIED (${qualifiedRows.length}): ${qualifiedRows.map((r) => `${esc(r.symbol)} ${fmtSignedPct(r.net_pct)} (${fmtSignedUsd(r.net_usd)} on $${this.config.trade_size_usd}) via ${esc(r.cheapest_network || "?")}`).join(" · ")}</div>`
        : "";

      // Empirical Insights & Adaptive Strategy Panel
      const empIns = body.empirical_insights || null;
      const journalRows = Array.isArray(body.insights_journal) ? body.insights_journal : [];
      let insightsPanelHtml = "";
      if (empIns && Number(empIns.total_spikes) > 0) {
        const derived = empIns.derived_strategy_rules || {};
        const conf = String(empIns.sample_confidence || "LOW");
        const confCls = conf === "HIGH" ? "good" : conf === "MODERATE" ? "info" : "wait";
        const cardsHtml = (empIns.insights || [])
          .map((item) => `<div class="uab-insight-card ${esc(item.severity || "info")}">
              <div class="uab-insight-title">${esc(item.title)}</div>
              <div class="uab-insight-detail">${esc(item.detail)}</div>
              <div class="uab-insight-ev">${esc(item.evidence || "")}</div>
            </div>`)
          .join("");

        const regimeRows = [].concat(empIns.basis_regimes || [], empIns.funding_regimes || [])
          .filter((b) => Number(b.count) > 0)
          .map((b) => {
            const survCls = Number(b.survival_pct) >= 10 ? "uab-pos" : "uab-muted";
            return `<tr>
              <td>${esc(b.label)}</td>
              <td class="uab-num">${Number(b.count)}</td>
              <td class="uab-num">${Number(b.avg_duration_sec).toFixed(0)}s <span class="uab-muted">(max ${esc(fmtDuration(b.max_duration_sec))})</span></td>
              <td class="uab-num ${survCls}">${Number(b.survivable_count)} (${Number(b.survival_pct).toFixed(0)}%)</td>
              <td class="uab-num">${fmtSignedPct(b.avg_peak_net_pct)}</td>
            </tr>`;
          }).join("");

        const symRows = (empIns.symbol_profiles || []).slice(0, 10)
          .map((p) => {
            const pbCls = p.empirical_playbook === "TRANSFER_SQUEEZE" ? "good" : "wait";
            const pbTxt = p.empirical_playbook === "TRANSFER_SQUEEZE" ? "TRANSFER SQUEEZE" : "INVENTORY ONLY";
            const railSurv = Number(p.rail_survivable_count || 0);
            const stdSurv = Number(p.survivable_count || 0);
            const railNote = railSurv > stdSurv
              ? ` <span class="uab-pill info" title="${railSurv} rail-adjusted survivable (≥90s on ≤1m fast rail)">+${railSurv - stdSurv} fast</span>`
              : "";
            return `<tr>
              <td>${coinLink(p.symbol)} <span class="uab-muted">${esc((p.rails || []).join("/"))}</span></td>
              <td class="uab-num">${Number(p.count)}</td>
              <td class="uab-num ${stdSurv > 0 || railSurv > 0 ? "uab-pos" : "uab-muted"}">${stdSurv} (${Number(p.survival_pct).toFixed(0)}%)${railNote}</td>
              <td class="uab-num">${esc(fmtDuration(p.max_duration_sec))}</td>
              <td class="uab-num uab-pos">${fmtSignedPct(p.peak_net_pct)}</td>
              <td><span class="uab-pill ${pbCls}">${pbTxt}</span></td>
            </tr>`;
          }).join("");

        const hourPills = (empIns.kst_hours || []).slice(0, 6)
          .map((h) => {
            const isPeak = (empIns.peak_kst_hours || []).includes(h.hour_int);
            const isNow = Number(empIns.current_kst_hour) === h.hour_int;
            const cls = isNow && isPeak ? "good" : isPeak ? "info" : "muted";
            return `<span class="uab-pill ${cls}">${esc(h.hour_kst)} KST: ${h.count} (${Number(h.share_pct).toFixed(0)}%${h.survivable_count > 0 ? ` · ${h.survivable_count} ≥2m` : ""})</span>`;
          }).join(" ");

        const scoreObj = empIns.assessment_score || null;
        const scoreTotal = scoreObj && Number.isFinite(Number(scoreObj.total)) ? Number(scoreObj.total) : null;
        const scoreCls = scoreTotal !== null ? (scoreTotal >= 78 ? "good" : scoreTotal >= 65 ? "info" : "wait") : "muted";
        const scorePillHtml = scoreTotal !== null
          ? `<span class="uab-pill ${scoreCls}" id="uabAssessmentScorePill" title="Deterministic 0-100 Strategy Readiness Score across Regime Separation, Sample Confidence, Actionable Yield, and Execution Readiness">Score: ${scoreTotal}/100 (${esc(scoreObj.grade || "")})</span>`
          : "";
        let scoreStripHtml = "";
        if (scoreObj && scoreObj.pillars) {
          const p = scoreObj.pillars;
          const pillarDefs = [
            ["Regime Separation", p.regime_separation],
            ["Sample Confidence", p.sample_confidence],
            ["Actionable Yield", p.actionable_yield],
            ["Execution Readiness", p.execution_readiness],
          ];
          const pillarHtml = pillarDefs
            .filter(([, item]) => item)
            .map(([label, item]) => `<span class="uab-score-pillar" title="${esc(item.detail || "")}">${esc(label)}: <strong>${Number(item.score)}/${Number(item.max || 25)}</strong></span>`)
            .join("");
          const gapsTip = Array.isArray(scoreObj.gaps) && scoreObj.gaps.length
            ? `<span class="uab-muted" style="margin-left:auto;" title="${esc(scoreObj.gaps.join(" | "))}">Top gaps: ${esc(scoreObj.gaps[0])}</span>`
            : "";
          scoreStripHtml = `<div class="uab-score-strip" id="uabScoreStrip"><strong>Readiness Score:</strong> ${pillarHtml}${gapsTip}</div>`;
        }

        const lastJournal = journalRows[0] ? `Last journaled: ${esc(journalRows[0].generated_at_kst)} (${journalRows.length} snapshots)` : "Auto-journals every 2h or +5 spikes";
        insightsPanelHtml = `
          <div class="uab-panel" id="upbitArbInsightsPanel">
            <h3>
              <span>
                Periodic Empirical Insights &amp; Adaptive Strategy Model
                ${scorePillHtml}
                <span class="uab-pill ${confCls}">${esc(conf)} SAMPLE (n=${Number(empIns.total_spikes)})</span>
                ${empIns.is_peak_kst_hour_now ? '<span class="uab-pill good">IN PEAK KST WINDOW</span>' : ""}
              </span>
              <span class="uab-sub" style="margin:0;">
                Auto-derived Squeeze Rule: basis ≤ ${Number(derived.max_fut_basis_pct ?? -1).toFixed(1)}% or 8h FR ≤ ${Number(derived.max_funding_8h_pct ?? -0.05).toFixed(2)}%
                (retains ${Number(derived.survivable_retained_count || 0)}/${Number(derived.survivable_total_count || 0)} ≥120s · filters ${Number(derived.fast_burst_rejection_pct || 0).toFixed(0)}% short bursts)
              </span>
            </h3>
            ${scoreStripHtml}
            <div class="uab-insights-cards">${cardsHtml}</div>
            <div class="uab-split-2">
              <div class="uab-table-wrap">
                <table class="uab-table">
                  <thead>
                    <tr>
                      <th>Empirical Regime (≥120s Transfer Test)</th>
                      <th class="uab-num">n</th>
                      <th class="uab-num">Avg Dur</th>
                      <th class="uab-num">≥120s Surv</th>
                      <th class="uab-num">Avg Peak</th>
                    </tr>
                  </thead>
                  <tbody>${regimeRows}</tbody>
                </table>
              </div>
              <div class="uab-table-wrap">
                <table class="uab-table">
                  <thead>
                    <tr>
                      <th>Symbol (Rail)</th>
                      <th class="uab-num">Spikes</th>
                      <th class="uab-num">≥120s</th>
                      <th class="uab-num">Max Dur</th>
                      <th class="uab-num">Peak %</th>
                      <th>Empirical Playbook</th>
                    </tr>
                  </thead>
                  <tbody>${symRows}</tbody>
                </table>
              </div>
            </div>
            <div class="uab-hour-strip">
              <strong>KST Hour Clusters:</strong> ${hourPills || '<span class="uab-muted">—</span>'}
              <span class="uab-muted" style="margin-left:auto;">${lastJournal}</span>
            </div>
          </div>
        `;
      }

      const openBodyHtml = openRows.length
        ? openRows.map((r) => {
            const netCls = r.net_pct > 0 ? "uab-pos" : "uab-neg";
            const netTag = r.cheapest_network
              ? `${esc(r.cheapest_network)}${r.network_verified ? " ✓" : ""}`
              : "—";
            const gasTxt = r.withdraw_fee_usd !== null && r.withdraw_fee_usd !== undefined
              ? `$${Number(r.withdraw_fee_usd).toFixed(2)}`
              : "—";
            const conds = r.conditions || {};
            const pbCond = conds.playbook_regime;
            const statusHtml = r.alert_qualified
              ? `<span class="uab-pill good">QUALIFIED</span>`
              : `${condPillHtml(conds.min_net_pct?.status, "NET")} ${conds.max_withdraw_fee_usd?.status === "WAITING" ? condPillHtml("WAITING", "GAS") : ""} ${conds.min_vol_krw_b?.status === "WAITING" ? condPillHtml("WAITING", "VOL") : ""} ${conds.require_hedge_venue?.status === "WAITING" ? condPillHtml("WAITING", "HEDGE") : ""} ${pbCond && (pbCond.status === "WAITING" || pbCond.status === "UNAVAILABLE") ? condPillHtml(pbCond.status, "PLAYBOOK") : ""}`;
            return `<tr class="${r.alert_qualified ? "uab-row-hit" : ""}">
              <td>${coinLink(r.symbol)}<span class="uab-name">${esc(r.upbit_en || r.binance_name || "")}</span></td>
              <td class="uab-num">${Number(r.vol_24h_krw_b).toFixed(1)}B</td>
              <td class="uab-num">${r.upbit_spread_bps !== null ? `${Number(r.upbit_spread_bps).toFixed(1)} bp` : "—"}</td>
              <td class="uab-num">$${Math.round(Number(r.upbit_l15_depth_usd || 0)).toLocaleString()}</td>
              <td class="uab-num">${fmtSignedPct(r.gross_pct)}</td>
              <td class="uab-num uab-muted">${Number(r.trade_fee_pct).toFixed(2)}% + ${gasTxt} (${netTag})</td>
              <td class="uab-num ${netCls}">${fmtSignedPct(r.net_pct)}</td>
              <td class="uab-num ${netCls}">${fmtSignedUsd(r.net_usd)}</td>
              <td class="uab-num uab-muted">${r.rev_net_pct !== null ? fmtSignedPct(r.rev_net_pct) : "—"}</td>
              <td>${hedgeBadgeHtml(r.hedge_venue, r.bn_funding_8h_pct, r.bn_fut_basis_pct)}</td>
              <td>${playbookBadgeHtml(r.empirical)}</td>
              <td>${statusHtml}</td>
            </tr>`;
          }).join("")
        : `<tr><td colspan="12" class="uab-muted">Waiting for initial L1–L15 order-book sweep…</td></tr>`;

      const combinedSpikes = activeSpikes.concat(historySpikes).slice(0, 50);
      const spikeRowsHtml = combinedSpikes.length
        ? combinedSpikes.map((s) => `<tr>
            <td><span class="uab-pill ${s.status === "ACTIVE" ? "good" : "muted"}">${esc(s.status)}</span></td>
            <td>${coinLink(s.symbol)} <span class="uab-muted">${esc(s.upbit_en || "")}</span></td>
            <td>${esc(s.started_at_kst || "—")}</td>
            <td class="uab-num">${esc(fmtDuration(s.duration_sec))} (${Number(s.samples) || 1}x)</td>
            <td class="uab-num uab-pos">${fmtSignedPct(s.peak_net_pct)}</td>
            <td class="uab-num uab-pos">${fmtSignedUsd(s.peak_net_usd)}</td>
            <td>${esc(s.cheapest_network || "—")} ($${Number(s.withdraw_fee_usd || 0).toFixed(2)})</td>
            <td>${hedgeBadgeHtml(s.hedge_venue, s.bn_funding_8h_pct, s.bn_fut_basis_pct)}</td>
          </tr>`).join("")
        : `<tr><td colspan="8" class="uab-muted">No verified open-wallet spikes ≥ +${Number(sum.recorder_min_net_pct || 0.5).toFixed(2)}% recorded yet. The EC2 daemon logs every spike 24/7 automatically.</td></tr>`;

      const blockedPanelHtml = this.config.show_blocked
        ? `<div class="uab-panel">
            <h3><span>Execution Safeguard Audit — Blocked / Rejected (${blockedRows.length})</span><span class="uab-sub" style="margin:0;">Shown transparently so fake +10%–20% collisions &amp; 가두리 traps never trigger alerts</span></h3>
            <div class="uab-table-wrap">
              <table class="uab-table">
                <thead><tr><th>Symbol</th><th>Upbit vs Binance Name</th><th class="uab-num">Gross %</th><th>Wallet</th><th>Blocking Safeguards</th></tr></thead>
                <tbody>
                  ${blockedRows.length
                    ? blockedRows.map((r) => {
                        const reasons = (r.blocking_safeguards || [])
                          .map((k) => `${k}: ${(r.safeguards && r.safeguards[k] && r.safeguards[k].detail) || "BLOCKED"}`)
                          .join(" · ");
                        return `<tr>
                          <td><span class="uab-sym">${esc(r.symbol)}</span></td>
                          <td>${esc(r.upbit_en || "—")} <span class="uab-muted">vs</span> ${esc(r.binance_name || "—")}</td>
                          <td class="uab-num ${r.gross_pct > 0 ? "uab-pos" : "uab-neg"}">${fmtSignedPct(r.gross_pct)}</td>
                          <td><span class="uab-pill bad">${esc(r.wallet_state || "blocked")}</span></td>
                          <td class="uab-reasons">${esc(reasons)}</td>
                        </tr>`;
                      }).join("")
                    : `<tr><td colspan="5" class="uab-muted">No blocked markets in current scan.</td></tr>`}
                </tbody>
              </table>
            </div>
          </div>`
        : "";

      liveEl.innerHTML = `
        ${errHtml}
        ${alertBanner}
        <div class="uab-safeguard-bar">
          <strong>Hard Execution Safeguards (Always Enforced):</strong>
          <span class="uab-pill good">Binance Spot TRADING</span>
          <span class="uab-pill good">Token Identity Verified</span>
          <span class="uab-pill good">Upbit Wallet Working</span>
          <span class="uab-pill good">No Upbit 유의종목 Warning</span>
          <span class="uab-pill good">Upbit-Safe Withdraw Rail Open</span>
          <span class="uab-pill good">100% L1–L15 Depth Cover</span>
        </div>
        <div class="uab-grid-kpi">
          <div class="uab-kpi">
            <div class="uab-kpi-label">Active Overlap</div>
            <div class="uab-kpi-val">${Number(sum.active_binance_trading) || 0} <span class="uab-sub">markets</span></div>
          </div>
          <div class="uab-kpi">
            <div class="uab-kpi-label">Open-Wallet Swept</div>
            <div class="uab-kpi-val">${Number(sum.open_wallet_book_swept) || 0} <span class="uab-sub">verified L15</span></div>
          </div>
          <div class="uab-kpi">
            <div class="uab-kpi-label">Best Verified Net ($${this.config.trade_size_usd.toLocaleString()})</div>
            <div class="uab-kpi-val ${bestOpen && bestOpen.net_pct > 0 ? "pos" : ""}">${bestOpen ? `${esc(bestOpen.symbol)} ${fmtSignedPct(bestOpen.net_pct)}` : "—"}</div>
          </div>
          <div class="uab-kpi">
            <div class="uab-kpi-label">Qualified Now / 24h Log</div>
            <div class="uab-kpi-val ${qualifiedRows.length > 0 ? "pos" : ""}">${qualifiedRows.length} <span class="uab-sub">/ ${empIns ? Number(empIns.total_spikes) : combinedSpikes.length} logged</span></div>
          </div>
          <div class="uab-kpi">
            <div class="uab-kpi-label">Active Playbook Rule</div>
            <div class="uab-kpi-val" style="font-size:15px;">${esc(this.config.playbook_filter.replace("_", " "))}</div>
          </div>
          <div class="uab-kpi">
            <div class="uab-kpi-label">Safeguard Blocked</div>
            <div class="uab-kpi-val warn">${Number(sum.blocked_count) || 0} <span class="uab-sub">traps filtered</span></div>
          </div>
        </div>
        ${insightsPanelHtml}
        <div class="uab-panel">
          <h3>
            <span>Live Verified Open-Wallet Spreads (Exact $${this.config.trade_size_usd.toLocaleString()} Upbit L1–L15 Sweep)</span>
            <span class="uab-sub" style="margin:0;">Sorted by Net % after Binance spot fee + Upbit fee + withdrawal gas · Playbook scored against live spike history</span>
          </h3>
          <div class="uab-table-wrap">
            <table class="uab-table">
              <thead>
                <tr>
                  <th>Coin</th>
                  <th class="uab-num">24h Vol</th>
                  <th class="uab-num">UP Spr</th>
                  <th class="uab-num">L15 Depth</th>
                  <th class="uab-num">Gross %</th>
                  <th class="uab-num">Fees + Gas (Rail)</th>
                  <th class="uab-num">Net %</th>
                  <th class="uab-num">Net $</th>
                  <th class="uab-num">Rev Net %</th>
                  <th>Hedge, FR &amp; Basis</th>
                  <th>Empirical Playbook</th>
                  <th>Conditions</th>
                </tr>
              </thead>
              <tbody>${openBodyHtml}</tbody>
            </table>
          </div>
          <div class="uab-footnote">
            Sources: ${esc((body.sources && body.sources.upbit_books) || "Upbit L1-L15")} · ${esc((body.sources && body.sources.upbit_wallets) || "Upbit wallet status")} · ${esc((body.sources && body.sources.binance_networks) || "Binance networks")}.
            Read only — never places orders or withdraws funds. Always verify deposit address &amp; Travel Rule eligibility before manual transfer.
          </div>
        </div>
        <div class="uab-panel">
          <h3>
            <span>24/7 Recorded Open-Wallet Spike Log (≥ +${Number(sum.recorder_min_net_pct || 0.5).toFixed(2)}% on $1,000)</span>
            <span class="uab-sub" style="margin:0;">Measures real spike frequency &amp; duration so you verify transfer-time survivability</span>
          </h3>
          <div class="uab-table-wrap">
            <table class="uab-table">
              <thead>
                <tr>
                  <th>State</th>
                  <th>Coin</th>
                  <th>Started (KST)</th>
                  <th class="uab-num">Duration</th>
                  <th class="uab-num">Peak Net %</th>
                  <th class="uab-num">Peak $</th>
                  <th>Rail &amp; Gas</th>
                  <th>Hedge, FR &amp; Basis</th>
                </tr>
              </thead>
              <tbody>${spikeRowsHtml}</tbody>
            </table>
          </div>
        </div>
        ${blockedPanelHtml}
      `;
    }

    start() {
      this.stop();
      this.premium?.start();
      this.refresh(true);
      this.timer = setInterval(() => this.refresh(false), 10000);
    }

    stop() {
      this.premium?.stop();
      if (this.timer) {
        clearInterval(this.timer);
        this.timer = 0;
      }
      if (this._abortController) {
        try { this._abortController.abort(); } catch (_) {}
        this._abortController = null;
      }
      this.inflight = false;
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

  return new UpbitArbTab();
});
