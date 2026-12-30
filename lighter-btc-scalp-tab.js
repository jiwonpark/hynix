(function (root, factory) {
  "use strict";
  const exported = factory(root || {});
  if (typeof module !== "undefined" && module.exports) module.exports = exported;
  if (root) {
    root.LighterBtcScalpPanel = exported.LighterBtcScalpPanel;
    root.createLighterBtcScalpPanel = exported.createLighterBtcScalpPanel;
    const mount = () => {
      root.lighterBtcScalpEngine = exported.autoMount?.();
    };
    if (root.document?.readyState === "loading") {
      root.document.addEventListener("DOMContentLoaded", mount, {once: true});
    } else {
      root.setTimeout?.(mount, 0);
    }
  }
})(typeof window !== "undefined" ? window : globalThis, function (root) {
  "use strict";

  const REFRESH_MS = 10_000;
  const API = "./api/lighter-btc-research";

  function number(value) {
    if (value === null || value === undefined || value === "" || typeof value === "boolean") return null;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (character) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[character]);
  }

  function timeKst(value) {
    const parsed = number(value);
    if (parsed === null) return "time unavailable";
    const milliseconds = parsed < 1e12 ? parsed * 1000 : parsed;
    return `${new Date(milliseconds).toLocaleString("en-CA", {
      timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
    }).replace(",", "")} KST`;
  }

  function statusClass(value) {
    return String(value || "UNAVAILABLE").toLowerCase().replace(/[^a-z]/g, "");
  }

  function fmt(value, digits = 2) {
    const parsed = number(value);
    return parsed === null ? "UNAVAILABLE" : parsed.toFixed(digits);
  }

  class LighterBtcScalpPanel {
    constructor(host, options = {}) {
      if (!host) throw new Error("LighterBtcScalpPanel requires a host");
      this.host = host;
      this.fetchImpl = options.fetchImpl || root.fetch?.bind(root);
      this.tokenProvider = options.tokenProvider || (() => root.terminalLockManager?.token || null);
      this.storage = options.storage || root.localStorage || null;
      this.pollTimer = null;
      this.active = false;
      this.mounted = false;
      this.status = null;
      this.replay = null;
      this.error = null;
      this.editUnlocked = false;
      this.dirty = false;
      this.refreshInFlight = false;
    }

    markup() {
      return `<section class="lbs-panel" aria-label="Lighter BTC lead lag scalping research">
        <style>
          .lbs-panel{margin-top:14px;padding:14px;background:#111923;border:1px solid #253242;border-radius:10px;color:#e4edf6;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
          .lbs-panel *{box-sizing:border-box}.lbs-head{display:flex;justify-content:space-between;gap:12px;align-items:flex-start;flex-wrap:wrap;border-bottom:1px solid #253242;padding-bottom:10px}.lbs-panel h3{margin:0;font-size:16px}.lbs-panel h4{margin:12px 0 6px;font-size:12px;color:#b8d9ff}.lbs-kicker{font-size:10px;color:#76baff;letter-spacing:.08em;font-weight:800;text-transform:uppercase;margin-bottom:3px}.lbs-sub,.lbs-source,.lbs-note{color:#9aaec2;font-size:11px;line-height:1.5}.lbs-actions{display:flex;gap:7px;align-items:center;flex-wrap:wrap}.lbs-btn{border:1px solid #31445c;background:#162332;color:#76baff;border-radius:6px;padding:6px 9px;font-weight:700;cursor:pointer}.lbs-btn:disabled{opacity:.45;cursor:not-allowed}.lbs-pill{padding:4px 7px;border-radius:5px;background:#45232e;color:#ffbd61;border:1px solid #84522a;font-size:10px;font-weight:900;letter-spacing:.06em}.lbs-readiness{display:flex;gap:16px;flex-wrap:wrap;padding:8px 0 2px;color:#9aaec2;font-size:11px}.lbs-readiness strong{color:#e4edf6}.lbs-model-banner{display:grid;grid-template-columns:1.35fr repeat(3,minmax(120px,1fr));gap:8px;margin:10px 0}.lbs-model-banner>div{background:#101e2c;border:1px solid #253242;border-radius:7px;padding:10px;min-width:0}.lbs-eyebrow{display:block;color:#9aaec2;font-size:10px;text-transform:uppercase;letter-spacing:.03em}.lbs-model-banner strong{display:block;margin-top:4px;font-size:17px;overflow-wrap:anywhere}.lbs-model-banner small{display:block;color:#9aaec2;font-size:11px;line-height:1.4;margin-top:3px}.lbs-replay{display:grid;grid-template-columns:repeat(4,minmax(110px,1fr));gap:8px}.lbs-card{background:#101e2c;border:1px solid #253242;border-radius:7px;padding:9px}.lbs-card span{display:block;color:#9aaec2;font-size:10px;text-transform:uppercase}.lbs-card strong{display:block;margin-top:4px;font-size:17px;overflow-wrap:anywhere}.lbs-table{width:100%;border-collapse:collapse;font-size:11px}.lbs-table th,.lbs-table td{padding:6px;border-bottom:1px solid #253242;text-align:right}.lbs-table th:first-child,.lbs-table td:first-child{text-align:left}.lbs-state{font-weight:800}.lbs-state.pass,.lbs-state.complete{color:#6de6c3}.lbs-state.waiting,.lbs-state.halted{color:#ffd79f}.lbs-state.off,.lbs-state.unavailable{color:#9aaec2}.lbs-state.blocked,.lbs-state.unresolvedexit{color:#ff8188}.lbs-columns{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:12px;margin-top:10px}.lbs-box{background:#101e2c;border:1px solid #253242;border-radius:7px;padding:10px;min-width:0}.lbs-control{display:grid;grid-template-columns:minmax(150px,1fr) 74px minmax(90px,.7fr);gap:7px;align-items:center;padding:7px 0;border-bottom:1px solid #253242;font-size:11px}.lbs-control input[type=number]{width:100%;background:#0b1017;color:#e4edf6;border:1px solid #31445c;border-radius:4px;padding:5px}.lbs-control input:disabled{opacity:.55}.lbs-footer{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-top:9px}.lbs-warning{background:#33261b;color:#ffd79f;border-radius:5px;padding:8px;font-size:11px;line-height:1.45;margin-top:9px}.lbs-error{color:#ff8188;font-size:11px;margin-top:6px;min-height:16px}.lbs-panel .scroll{overflow:auto;max-height:230px}@media(max-width:760px){.lbs-model-banner{grid-template-columns:repeat(2,minmax(120px,1fr))}.lbs-model-banner>div:first-child{grid-column:1/-1}.lbs-replay{grid-template-columns:repeat(2,minmax(120px,1fr))}.lbs-columns{grid-template-columns:1fr}.lbs-control{grid-template-columns:minmax(130px,1fr) 62px minmax(90px,.7fr)}}
          .lbs-positive{color:#6de6c3}.lbs-negative{color:#ff8188}
        </style>
        <div class="lbs-head"><div><div class="lbs-kicker">LIGHTER / ORDER-FLOW LAB</div><h3>BTC lead-lag paper replay</h3><div class="lbs-sub">Binance + Bybit → Lighter · causal 50 ms grid · rule-based paper IOC simulator</div></div><div class="lbs-actions"><span class="lbs-pill">PAPER ONLY</span><button type="button" class="lbs-btn" data-lbs-ref="refresh">Refresh</button></div></div>
        <div class="lbs-readiness"><span>Capture usable: <strong data-lbs-ref="captureReady">waiting</strong></span><span>Replay usable: <strong data-lbs-ref="replayReady">waiting</strong></span><span>Live execution: <strong>blocked</strong></span></div>
        <div class="lbs-model-banner" aria-label="Real-time BTC lead-lag paper replay status">
          <div><span class="lbs-eyebrow">Collector · recent capture</span><strong data-lbs-ref="capture">WAITING</strong><small data-lbs-ref="captureSource">Waiting for validated books</small></div>
          <div><span class="lbs-eyebrow">Replay coverage</span><strong data-lbs-ref="signals">—</strong><small data-lbs-ref="fillSource">Independent entry signals · no fills implied</small></div>
          <div><span class="lbs-eyebrow">Latest decision · paper only</span><strong data-lbs-ref="decision">WAITING</strong><small data-lbs-ref="decisionHelp">Waiting for a validated three-venue evaluation</small></div>
          <div><span class="lbs-eyebrow">Latest book used</span><strong data-lbs-ref="bookAge">—</strong><small data-lbs-ref="bookSource">Source time unavailable</small></div>
        </div>
        <div class="lbs-source" data-lbs-ref="source">SOURCE · unavailable</div><div class="lbs-error" data-lbs-ref="error"></div>
        <div class="lbs-box" style="margin-top:10px"><h4>Paper replay · simulated account</h4><div class="lbs-replay"><div class="lbs-card"><span>Base net P&amp;L</span><strong data-lbs-ref="net">UNAVAILABLE</strong><small class="lbs-source">after modeled operating cost</small></div><div class="lbs-card"><span>Trading P&amp;L</span><strong data-lbs-ref="trading">UNAVAILABLE</strong><small class="lbs-source">before operating cost</small></div><div class="lbs-card"><span>Replay cost</span><strong data-lbs-ref="cost">UNAVAILABLE</strong><small class="lbs-source">fixed assumption in this sample</small></div><div class="lbs-card"><span>Base fills / trades</span><strong data-lbs-ref="fills">UNAVAILABLE</strong><small class="lbs-source">executable book simulation</small></div></div></div>
        <div class="lbs-box" style="margin-top:10px"><h4>Execution scenarios</h4><div class="scroll"><table class="lbs-table"><thead><tr><th>Scenario</th><th>Delay</th><th>Depth</th><th>Trades</th><th>Net</th><th>State</th></tr></thead><tbody data-lbs-ref="scenarios"><tr><td colspan="6">UNAVAILABLE</td></tr></tbody></table></div></div>
        <div class="lbs-columns"><div class="lbs-box"><h4>Optional strategy conditions</h4><div class="lbs-note">These switches and thresholds are evaluated in the live capture and replay paths. They are not execution safeguards.</div><div data-lbs-ref="conditions"><div class="lbs-note">Loading condition schema…</div></div><div class="lbs-footer"><label><input type="checkbox" data-lbs-ref="unlock"> Unlock authenticated edits</label><button type="button" class="lbs-btn" data-lbs-ref="save" disabled>Save conditions</button></div><div class="lbs-note" data-lbs-ref="saveMessage">READ-ONLY until the terminal is unlocked</div></div><div class="lbs-box"><h4>Execution safeguards / live boundary</h4><div class="lbs-warning">Replay cannot model live-only checks such as exchange acknowledgement, account reconciliation, unknown-order resolution, real queue position, or actual funding settlement. Those checks remain separate from optional strategy conditions.</div><table class="lbs-table"><tbody data-lbs-ref="safeguards"><tr><td>UNAVAILABLE</td></tr></tbody></table><div class="lbs-source" data-lbs-ref="audit">AUDIT · unavailable</div></div></div>
      </section>`;
    }

    mount() {
      if (this.mounted) return this;
      this.host.insertAdjacentHTML?.("beforeend", this.markup());
      const panel = this.host.querySelector?.(".lbs-panel");
      this.refs = {};
      panel?.querySelectorAll?.("[data-lbs-ref]").forEach((element) => { this.refs[element.getAttribute("data-lbs-ref")] = element; });
      this.refs.refresh?.addEventListener("click", () => this.refresh());
      this.refs.unlock?.addEventListener("change", () => { this.editUnlocked = this.refs.unlock.checked === true; this.syncControls(); });
      this.refs.save?.addEventListener("click", () => this.save());
      this.mounted = true;
      this.render();
      return this;
    }

    async request(path, options = {}) {
      if (typeof this.fetchImpl !== "function") throw new Error("Fetch API unavailable");
      const headers = {Accept: "application/json", ...(options.headers || {})};
      const token = this.tokenProvider();
      if (token) headers.Authorization = `Bearer ${token}`;
      if (options.body !== undefined) headers["Content-Type"] = "application/json";
      const controller = typeof root.AbortController === "function" ? new root.AbortController() : null;
      // The replay is deliberately serialized with the micro lab and can
      // take longer than a status read during a cold start. Keep both budgets
      // bounded without aborting a valid replay just after the backend has
      // finished the expensive pure-Python calculation.
      const timeoutMs = Number.isFinite(Number(options.timeoutMs))
        ? Math.max(1_000, Number(options.timeoutMs))
        : path.includes("/replay") ? 30_000 : 20_000;
      const timeout = controller ? root.setTimeout?.(() => controller.abort(), timeoutMs) : null;
      try {
        const requestOptions = {method: options.method || "GET", headers, body: options.body === undefined ? undefined : JSON.stringify(options.body)};
        if (controller) requestOptions.signal = controller.signal;
        const response = await this.fetchImpl(`${API}${path}`, requestOptions);
        const payload = await response.json().catch(() => null);
        if (!response.ok || payload?.success === false) throw new Error(payload?.error || `HTTP ${response.status}`);
        return payload;
      } catch (error) {
        if (controller?.signal?.aborted) throw new Error(`Request timed out after ${Math.round(timeoutMs / 1000)}s`);
        throw error;
      } finally {
        if (timeout) root.clearTimeout?.(timeout);
      }
    }

    async refresh() {
      this.mount();
      if (this.refreshInFlight) return false;
      this.refreshInFlight = true;
      try {
        const [statusResult, replayResult] = await Promise.allSettled([this.request("/status"), this.request("/replay?limit=10000")]);
        const errors = [];
        if (statusResult.status === "fulfilled") this.status = statusResult.value;
        else errors.push(`status: ${statusResult.reason?.message || statusResult.reason || "unavailable"}`);
        if (replayResult.status === "fulfilled") {
          this.replay = replayResult.value;
          this.renderMarkers();
        } else errors.push(`replay: ${replayResult.reason?.message || replayResult.reason || "unavailable"}`);
        this.error = errors.length ? errors.join(" · ") : null;
        this.render();
        return statusResult.status === "fulfilled";
      } finally {
        this.refreshInFlight = false;
      }
    }

    render() {
      if (!this.mounted) return;
      const status = this.status || {};
      const replay = this.replay || {};
      const recorder = status.recorder || {};
      const stale = status.stale === true;
      const venues = recorder.venues || {};
      const connected = ["lighter", "binance", "bybit"].filter((venue) => venues[venue]?.connected && venues[venue]?.book_valid).length;
      const captureState = stale ? `${connected}/3 · STALE` : `${connected}/3 · ${connected === 3 ? "READY" : "WAITING"}`;
      this.refs.capture.textContent = captureState;
      this.refs.captureReady.textContent = stale ? "STALE" : connected === 3 ? "PASS" : "WAITING";
      this.refs.captureSource.textContent = `frames ${recorder.frames_in_memory ?? 0} · latest ${timeKst(recorder.latest_timestamp_ms)}`;
      this.refs.signals.textContent = Array.isArray(replay.entry_signals) ? replay.entry_signals.length.toLocaleString() : "UNAVAILABLE";
      const base = replay.scenarios?.base || {};
      this.refs.fills.textContent = `${Array.isArray(base.fills) ? base.fills.length : 0} / ${Array.isArray(base.trades) ? base.trades.length : 0}`;
      this.refs.replayReady.textContent = replay.success === true ? "PASS" : "WAITING";
      this.refs.fillSource.textContent = replay.source?.frame_count ? `${replay.source.frame_count.toLocaleString()} frames · ${replay.source.grid_ms} ms grid · signals independent of fills` : "No completed replay frames";
      const net = number(base.net_pnl_usd);
      this.refs.net.textContent = net === null ? "UNAVAILABLE" : `${net >= 0 ? "+" : ""}$${net.toFixed(2)}`;
      this.refs.net.className = net === null ? "" : net >= 0 ? "lbs-positive" : "lbs-negative";
      const trading = number(base.trading_pnl_usd);
      this.refs.trading.textContent = trading === null ? "UNAVAILABLE" : `${trading >= 0 ? "+" : ""}$${trading.toFixed(2)}`;
      this.refs.trading.className = trading === null ? "" : trading >= 0 ? "lbs-positive" : "lbs-negative";
      const operatingCost = number(base.operating_cost_usd);
      this.refs.cost.textContent = operatingCost === null ? "UNAVAILABLE" : `-$${operatingCost.toFixed(2)}`;
      this.refs.cost.className = operatingCost === null ? "" : "lbs-negative";
      const latest = status.latest_evaluation || {};
      const side = number(latest.candidate_side);
      const decision = latest.entry_signal === true ? `${side > 0 ? "LONG" : "SHORT"} SIGNAL` : latest.strategy_signal === true ? `${side > 0 ? "LONG" : "SHORT"} SETUP` : latest.quality?.pass === false ? "WAITING" : "NO SIGNAL";
      this.refs.decision.textContent = decision;
      this.refs.decision.className = latest.entry_signal === true ? "lbs-positive" : latest.quality?.pass === false ? "lbs-state waiting" : "";
      const decisionGap = number(latest.metrics?.gap_bps);
      this.refs.decisionHelp.textContent = decisionGap === null ? "Signal metrics unavailable" : `gap ${decisionGap.toFixed(2)} bps · quality ${latest.quality?.pass === true ? "PASS" : "WAITING"}`;
      const bookTimestamp = number(latest.source_timestamp_ms ?? recorder.latest_timestamp_ms);
      const serverTimestamp = number(status.server_time_ms) ?? Date.now();
      const age = bookTimestamp === null ? null : Math.max(0, serverTimestamp - bookTimestamp);
      this.refs.bookAge.textContent = age === null ? "—" : `${age.toLocaleString()} ms`;
      this.refs.bookSource.textContent = bookTimestamp === null ? "Source time unavailable" : `${timeKst(bookTimestamp)}${stale ? " · STALE" : ""}`;
      this.refs.source.textContent = `SOURCE · ${replay.source?.type || "THREE_VENUE_RAW_AVAILABILITY_FRAMES"} · ${timeKst(replay.source?.latest_timestamp_ms || status.timestamp_ms)}${stale ? " · STALE" : ""}`;
      this.refs.error.textContent = this.error ? `SCALP RESEARCH · ${this.error}` : "";
      this.renderScenarios(replay.scenarios || {});
      this.renderConditions(status.config || {});
      this.renderSafeguards(status);
      this.refs.audit.textContent = `AUDIT · ${replay.audit?.decision_stream_independent_of_positions ? "signal stream independent of positions" : "unavailable"} · no orders submitted · ${timeKst(status.server_time_ms)}`;
    }

    renderScenarios(scenarios) {
      const labels = {base: "Base", moderate: "Moderate", severe: "Severe", size_250: "$250 size", size_5000: "$5,000 size"};
      const rows = Object.entries(labels).map(([key, label]) => {
        const row = scenarios[key] || {};
        const assumptions = row.assumptions || {};
        const net = number(row.net_pnl_usd);
        const state = row.unresolved ? "UNRESOLVED EXIT" : row.halted ? `HALTED · ${row.halted_reason || "risk"}` : "COMPLETE";
        const stateClass = row.unresolved ? "blocked" : row.halted ? "halted" : "complete";
        return `<tr><td>${label}</td><td>${fmt(assumptions.delay_ms, 0)} ms</td><td>${fmt((assumptions.depth_fraction || 0) * 100, 0)}%</td><td>${Array.isArray(row.trades) ? row.trades.length : 0}</td><td>${net === null ? "UNAVAILABLE" : `${net >= 0 ? "+" : ""}$${net.toFixed(2)}`}</td><td class="lbs-state ${stateClass}">${state}</td></tr>`;
      }).join("");
      this.refs.scenarios.innerHTML = rows || '<tr><td colspan="6">No replay scenarios available</td></tr>';
    }

    renderConditions(schema) {
      const latest = this.status?.latest_evaluation?.conditions || {};
      const conditions = Array.isArray(schema.conditions) ? schema.conditions : [];
      if (!conditions.length) {
        this.refs.conditions.innerHTML = '<div class="lbs-note">Condition schema unavailable</div>';
        return;
      }
      this.refs.conditions.innerHTML = conditions.map((condition) => {
        const key = String(condition.key);
        const threshold = condition.threshold || {};
        const live = latest[key] || {};
        return `<label class="lbs-control" data-lbs-condition="${escapeHtml(key)}"><span>${escapeHtml(condition.label)}<small class="lbs-source">${escapeHtml(live.state || "UNAVAILABLE")} · source ${escapeHtml(live.source || condition.source || "unavailable")} · ${timeKst(live.source_timestamp_ms)}</small></span><input type="checkbox" data-lbs-enabled="${escapeHtml(key)}" ${condition.enabled ? "checked" : ""} ${this.editUnlocked ? "" : "disabled"}><input type="number" data-lbs-threshold="${escapeHtml(key)}" value="${escapeHtml(threshold.value)}" min="${escapeHtml(threshold.min)}" max="${escapeHtml(threshold.max)}" step="${escapeHtml(threshold.step)}" ${this.editUnlocked ? "" : "disabled"}></label>`;
      }).join("");
      this.syncControls();
    }

    syncControls() {
      this.host.querySelectorAll?.("[data-lbs-enabled],[data-lbs-threshold]").forEach((control) => { control.disabled = !this.editUnlocked; });
      if (this.refs.save) this.refs.save.disabled = !this.editUnlocked;
    }

    renderSafeguards(status) {
      const rows = Object.entries(status.safeguards || {}).map(([key, value]) => `<tr><td>${escapeHtml(key.replace(/_/g, " "))}</td><td class="lbs-state ${statusClass(value.state)}">${escapeHtml(value.state || "UNAVAILABLE")}</td><td>${escapeHtml(value.detail || "")}</td></tr>`).join("");
      this.refs.safeguards.innerHTML = rows || '<tr><td colspan="3">Safeguards unavailable</td></tr>';
    }

    async save() {
      const conditions = [];
      this.host.querySelectorAll?.("[data-lbs-condition]").forEach((row) => {
        const key = row.getAttribute("data-lbs-condition");
        const enabled = row.querySelector(`[data-lbs-enabled="${key}"]`);
        const threshold = row.querySelector(`[data-lbs-threshold="${key}"]`);
        conditions.push({key, enabled: enabled?.checked === true, threshold: number(threshold?.value)});
      });
      try {
        await this.request("/config", {method: "POST", body: {conditions}});
        this.dirty = false;
        this.refs.saveMessage.textContent = "SAVED · paper replay will use the new conditions";
        await this.refresh();
      } catch (error) {
        this.refs.saveMessage.textContent = `SAVE FAILED · ${error?.message || error}`;
      }
    }

    renderMarkers() {
      const engine = root.lighterMicroEngine;
      const utils = root.LighterMicroTabUtils;
      const bars = engine?.bars || [];
      const interval = engine?.interval || "1m";
      if (!engine?.setExternalEntryMarkers || !utils?.containingCandleTime) return;
      const markers = (this.replay?.entry_signals || []).map((signal) => {
        const timestamp = number(signal.time ?? (number(signal.timestamp_ms) === null ? null : number(signal.timestamp_ms) / 1000));
        const candle = utils.containingCandleTime(bars, timestamp, interval);
        const side = number(signal.side);
        if (timestamp === null || candle === null || side === null) return null;
        return {time: candle, position: side > 0 ? "belowBar" : "aboveBar", shape: side > 0 ? "arrowUp" : "arrowDown", color: side > 0 ? "#22c55e" : "#ef4444", text: "LL"};
      }).filter(Boolean);
      engine.setExternalEntryMarkers(markers);
    }

    onTabActivated() {
      this.mount();
      if (this.active) return this.refresh();
      this.active = true;
      // This panel shares the Order-Flow Lab screen with the micro terminal.
      // Wait for that terminal's critical account/L2/chart cycle and any
      // initial replay before starting another CPU-heavy replay. Otherwise a
      // cold tab opens both replays at once and starves the single API worker.
      const micro = root.lighterMicroEngine;
      const waitForMicro = async () => {
        const deadline = Date.now() + 45_000;
        while (this.active && micro && Date.now() < deadline) {
          const pending = micro.refreshPromise;
          if (pending) await pending.catch(() => false);
          if (!micro.refreshPromise && !micro.replayLoading) break;
          await new Promise((resolve) => root.setTimeout?.(resolve, 50));
        }
      };
      const startup = (async () => {
        await waitForMicro();
        if (!this.active) return false;
        return this.refresh();
      })();
      this.pollTimer = setInterval(() => { if (this.active && !root.document?.hidden) this.refresh(); }, REFRESH_MS);
      return startup;
    }

    onTabDeactivated() {
      this.active = false;
      if (this.pollTimer) clearInterval(this.pollTimer);
      this.pollTimer = null;
    }
  }

  function createLighterBtcScalpPanel(host, options = {}) {
    const element = typeof host === "string" ? root.document?.querySelector?.(host) : host;
    if (!element) throw new Error("Lighter BTC scalp host not found");
    return new LighterBtcScalpPanel(element, options).mount();
  }

  function autoMount() {
    const host = root.document?.getElementById?.("tabContentLighterMicro");
    if (!host) return null;
    if (host.lighterBtcScalpPanel) return host.lighterBtcScalpPanel;
    const panel = createLighterBtcScalpPanel(host);
    host.lighterBtcScalpPanel = panel;
    return panel;
  }

  return {LighterBtcScalpPanel, createLighterBtcScalpPanel, autoMount};
});
