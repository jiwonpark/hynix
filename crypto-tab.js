(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const STORAGE_KEY = "skhynix_crypto_virtual_ledger_v2";
  const STRATEGY_STORAGE_KEY = "skhynix_crypto_selected_strategy";
  const safeStorage = {
    getItem: (key) => {
      try { return typeof localStorage !== "undefined" ? localStorage.getItem(key) : null; } catch (_) { return null; }
    },
    setItem: (key, val) => {
      try { if (typeof localStorage !== "undefined") localStorage.setItem(key, val); } catch (_) {}
    }
  };
  const lid = (id) => $(`crypto_${id}`);
  const KST_TIME_ZONE = "Asia/Seoul";

  function formatKstDateTime(value, includeDate = true) {
    const date = value instanceof Date ? value : new Date(value);
    const options = includeDate
      ? { timeZone: KST_TIME_ZONE, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }
      : { timeZone: KST_TIME_ZONE, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false };
    return `${date.toLocaleString("en-CA", options).replace(",", "")} KST`;
  }

  function formatKstChartTime(unixSeconds) {
    return new Date(Number(unixSeconds) * 1000).toLocaleString("en-CA", {
      timeZone: KST_TIME_ZONE, month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", hour12: false,
    }).replace(",", "");
  }

  function getApiPrefix() {
    return (typeof window !== "undefined" && window.location && window.location.pathname && window.location.pathname.startsWith("/skhynix")) ? "/skhynix" : "";
  }

  function safeAlignTime(bars, timestamp) {
    return (typeof TerminalCommon !== "undefined" && typeof TerminalCommon.alignTime === "function")
      ? TerminalCommon.alignTime(bars, timestamp)
      : Number(timestamp);
  }

  function chartMaPeriodOptions(selected, chartPeriods = [7, 24, 60]) {
    const value = Number(selected);
    const periods = [...chartPeriods];
    if (Number.isFinite(value) && !periods.includes(value)) periods.push(value);
    return periods.map((period) => `<option value="${period}"${period === value ? " selected" : ""}>MA${period}${[7, 24, 60].includes(period) ? " · chart line" : " · saved custom"}</option>`).join("");
  }

  function setMaPeriodSelectValue(select, value) {
    if (!select) return false;
    const text = String(Number(value));
    if (select.options && ![...select.options].some((option) => option.value === text)) {
      const option = document.createElement("option");
      option.value = text;
      option.textContent = `MA${text} · saved custom`;
      select.appendChild(option);
    }
    if (select.value === text) return false;
    select.value = text;
    return true;
  }

  function replaceMaPeriodInput(input) {
    if (!input || input.tagName === "SELECT") return input;
    const select = document.createElement("select");
    select.id = input.id;
    select.setAttribute("aria-label", input.getAttribute("aria-label") || "SMA period");
    select.style.cssText = input.style.cssText;
    select.style.width = "130px";
    select.innerHTML = chartMaPeriodOptions(input.value || 60);
    if (typeof input.replaceWith === "function") input.replaceWith(select);
    else if (typeof input.parentNode?.replaceChild === "function") input.parentNode.replaceChild(select, input);
    else return input;
    return select;
  }

  async function api(path, options = {}) {
    const prefix = getApiPrefix();
    const response = await fetch(`${prefix}${path}`, options);
    const ct = (response.headers && typeof response.headers.get === "function" ? response.headers.get("content-type") : "application/json") || "";
    let payload = null;
    if (ct.includes("application/json")) {
      payload = await response.json().catch(() => null);
    }
    if (!response.ok) {
      const errText = (payload && (payload.error || payload.message || payload.detail)) || `HTTP ${response.status}`;
      throw new Error(errText);
    }
    if (payload === null) {
      throw new Error("Invalid API response format (non-JSON)");
    }
    return payload;
  }

  async function apiPost(path, body) {
    const token = window.terminalLockManager?.token;
    if (!token) throw new Error("Unlock the terminal first");
    const prefix = getApiPrefix();
    const response = await fetch(`${prefix}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify(body),
    });
    const ct = (response.headers && typeof response.headers.get === "function" ? response.headers.get("content-type") : "application/json") || "";
    let payload = null;
    if (ct.includes("application/json")) {
      payload = await response.json().catch(() => null);
    }
    if (!response.ok) {
      const errText = (payload && (payload.error || payload.message || payload.detail)) || `HTTP ${response.status}`;
      throw new Error(errText);
    }
    if (payload === null) {
      throw new Error("Invalid API response format (non-JSON)");
    }
    return payload;
  }

  const cryptoEngine = {
    initialized: false,
    chart: null,
    series: null,
    assetChart: null,
    assetSeries: null,
    maSeries: {},
    _currentMaData: null,
    _currentMacd: null,
    trendRanges: [],
    maVisibility: { 7: true, 24: true, 60: true },
    executionChartFrame: null,
    executionChartController: null,
    activeHoveredExecutionMarkerTime: null,
    activeHoveredExecutionMarkerKey: null,
    activeHoveredPairKey: null,
    selectedExecutionMarkerTime: null,
    selectedExecutionMarkerKey: null,
    selectedPairKey: null,
    rawExecutionMarkers: [],
    selectedSymbol: "BTCUSDT",
    supportedSymbols: ["BTCUSDT", "ETHUSDT", "SOLUSDT", "DOGEUSDT", "XRPUSDT"],
    currentRatio: null,
    currentAdrPrice: null,
    currentDomesticPrice: null,
    entries: [],
    ledger: [],
    bars: [],
    actualMarkers: [],
    backtestMarkers: [],
    showActualMarkers: true,
    showVirtualMarkers: true,
    groupTradesAsRange: (typeof localStorage !== "undefined" && localStorage.getItem("crypto_group_trades_as_range") === "true"),
    interval: "5m",
    smallTrendInterval: "5m",
    bigTrendInterval: "1h",
    currentTier: 2,
    botState: null,
    accountDataReady: false,

    tiers: {
      1: {
        name: "Tier 1: Conservative (1.0x)",
        badge: "CONSERVATIVE · 1.0x",
        leverage: 1.0,
        spacingPct: 0.005,
        rungCount: 5,
        notional: 250,
        minProfit: 0.50,
      },
      2: {
        name: "Tier 2: Single-Leg Quant (2.0x)",
        badge: "BALANCED · 2.0x",
        leverage: 2.0,
        spacingPct: 0.003,
        rungCount: 8,
        notional: 500,
        minProfit: 1.00,
      },
      3: {
        name: "Tier 3: High-Frequency (3.0x)",
        badge: "OPPORTUNISTIC · 3.0x",
        leverage: 3.0,
        spacingPct: 0.002,
        rungCount: 12,
        notional: 1000,
        minProfit: 2.00,
      }
    },
    currentParadigm: "ou_quant",
    paradigms: {
      grid: {
        id: "grid",
        name: "Dynamic Grid",
        icon: "🏛️",
        badge: "SINGLE-LEG VOLATILITY HARVESTER",
        title: "➕ Dip Scale-In (Buy Rung / Lower Harvester)",
        desc: "Paper entry: completed price is at least the selected Z-score distance from the prior 24-bar mean. Optional replay filters appear below.",
        tpTitle: "🎯 Mean-Reversion Exit",
        tpDesc: "Paper exit: price returns within the selected Z-score band. Optional replay filters appear below.",
        entryLabels: {
          rowCondEntryMaStretch: "1. Grid Band Trigger (Upper Rung ≥ +0.12%)",
          rowCondEntryBase: "2. ATR Dynamic Volatility Spacing",
          rowCondEntryPeak: "3. 5m Peak Rollover Filter (Exhaustion Gate)",
          rowCondEntryMaStack5m: "4. 5m Micro-Trend Neutrality Confirmation",
          rowCondEntryMaStack1h: "5. 1h Macro Divergence Boundary",
          rowCondEntryCapacity: "6. Max Active Grid Tiers (Cap: 8 Rungs)",
          rowCondEntryLeverage: "7. Fixed 1.0x Position Sizing",
          rowCondEntryMargin: "8. Buffered Margin Reserve (≥ 125%)",
          rowCondEntryEngine: "9. Grid Engine State & Configured Rate Limit",
          rowCondEntryGuard: "10. Anti-Whipsaw Bar Cadence (1 bar/rung)",
        },
        exitLabels: {
          rowCondExitConvergence: "1. Benchmark Convergence (≤ Target Price)",
          rowCondExitDwell: "2. Anti-Churn Dwell Time (≥ 4 Bars Hold)",
          rowCondExitBottoming: "3. Bottoming-Out Momentum Inflection",
          rowCondExitNetPnl: "4. Zero-Loss Hurdle (> +$0.05 / tranche)",
          rowCondExitActive: "5. Core Inventory Ratchet (+0.01 / +0.20)",
          rowCondExitMaStack5m: "6. 5m Exit Stack Alignment",
          rowCondExitMaStack1h: "7. 1h Macro Sizing Neutralization",
          rowCondExitPosition: "8. Position Symmetry Gate",
        },
        researchLabels: {
          valCondEntryMaStretch: "Replay: require selected Upper Rung Z",
          valCondEntryBase: "Replay: require +0.10pt dynamic spacing",
          valCondEntryPeak: "Replay: require z-score rollover",
          valCondEntryMaStack5m: "Replay: require MA7 / MA24 alignment",
          valCondExitConvergence: "Replay: require selected Exit Z",
          valCondExitDwell: "Replay: minimum four bars held",
          valCondExitBottoming: "Replay: require convergence rollover",
        },
        defaultParams: { entry_z: 1.5, exit_z: 0.25 }
      },
      ou_quant: {
        id: "ou_quant",
        name: "Ornstein-Uhlenbeck SDE",
        icon: "🔬",
        badge: "STATISTICAL ARBITRAGE · SDE DRIFT",
        title: "➕ OU Stochastic Equilibrium Scale-In",
        desc: "SDE Trigger: Price Discount ≥ 2.0σ from calibrated continuous OU drift mean (dX = θ(μ - X)dt + σdW)",
        tpTitle: "🎯 OU Mean Reversion Neutral Crossing",
        tpDesc: "SDE Exit: Price recovers to |Z_OU| ≤ 0.25σ or half-life time-stop (3 × τ_half) expires",
        entryLabels: {
          rowCondEntryMaStretch: "1. Calibrated OU Drift Stretch (Z_OU ≥ 2.0σ)",
          rowCondEntryBase: "2. Half-Life Actionability Window (15m ≤ τ ≤ 4h)",
          rowCondEntryPeak: "3. Second-Derivative Deceleration (d²Z/dt² < 0)",
          rowCondEntryMaStack5m: "4. Stationarity Confirmation (ADF p < 0.05)",
          rowCondEntryMaStack1h: "5. Cointegration Drift Persistence Filter",
          rowCondEntryCapacity: "6. Maximum SDE Position Size Allocation",
          rowCondEntryLeverage: "7. Mean-Reversion Kelly Sizing Factor",
          rowCondEntryMargin: "8. Variance-Covariance Margin Buffer",
          rowCondEntryEngine: "9. OU Kalman Filter State Convergence",
          rowCondEntryGuard: "10. Structural Regime Shift Lockout",
        },
        exitLabels: {
          rowCondExitConvergence: "1. OU Neutral Line Crossing (|Z_OU| ≤ 0.25σ)",
          rowCondExitDwell: "2. Half-Life Expiry Time-Stop (3 × τ_half)",
          rowCondExitBottoming: "3. Mean Reversion Deceleration Inflection",
          rowCondExitNetPnl: "4. Zero-Loss Hurdle (> +$0.02 / tranche)",
          rowCondExitActive: "5. Asymmetric Alpha Retention Ratchet",
          rowCondExitMaStack5m: "6. Residual Error Envelope Crossing",
          rowCondExitMaStack1h: "7. Structural Drift Boundary Check",
          rowCondExitPosition: "8. SDE Delta Position Balance",
        },
        researchLabels: {
          valCondEntryMaStretch: "Replay: require OU Z-score stretch",
          valCondEntryBase: "Replay: require half-life viability filter",
          valCondEntryPeak: "Replay: require drift deceleration",
          valCondEntryMaStack5m: "Replay: require stationary regime",
          valCondExitConvergence: "Replay: require neutral line crossing",
          valCondExitDwell: "Replay: half-life time-stop enforced",
          valCondExitBottoming: "Replay: require mean inflection",
        },
        defaultParams: { entry_z: 1.4, exit_z: 0.20 }
      },
      ma_stack: {
        id: "ma_stack",
        name: "Trend MA Stack",
        icon: "📈",
        badge: "MOMENTUM DIP-BUYING · MA STACK",
        title: "➕ Multi-Timeframe MA Stack Dip Entry",
        desc: "Trigger: 5m & 1h Bearish Alignment (Price < MA7 < MA24 < MA60) + MA Stretch ≥ 0.35%",
        tpTitle: "🎯 Trend Golden Cross & Trailing Exit",
        tpDesc: "Exit: 5m MA7 crosses above MA24 or Trailing Profit Stop (0.15% drawdown from peak)",
        entryLabels: {
          rowCondEntryMaStretch: "1. 60-MA Stretch Discount (≥ 0.35% Gap)",
          rowCondEntryBase: "2. Minimum Dip Cadence Spacing (≥ 0.15pt)",
          rowCondEntryPeak: "3. Momentum Climax Exhaustion Rollover",
          rowCondEntryMaStack5m: "4. 5m Full MA Stack (Price < MA7 < MA24 < MA60)",
          rowCondEntryMaStack1h: "5. 1h Macro Trend Support Alignment",
          rowCondEntryCapacity: "6. Trend Tier Scaling Cap (≤ 5 Tranches)",
          rowCondEntryLeverage: "7. Trend Leverage Allowance (≤ 4.0x)",
          rowCondEntryMargin: "8. Trend Volatility Margin Guard",
          rowCondEntryEngine: "9. Momentum Engine State Active",
          rowCondEntryGuard: "10. Anti-Breakdown Gap Filter",
        },
        exitLabels: {
          rowCondExitConvergence: "1. MA7 / MA24 Bullish Golden Cross",
          rowCondExitDwell: "2. Minimum Trend Dwell (≥ 3 Candles)",
          rowCondExitBottoming: "3. Trailing Stop Ratchet (0.15% Trail)",
          rowCondExitNetPnl: "4. Zero-Loss Guaranteed Lock (> +$0.03)",
          rowCondExitActive: "5. Core Trend Inventory Retention",
          rowCondExitMaStack5m: "6. Fast MA Mean Reversion Touch",
          rowCondExitMaStack1h: "7. Macro Resistance Rejection Exit",
          rowCondExitPosition: "8. Trend Hedged Position Balance",
        },
        researchLabels: {
          valCondEntryMaStretch: "Replay: require MA60 stretch gap",
          valCondEntryBase: "Replay: require dip spacing cadence",
          valCondEntryPeak: "Replay: require momentum exhaustion",
          valCondEntryMaStack5m: "Replay: require 5m MA Stack alignment",
          valCondExitConvergence: "Replay: require MA7/MA24 golden cross",
          valCondExitDwell: "Replay: require 3-candle minimum hold",
          valCondExitBottoming: "Replay: require trailing stop ratchet",
        },
        defaultParams: { entry_z: 1.2, exit_z: 0.30 }
      },
      multi_factor: {
        id: "multi_factor",
        name: "Multi-Factor Gate",
        icon: "⚖️",
        badge: "CONFLUENCE CONSENSUS · VOTING GATE",
        title: "➕ Multi-Factor Confluence Entry Gate",
        desc: "Consensus Trigger: Requires at least 3 of 4 quantitative factors voting YES (Z-Score, Velocity, MA7, Local Extremum)",
        tpTitle: "🎯 Consensus Demotion & Reversion Exit",
        tpDesc: "Consensus Exit: Active factors drop below 2 of 4 or price returns to equilibrium mean",
        entryLabels: {
          rowCondEntryMaStretch: "1. Factor 1: Price Z-Score Stretch (≥ 1.5σ)",
          rowCondEntryBase: "2. Factor 2: Velocity Acceleration Asymmetry",
          rowCondEntryPeak: "3. Factor 3: 7-MA Short-Term Spread Divergence",
          rowCondEntryMaStack5m: "4. Factor 4: 12-Bar Local Price Extremum",
          rowCondEntryMaStack1h: "5. 3-of-4 Confluence Quorum Threshold",
          rowCondEntryCapacity: "6. Factor Weighted Capacity Allowance",
          rowCondEntryLeverage: "7. Volatility Adjusted Leverage Multiplier",
          rowCondEntryMargin: "8. Risk Factor Balanced Margin",
          rowCondEntryEngine: "9. Voting Gate Engine Synchronization",
          rowCondEntryGuard: "10. Anti-False-Breakout Gate Cadence",
        },
        exitLabels: {
          rowCondExitConvergence: "1. Consensus Demotion (Active Votes < 2)",
          rowCondExitDwell: "2. Quorum Persistence Dwell (≥ 3 Bars)",
          rowCondExitBottoming: "3. Consensus Recovery Inflection",
          rowCondExitNetPnl: "4. Zero-Loss Invariant Rule (> +$0.02)",
          rowCondExitActive: "5. Multi-Factor Core Retention",
          rowCondExitMaStack5m: "6. Factor Balance Mean Touch",
          rowCondExitMaStack1h: "7. Macro Factor Demotion Cut",
          rowCondExitPosition: "8. Multi-Asset Factor Balance",
        },
        researchLabels: {
          valCondEntryMaStretch: "Replay: require Factor 1 Z-Score",
          valCondEntryBase: "Replay: require Factor 2 Velocity",
          valCondEntryPeak: "Replay: require Factor 3 MA Divergence",
          valCondEntryMaStack5m: "Replay: require Factor 4 Local Extremum",
          valCondExitConvergence: "Replay: exit on consensus demotion",
          valCondExitDwell: "Replay: minimum quorum dwell",
          valCondExitBottoming: "Replay: require consensus inflection",
        },
        defaultParams: { entry_z: 1.5, exit_z: 0.25 }
      },
      trend_pullback: {
        id: "trend_pullback",
        name: "Macro Trend Reversion",
        icon: "🌊",
        badge: "DUAL-TIMEFRAME · TRENDLINE PULLBACK",
        title: "➕ Macro Trendline Pullback Dip-Buy (or Rip-Sell)",
        desc: "Hierarchical Trigger: Macro trendline (OLS slope) uptrend + Price pulls below trendline by ≥ 0.15% + Micro reversal hook inflects upward (and vice-versa for downtrend)",
        tpTitle: "🎯 Trendline Equilibrium Reversion & Exhaustion Exit",
        tpDesc: "Exit: Price recovers past the dynamic trendline (+0.05% offset), opposite micro-reversal exhausts, or macro trend invalidates",
        entryLabels: {
          rowCondEntryMaStretch: "1. Macro Trend Slope Filter (|β| ≥ 0.002)",
          rowCondEntryBase: "2. Trendline Distance Barrier (Δ ≥ 0.15%)",
          rowCondEntryPeak: "3. Micro-Trend Reversal Hook (3-bar inflection)",
          rowCondEntryMaStack5m: "4. Multi-Timeframe Alignment Confirmation",
          rowCondEntryMaStack1h: "5. Higher-Timeframe Trend Continuity",
          rowCondEntryCapacity: "6. Trend Pullback Sizing Allowance",
          rowCondEntryLeverage: "7. Trend Volatility Adjusted Leverage",
          rowCondEntryMargin: "8. Directional Reserve Margin Buffer",
          rowCondEntryEngine: "9. Trend Tracker Engine Synchronization",
          rowCondEntryGuard: "10. Anti-Breakout Trap Filter",
        },
        exitLabels: {
          rowCondExitConvergence: "1. Dynamic Trendline Crossing (Target Reversion)",
          rowCondExitDwell: "2. Minimum Dip Absorption Dwell (≥ 3 bars)",
          rowCondExitBottoming: "3. Opposite Micro-Exhaustion Rollover",
          rowCondExitNetPnl: "4. Zero-Loss Hurdle Rule (> +$0.02 / tranche)",
          rowCondExitActive: "5. Trend Inventory Retention Ratchet",
          rowCondExitMaStack5m: "6. Fast Micro Trend Envelope Exit",
          rowCondExitMaStack1h: "7. Macro Trend Invalidation Stop",
          rowCondExitPosition: "8. Directional Delta Balance Gate",
        },
        researchLabels: {
          valCondEntryMaStretch: "Replay: require Macro Trend slope",
          valCondEntryBase: "Replay: require Trendline distance gap",
          valCondEntryPeak: "Replay: require micro reversal hook",
          valCondEntryMaStack5m: "Replay: require MTF confirmation",
          valCondExitConvergence: "Replay: exit on trendline crossing",
          valCondExitDwell: "Replay: minimum dip hold dwell",
          valCondExitBottoming: "Replay: opposite micro exhaustion exit",
        },
        defaultParams: { entry_z: 1.5, exit_z: 0.25 }
      },
      ma_proximity: {
        id: "ma_proximity",
        name: "MA Pullback",
        icon: "↔",
        badge: "MA PULLBACK",
        title: "MA Pullback Entry",
        desc: "Long below the Pullback SMA. Short above it. Direction follows the selected SMA acceleration.",
        tpTitle: "Adverse MA Cross",
        tpDesc: "Exit when the price crosses the MA against the position.",
        entryLabels: {}, exitLabels: {}, researchLabels: {},
        defaultParams: { ma_accel_period: 24, ma_accel_min_slope: 0 }
      },
      ma_acceleration: {
        id: "ma_acceleration",
        name: "MA Velocity & Acceleration",
        icon: "🚀",
        badge: "NEWTONIAN MA · VELOCITY & CURVATURE",
        title: "➕ MA Acceleration Pullback Entry",
        desc: "Kinetic Trigger: 5m MA rising & accelerating (dMA/dt > 0, d²MA/dt² > 0) with price below MA (Long); or MA falling & decelerating with price above MA (Short)",
        tpTitle: "🎯 MA Crossing Take-Profit Exit",
        tpDesc: "Exit: Price recovers and crosses above MA (Long exit) or crosses below MA (Short exit)",
        entryLabels: {
          rowCondEntryMaStretch: "1. 5m MA Direction (Slope > 0 Long / Slope < 0 Short)",
          rowCondEntryBase: "2. 5m MA Curvature Acceleration (d²MA/dt² > 0 / < 0)",
          rowCondEntryPeak: "3. Price Pullback (Price < MA Long / Price > MA Short)",
          rowCondEntryMaStack5m: "4. Minimum Velocity Threshold Filter",
          rowCondEntryMaStack1h: "5. 1h Macro Trend Support Alignment",
          rowCondEntryCapacity: "6. Kinetic Velocity Scaling Cap",
          rowCondEntryLeverage: "7. Trend Acceleration Leverage Allowance",
          rowCondEntryMargin: "8. Curvature Volatility Margin Guard",
          rowCondEntryEngine: "9. Acceleration Engine State Active",
          rowCondEntryGuard: "10. Anti-Whipsaw Gap Cadence",
        },
        exitLabels: {
          rowCondExitConvergence: "1. MA Neutral Line Crossing (Price crosses MA)",
          rowCondExitDwell: "2. Minimum Acceleration Dwell (≥ 2 Candles)",
          rowCondExitBottoming: "3. Trailing Momentum Inflection",
          rowCondExitNetPnl: "4. Zero-Loss Guaranteed Lock (> +$0.02)",
          rowCondExitActive: "5. Active Acceleration Lot Retention",
          rowCondExitMaStack5m: "6. Fast MA Mean Reversion Touch",
          rowCondExitMaStack1h: "7. Macro Resistance Rejection Exit",
          rowCondExitPosition: "8. Directional Hedged Position Balance",
        },
        researchLabels: {
          valCondEntryMaStretch: "Replay: require MA slope direction",
          valCondEntryBase: "Replay: require MA acceleration curvature",
          valCondEntryPeak: "Replay: require price pullback/bounce",
          valCondEntryMaStack5m: "Replay: require velocity threshold",
          valCondExitConvergence: "Replay: exit when price crosses MA",
          valCondExitDwell: "Replay: require minimum candle hold",
          valCondExitBottoming: "Replay: require momentum inflection",
        },
        defaultParams: { ma_accel_period: 24, ma_accel_min_slope: 0.0, ma_accel_min_accel: 0.0 }
      },
      golden_death_cross: {
        id: "golden_death_cross",
        name: "Golden & Death Cross",
        icon: "⚔️",
        badge: "DUAL MA · CROSSOVER ENGINE",
        title: "➕ Dual Moving Average Crossover",
        desc: "Crossover Trigger: Fast MA crosses above Slow MA (Golden Cross) for Long; Fast MA crosses below Slow MA (Death Cross) for Short",
        tpTitle: "🎯 Opposite MA Cross Exit",
        tpDesc: "Exit: Fast MA crosses back through Slow MA in opposite direction (Death Cross exits Long; Golden Cross exits Short)",
        entryLabels: {
          rowCondEntryMaStretch: "1. Golden Cross Bullish Trigger (Fast MA > Slow MA Cross)",
          rowCondEntryBase: "2. Death Cross Bearish Trigger (Fast MA < Slow MA Cross)",
          rowCondEntryPeak: "3. Minimum Cross Spread Gap (bps threshold)",
          rowCondEntryMaStack5m: "4. Multi-Timeframe Confirmation Filter",
          rowCondEntryMaStack1h: "5. 1h Macro Trend Support Alignment",
          rowCondEntryCapacity: "6. Single-Leg Position Size Limiter",
          rowCondEntryLeverage: "7. Crossover Leverage Guard",
          rowCondEntryMargin: "8. Available Margin Threshold",
          rowCondEntryEngine: "9. Cross Engine State Active",
          rowCondEntryGuard: "10. Anti-Whipsaw Candle Close Cadence",
        },
        exitLabels: {
          rowCondExitConvergence: "1. Opposite MA Cross Exit (Death Cross for Long / Golden Cross for Short)",
          rowCondExitDwell: "2. Minimum Cross Dwell (≥ 2 Bars)",
          rowCondExitBottoming: "3. Momentum Inflection Exhaustion",
          rowCondExitNetPnl: "4. Zero-Loss Guaranteed Lock (> +$0.02)",
          rowCondExitActive: "5. Core Cross Inventory Retention",
          rowCondExitMaStack5m: "6. Fast MA Touch Reversion",
          rowCondExitMaStack1h: "7. Macro Resistance Rejection Exit",
          rowCondExitPosition: "8. Cross Hedged Position Balance",
        },
        researchLabels: {
          valCondEntryMaStretch: "Replay: require Golden Cross",
          valCondEntryBase: "Replay: require Death Cross",
          valCondEntryPeak: "Replay: require min spread gap",
          valCondEntryMaStack5m: "Replay: require MA alignment",
          valCondExitConvergence: "Replay: exit on opposite MA cross",
          valCondExitDwell: "Replay: require minimum candle hold",
          valCondExitBottoming: "Replay: require momentum inflection",
        },
        defaultParams: { fast_ma_period: 9, slow_ma_period: 21, min_cross_spread_bps: 0.0 }
      },
      macd_reversal: {
        id: "macd_reversal", name: "MACD Reversal", icon: "〽️",
        badge: "MACD · BIDIRECTIONAL REVERSAL · CHART-CANDLE REGIME",
        title: "↕ MACD Directional Reversal Entry",
        desc: "Long a confirmed negative trough; short a confirmed positive peak. The enabled completed-chart regime must agree with the entry direction.",
        tpTitle: "🎯 Opposite MACD Reversal / Campaign Flip",
        tpDesc: "An opposite pattern exits owned inventory reduce-only, then permits the new direction after the campaign is flat.",
        entryLabels: {
          rowCondEntryMaStretch: "MACD entry controls are shown below", rowCondEntryBase: "MACD entry controls are shown below",
          rowCondEntryPeak: "MACD entry controls are shown below", rowCondEntryMaStack5m: "MACD entry controls are shown below",
          rowCondEntryMaStack1h: "MACD entry controls are shown below", rowCondEntryCapacity: "Execution safeguard",
          rowCondEntryLeverage: "Execution safeguard", rowCondEntryMargin: "Execution safeguard",
          rowCondEntryEngine: "Execution safeguard", rowCondEntryGuard: "Execution safeguard",
        },
        exitLabels: {
          rowCondExitConvergence: "MACD exit controls are shown below", rowCondExitDwell: "MACD exit controls are shown below",
          rowCondExitBottoming: "MACD exit controls are shown below", rowCondExitNetPnl: "Execution safeguard",
          rowCondExitActive: "Execution safeguard", rowCondExitMaStack5m: "Execution safeguard",
          rowCondExitMaStack1h: "Execution safeguard", rowCondExitPosition: "Execution safeguard",
        },
        researchLabels: {},
        defaultParams: { macd_fast_period: 12, macd_slow_period: 26, macd_signal_period: 9 }
      },
      macd_zero_cross: {
        id: "macd_zero_cross", name: "MACD Zero Cross", icon: "↕️",
        badge: "MACD · HISTOGRAM ZERO CROSS · OPTIONAL SIGNAL ZONE",
        title: "↕ MACD Histogram Zero-Cross Entry",
        desc: "Long when MACD-H crosses negative to positive; short when it crosses positive to negative. Completed candles only. Signal-line origin filter is optional (default OFF).",
        tpTitle: "🎯 Opposite Zero Cross / Direction Flip",
        tpDesc: "The opposite histogram zero cross exits one owned tranche. Reverse entry must pass its own entry conditions.",
        entryLabels: {}, exitLabels: {}, researchLabels: {},
        defaultParams: { macd_fast_period: 12, macd_slow_period: 26, macd_signal_period: 9 }
      },
      macd_hist_turn: {
        id: "macd_hist_turn", name: "MACD ΔH Turn", icon: "↪️",
        badge: "MACD · ΔH TURN · HISTOGRAM ZONE",
        title: "↪ MACD Histogram Momentum-Turn Entry",
        desc: "Long when ΔH turns positive while H < 0; short when ΔH turns negative while H > 0. Uses three completed histogram bars. The hourly entry filter applies independently.",
        tpTitle: "🎯 Opposite Histogram Momentum Turn",
        tpDesc: "The opposite ΔH turn in its H zone exits one owned tranche. Entry filters do not gate exits.",
        entryLabels: {}, exitLabels: {}, researchLabels: {},
        defaultParams: { macd_fast_period: 12, macd_slow_period: 26, macd_signal_period: 9 }
      },
      macd_strength_scaleout: {
        id: "macd_strength_scaleout", name: "MACD Strength Scale-Out", icon: "📶",
        badge: "MACD · 30% REBOUND · TWO-PEAK SCALE-OUT",
        title: "➕ MACD Trough + Rebound Strength Entry",
        desc: "Long after a negative MACD histogram trough rebounds by the configured percentage.",
        tpTitle: "🎯 First/Second Positive Peak Exit",
        tpDesc: "Close the configured fraction at the first positive peak and the remainder at the second.",
        entryLabels: {}, exitLabels: {}, researchLabels: {},
        defaultParams: { macd_fast_period: 12, macd_slow_period: 26, macd_signal_period: 9, macd_strength_min_pct: 30, macd_first_exit_pct: 50 }
      },
      custom: {
        id: "custom",
        name: "Rule Composer",
        icon: "🛠️",
        badge: "USER CUSTOM RULES · SANDBOX",
        title: "➕ Custom Rule Composer (Scale-In)",
        desc: "Custom User Triggers: Interactive condition block builder with custom thresholds and parameters",
        tpTitle: "🎯 Custom Rebalance & Take-Profit Rules",
        tpDesc: "Custom User Exits: Parameterized convergence, dwell time, and custom stop horizons",
        entryLabels: {
          rowCondEntryMaStretch: "1. Custom Entry Trigger Threshold",
          rowCondEntryBase: "2. Custom Minimum Rung Spacing",
          rowCondEntryPeak: "3. Custom Momentum Filter Toggle",
          rowCondEntryMaStack5m: "4. Custom Micro-Trend Switch",
          rowCondEntryMaStack1h: "5. Custom Macro Divergence Guard",
          rowCondEntryCapacity: "6. Custom Position Max Cap",
          rowCondEntryLeverage: "7. Custom Leverage Limiter",
          rowCondEntryMargin: "8. Custom Margin Allocation",
          rowCondEntryEngine: "9. Custom Execution Cooldown",
          rowCondEntryGuard: "10. Custom Whipsaw Cadence",
        },
        exitLabels: {
          rowCondExitConvergence: "1. Custom Convergence Exit Target",
          rowCondExitDwell: "2. Custom Minimum Dwell Bars",
          rowCondExitBottoming: "3. Custom Inflection Confirmation",
          rowCondExitNetPnl: "4. Custom Minimum Profit Hurdle",
          rowCondExitActive: "5. Custom Core Retention Ratchet",
          rowCondExitMaStack5m: "6. Custom Timeframe Alignment",
          rowCondExitMaStack1h: "7. Custom Macro Sizing Guard",
          rowCondExitPosition: "8. Custom Balance Symmetry",
        },
        researchLabels: {
          valCondEntryMaStretch: "Replay: require custom entry threshold",
          valCondEntryBase: "Replay: require custom spacing",
          valCondEntryPeak: "Replay: require custom peak filter",
          valCondEntryMaStack5m: "Replay: require custom trend switch",
          valCondExitConvergence: "Replay: require custom exit target",
          valCondExitDwell: "Replay: require custom dwell time",
          valCondExitBottoming: "Replay: require custom bottoming",
        },
        defaultParams: { entry_z: 1.5, exit_z: 0.25 }
      }
    },

    setText(id, text) { const element = lid(id); if (element) element.textContent = text; },

    mountExecutionChartFrame() {
      const frame = lid("shortTermExecutionChartFrame");
      if (!frame) return;
      if (lid("shortTermSpreadChartHost") && this.executionChartFrame) return;
      this.crosshairSync?.dispose?.();
      this.crosshairSync = null;
      if (this.chart) {
        try { this.chart.remove(); } catch (_) {}
        this.chart = null;
        this.series = null;
        this.maSeries = {};
        this._currentMaData = null;
        this._currentMacd = null;
      }
      if (this.assetChart) {
        try { this.assetChart.remove(); } catch (_) {}
        this.assetChart = null;
        this.assetSeries = null;
      }
      this.resizeObserver?.disconnect();
      this.resizeObserver = null;
      frame.innerHTML = "";
      this.executionChartFrame = StrategyExecutionChartFrame.mount({
        container: frame,
        id: "cryptoShortTermSpreadChart",
        showAssetPane: true,
        assetHeight: 185,
        ids: {
          action: "crypto_btnRerunDynamicBacktest", actual: "crypto_legendActualTrades", virtual: "crypto_legendVirtualTrades",
          status: "crypto_dynamicBacktestStatus", secondaryStatus: "crypto_macroPolicyStatus",
          host: "crypto_shortTermSpreadChartHost", legend: "crypto_shortTermChartLegend", sync: "crypto_lblShortTermChartSync",
          assetPaneShell: "crypto_shortTermAssetPaneShell", assetHost: "crypto_shortTermAssetHost", assetDetails: "crypto_shortTermAssetDetails"
        },
        title: "PAPER REPLAY · INTERVAL-DEPENDENT · NOT LIVE EXECUTION",
        action: { label: "Rerun Paper", onClick: () => this.runBacktest() },
        actual: { label: "Actual (net)", onToggle: () => { this.showActualMarkers = !this.showActualMarkers; this.updateMarkerButtons(); this.renderMarkers(); } },
        virtual: { label: "Paper (pre-fee)", onToggle: () => { this.showVirtualMarkers = !this.showVirtualMarkers; this.updateMarkerButtons(); this.renderMarkers(); } },
        grouping: {
          asRange: this.groupTradesAsRange,
          onChange: (asRange) => this.setTradeGrouping(asRange),
        },
        status: "PAPER ONLY · Select a strategy and interval, then rerun",
        description: "Paper results intentionally change with the selected candle interval and strategy. These controls never reconfigure the real EC2 bot.",
        legendPosition: "top",
        legend: '<span style="color:#0284c7"><span style="display:inline-block;width:10px;height:3px;background:#0284c7"></span> Price</span><span id="crypto_legendShortMa7" style="cursor:pointer;color:#b45309">— 7-MA: <strong id="crypto_valShortTermMa7">—</strong></span><span id="crypto_legendShortMa24" style="cursor:pointer;color:#6d28d9">— 24-MA: <strong id="crypto_valShortTermMa24">—</strong></span><span id="crypto_legendShortMa60" style="cursor:pointer;color:#0891b2">— 60-MA: <strong id="crypto_valShortTermMa60">—</strong></span><span><strong style="color:#16a34a">▶</strong> Long Entry (Buy)</span><span><strong style="color:#dc2626">◀</strong> Long Exit (Sell)</span><span><strong style="color:#dc2626">▶</strong> Short Entry (Sell)</span><span><strong style="color:#16a34a">◀</strong> Short Exit (Buy/Cover)</span><span style="color:#0f766e">Selected PnL: <strong id="crypto_valShortTermNetPnl">--</strong> · Marker price: <strong id="crypto_valSelectedMinProfit">—</strong></span>',
      });
      const replayAssetLegend = lid("shortTermAssetPaneShell")?.querySelector(".assetPriceLegendBar");
      if (replayAssetLegend) {
        replayAssetLegend.innerHTML = `
          <span id="crypto_macdLegendPeriods" style="font-weight:800;color:#0f172a;">MACD (12, 26, 9):</span>
          <span style="color:#2563eb;font-weight:700;">● MACD</span>
          <span style="color:#f59e0b;font-weight:700;">● Signal</span>
          <span style="color:#16a34a;font-weight:700;">■ Histogram</span>
          <span id="crypto_macdSignalRegimeSummary" style="font-size:10px;font-weight:800;color:#64748b;">Signal regime —</span>
          <span id="crypto_shortTermAssetDetails" style="color:#334155;font-family:monospace;font-size:11px;margin-left:6px;font-weight:700;"></span>
        `;
      }
      [7, 24, 60].forEach((period) => lid(`legendShortMa${period}`)?.addEventListener("click", () => this.toggleMA(period)));
      const chartHost = lid("shortTermSpreadChartHost");
      if (chartHost && !$("cryptoTrendOverlay")) {
        chartHost.style.position = "relative";
        const bands = document.createElement("div");
        bands.id = "cryptoTrendBandLayer";
        bands.style.cssText = "position:absolute;z-index:2;inset:0 0 26px 0;overflow:hidden;pointer-events:none";
        chartHost.appendChild(bands);
        const overlay = document.createElement("div");
        overlay.id = "cryptoTrendOverlay";
        overlay.style.cssText = "position:absolute;z-index:5;top:8px;right:55px;display:flex;align-items:center;gap:6px;pointer-events:auto;flex-wrap:wrap";
        overlay.innerHTML = '<span id="cryptoMatchPill" style="border-radius:4px;padding:3px 7px;font-size:9.5px;font-weight:900;border:1px solid #cbd5e1;background:#f8fafc;color:#475569;white-space:nowrap;box-shadow:0 1px 2px rgba(0,0,0,0.05)">RULES MATCHING…</span><span style="border-radius:4px;padding:3px 6px;font-size:9px;font-weight:900;background:linear-gradient(90deg,rgba(220,38,38,.20),rgba(100,116,139,.05),rgba(22,163,74,.22));color:#334155" id="cryptoEntryTrendLegend">PAPER ENTRY TREND · awaiting replay</span><label title="Configured wider-trend MA period; MACD strategies use chart candles and other strategies use completed 1h candles" style="font-size:10px;background:#fff;padding:3px;border:1px solid #cbd5e1;border-radius:4px">Regime MA <input id="crypto_macroMaPeriod" aria-label="Wider trend MA period" type="number" min="2" max="120" step="1" value="60" style="width:48px"></label><div style="display:inline-flex;align-items:center;gap:3px;background:rgba(255,255,255,0.94);padding:2px 6px;border-radius:4px;border:1px solid #cbd5e1;font-size:9px;font-weight:800;color:#334155;box-shadow:0 1px 2px rgba(0,0,0,0.04)"><span>MICRO:</span><select id="cryptoSelSmallTrend" style="font-size:10px;font-weight:900;border:none;background:transparent;cursor:pointer;color:#0f172a"><option value="1m">1m</option><option value="5m" selected>5m</option><option value="15m">15m</option></select><span id="cryptoTrendSmall" class="cryptoTrendBadge" style="pointer-events:none">5m —</span></div><div style="display:inline-flex;align-items:center;gap:3px;background:rgba(255,255,255,0.94);padding:2px 6px;border-radius:4px;border:1px solid #cbd5e1;font-size:9px;font-weight:800;color:#334155;box-shadow:0 1px 2px rgba(0,0,0,0.04)"><span title="Reference display only; the entry-filter background uses the strategy rule shown in its legend">MACRO REF:</span><select id="cryptoSelBigTrend" style="font-size:10px;font-weight:900;border:none;background:transparent;cursor:pointer;color:#0f172a"><option value="15m">15m</option><option value="1h" selected>1h</option><option value="4h">4h</option><option value="1d">1d</option></select><span id="cryptoTrendBig" class="cryptoTrendBadge" style="pointer-events:none">1h —</span></div>';
        chartHost.appendChild(overlay);
        replaceMaPeriodInput(lid("macroMaPeriod"));
        this.bindMatchPill(overlay.querySelector("#cryptoMatchPill"));

        lid("macroMaPeriod")?.addEventListener("change", (event) => {
          if (!event.target.checkValidity()) return;
          event.target.dataset.userEdited = "true";
          this.clearEntryTrend();
          this.runBacktest();
        });
        $("cryptoSelSmallTrend")?.addEventListener("change", (e) => {
          this.smallTrendInterval = e.target.value;
          this.fetchAndRenderTrends();
        });
        $("cryptoSelBigTrend")?.addEventListener("change", (e) => {
          this.bigTrendInterval = e.target.value;
          this.fetchAndRenderTrends();
        });
      }
    },

    formatCryptoPrice(price, symbol = this.selectedSymbol) {
      const p = Number(price);
      if (!Number.isFinite(p)) return "$—";
      const sym = symbol || this.selectedSymbol || "BTCUSDT";
      if (sym.startsWith("DOGE")) return `$${p.toFixed(5)}`;
      if (sym.startsWith("XRP")) return `$${p.toFixed(4)}`;
      if (sym.startsWith("SOL")) return `$${p.toFixed(2)}`;
      if (p >= 1000) return `$${p.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
      return `$${p.toFixed(2)}`;
    },

    formatCryptoDiff(diff, symbol = this.selectedSymbol) {
      const d = Number(diff);
      if (!Number.isFinite(d)) return "—";
      const sign = d >= 0 ? "+" : "-";
      const abs = Math.abs(d);
      const sym = symbol || this.selectedSymbol || "BTCUSDT";
      let formatted = abs.toFixed(2);
      if (sym.startsWith("DOGE")) formatted = abs.toFixed(5);
      else if (sym.startsWith("XRP")) formatted = abs.toFixed(4);
      else if (sym.startsWith("SOL")) formatted = abs.toFixed(2);
      else if (abs >= 1000) formatted = abs.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      return `${sign}$${formatted}`;
    },

    formatCryptoQty(qty, symbol = this.selectedSymbol) {
      const q = Number(qty);
      if (!Number.isFinite(q)) return "0";
      const sym = symbol || this.selectedSymbol || "BTCUSDT";
      if (sym.startsWith("DOGE") || sym.startsWith("XRP")) return q.toFixed(1);
      if (sym.startsWith("SOL")) return q.toFixed(2);
      if (sym.startsWith("ETH")) return q.toFixed(3);
      return q.toFixed(4);
    },

    async selectSymbol(sym) {
      if (!sym) return;
      this.selectedSymbol = sym;
      this._historyExhausted = false;
      this.backtestMarkers = [];
      this.clearEntryTrend();
      this.latestReplayConditionResult = null;
      this.renderMarkers();
      this.renderCurrentPositionReferenceLines();
      ["BTCUSDT", "ETHUSDT", "SOLUSDT", "DOGEUSDT", "XRPUSDT"].forEach((s) => {
        const btn = $(`crypto_sym_${s}`);
        if (btn) {
          const isSel = s === sym;
          btn.style.borderColor = isSel ? "#7c3aed" : "#cbd5e1";
          btn.style.background = isSel ? "#7c3aed" : "#fff";
          btn.style.color = isSel ? "#fff" : "#475569";
          btn.style.fontWeight = isSel ? "800" : "700";
        }
      });
      this.labelTerminal();
      this.currentRatio = null;
      this.accountDataReady = false;
      TerminalCommon.setTerminalLoading("crypto_");
      await this.refresh();
      await this.runBacktestIfChanged();
      this.updateGridLadderData();
    },

    renderSymbolSelector() {
      const parent = $("tabContentCrypto")?.querySelector("#crypto_secExecutionTerminal");
      if (!parent || $("crypto_symbolSelectorBar")) return;
      const bar = document.createElement("div");
      bar.id = "crypto_symbolSelectorBar";
      bar.style.cssText = "display:flex;justify-content:space-between;align-items:center;background:#ffffff;border:1.5px solid #cbd5e1;border-radius:9px;padding:8px 14px;margin-bottom:12px;gap:8px;flex-wrap:wrap;box-shadow:0 1px 3px rgba(0,0,0,0.04);";
      bar.innerHTML = `
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <span style="font-size:11px;font-weight:800;color:#475569;letter-spacing:0.5px;">TRADED ASSET:</span>
          <button id="crypto_sym_BTCUSDT" class="cryptoSymBtn" type="button" data-symbol="BTCUSDT" style="border:1.5px solid #7c3aed;background:#7c3aed;color:#fff;border-radius:6px;padding:5px 12px;font-size:11.5px;font-weight:800;cursor:pointer;">⚡ BTC/USDT (Bitcoin)</button>
          <button id="crypto_sym_ETHUSDT" class="cryptoSymBtn" type="button" data-symbol="ETHUSDT" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:5px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">💎 ETH/USDT (Ethereum)</button>
          <button id="crypto_sym_SOLUSDT" class="cryptoSymBtn" type="button" data-symbol="SOLUSDT" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:5px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">☀️ SOL/USDT (Solana)</button>
          <button id="crypto_sym_DOGEUSDT" class="cryptoSymBtn" type="button" data-symbol="DOGEUSDT" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:5px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">🐶 DOGE/USDT (Dogecoin)</button>
          <button id="crypto_sym_XRPUSDT" class="cryptoSymBtn" type="button" data-symbol="XRPUSDT" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:5px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">💧 XRP/USDT (Ripple)</button>
        </div>
        <div style="display:flex;align-items:center;gap:8px;">
          <span id="crypto_valLivePriceBadge" style="font-size:11px;font-weight:800;padding:4px 10px;border-radius:6px;background:#f0fdf4;color:#15803d;border:1px solid #bbf7d0;">
            BTCUSDT: $68,450.00
          </span>
        </div>
      `;
      parent.parentNode.insertBefore(bar, parent);
      ["BTCUSDT", "ETHUSDT", "SOLUSDT", "DOGEUSDT", "XRPUSDT"].forEach((sym) => {
        const btn = $(`crypto_sym_${sym}`);
        if (btn) btn.addEventListener("click", () => this.selectSymbol(sym));
      });
    },

    labelTerminal() {
      const sym = this.selectedSymbol || "BTCUSDT";
      const base = sym.replace("USDT", "");
      this.renderSymbolSelector();
      this.setText("lblDaemonMainStatus", `Daemon: Single-Leg Crypto Terminal · ${sym}`);
      this.setText("lblDaemonAuthBadge", "CHECKING BINANCE FUTURES");
      this.setText("lblDaemonUpbitBadge", "PAPER REPLAY · LIVE CAP 1x");
      this.setText("valDeployedStrategyName", `⚡ ${sym} Single-Leg Quantitative Engine`);
      this.setText("valDeployedEngine", "Live Grid signal on completed candles");
      this.setText("valDeployedInterval", `${this.interval || "5m"} completed candles`);
      this.setText("valDeployedWindow", "24 completed bars");
      this.setText("valDeployedEdge", "Entry |Z| ≥ 1.40σ");
      this.setText("valDeployedMaxLeverage", "Selected contract ≤ 1x Futures equity");
      this.setText("valDeployedSpeed", "Configurable trade execution rate (0.2–10/min)");
      this.setText("valDeployedMinProfit", "Exit |Z| ≤ 0.20σ");
      this.setText("valDeployedCost", "Paper replay excludes fees; live orders use exchange fills");
      const cryptoTab = $("tabContentCrypto");
      const execHeader = lid("secExecutionTerminal")?.querySelector(".chartHeader > span");
      if (execHeader) execHeader.textContent = "Single-leg Futures · no hedge";
      const guard = lid("hedgedControllerCard")?.querySelector(".zeroLossInvariantBanner");
      if (guard) {
        guard.querySelector("strong").textContent = "Live strategy execution rules";
        const guardBadge = guard.querySelector("span[style*='background: #16a34a']");
        if (guardBadge) guardBadge.textContent = "DEPLOYABLE";
        guard.querySelector("p").textContent = "The live bot executes the deployed quantitative strategy on completed candles, then validates the executable book quote before entry. Exchange validity, available margin, a selected-contract 1x equity cap, and order reconciliation are execution safeguards.";
      }
      const telemetryTitle = lid("hedgedControllerCard")?.querySelector(".zeroLossInvariantBanner + div strong");
      if (telemetryTitle) telemetryTitle.textContent = "📊 Single-leg position and account risk";
      const riskCards = lid("valHedgedDelta")?.parentElement;
      if (riskCards) riskCards.querySelector("span").textContent = "Selected-contract exposure";
      const pnlCard = lid("valHedgedCombinedPnl")?.parentElement;
      if (pnlCard) pnlCard.querySelector("span").textContent = "Open PnL (exchange / paper)";
      const moveCard = lid("valHedgedLoss10")?.parentElement;
      if (moveCard) {
        moveCard.querySelector("span").textContent = "10% adverse price move (estimate)";
        moveCard.querySelector("div").textContent = "Approximate loss on selected-contract size";
      }
      const divergenceCard = lid("valHedgedMaxDiv")?.parentElement;
      if (divergenceCard) divergenceCard.style.display = "none";
      const exposureBar = lid("pillAdrShares")?.parentElement?.parentElement;
      if (exposureBar) {
        exposureBar.querySelector("span").textContent = "CONTRACT EXPOSURE";
        exposureBar.querySelector("span + span").textContent = "Selected Futures contract; no hedge leg:";
      }
      const priceLegend = cryptoTab?.querySelector(".assetPriceLegendBar");
      if (priceLegend) {
        priceLegend.querySelector("span").textContent = "📊 CONTRACT PRICE:";
        const firstAsset = priceLegend.querySelector("#crypto_legAdrPrice");
        if (firstAsset) firstAsset.textContent = `● ${sym} perpetual`;
        const secondAsset = priceLegend.querySelector("#crypto_legStockPrice");
        if (secondAsset) secondAsset.style.display = "none";
      }
      const replayPrice = lid("valShortTermCurrentParity")?.parentElement;
      if (replayPrice) replayPrice.firstChild.textContent = "Contract price: ";
      this.setText("valShortTermCurrentParity", "—");
      const replayCaption = lid("valCritCurrentSpread")?.parentElement;
      if (replayCaption) replayCaption.firstChild.textContent = "Current price: ";
      const exitCaption = lid("valCritTpCurrentSpread")?.parentElement;
      if (exitCaption) exitCaption.firstChild.textContent = "Current price: ";
      ["valCritGapScaleIn", "valCritGapTP"].forEach((id) => {
        const example = lid(id)?.parentElement;
        if (example) example.style.display = "none";
      });
      ["barCritScaleInProgress", "barCritTPProgress"].forEach((id) => {
        const bar = lid(id)?.parentElement;
        if (bar) bar.style.display = "none";
      });
      this.setText("badgeCriteriaScaleIn", "PAPER REPLAY");
      this.setText("badgeCriteriaTP", "PAPER REPLAY");
      this.setText("valHedgedShares", `${sym} single-leg contract`);
      this.setText("lblExecutionSlippage", "Execution: current book quote checked before orders");
      const syncBacktest = lid("btnSyncFromBacktest");
      if (syncBacktest) syncBacktest.style.display = "none";
      const minProfitLabel = lid("valDeployedMinProfit")?.parentElement;
      if (minProfitLabel) minProfitLabel.firstChild.textContent = "Exit Rule: ";
      this.setText("lblAccountEquity", "Real Futures Equity");
      this.setText("badgeEquitySource", "SYNCING");
      this.setText("valAccountEquity", "—");
      this.setText("lblAvailMargin", "Real Available Margin");
      this.setText("valAvailMargin", "—");
      this.setText("lblUnrealizedPnl", "Bot Realized Net PnL (unverified)");
      this.setText("lblActivePairs", "Active Crypto Tranches");
      this.setText("lblMarginRisk", "Target Leverage");
      this.setText("valMarginRisk", "1.0x selected-contract cap");
      this.setText("lblCollateralSummary", "Selected Asset");
      const pillsContainer = lid("valCollateralPills");
      if (pillsContainer) pillsContainer.innerHTML = `<span style="font-size: 10px; background: #e0f2fe; color: #0369a1; padding: 2px 6px; border-radius: 4px; font-weight: 800;">${sym} PERP</span>`;
      this.setText("lblUpbitEquity", "Single-Leg Perpetual");
      this.setText("badgeUpbitSource", "SINGLE-LEG");
      this.setText("valUpbitEquity", `${sym} (${base} / USDT)`);
      this.setText("titleExecutionTerminal", `⚡ 1-Click ${sym} Quantitative Execution`);
      this.setText("badgeExecMode", "SINGLE-LEG PERPETUAL QUANTITATIVE ENGINE");
      this.setText("lblHedgedSyncBadge", "CRYPTO BOT PAUSED");
      this.setText("lblShortTermTitle", "Paper Replay Conditions — Single-Leg Crypto Simulation");
      this.setText("lblShortTermSubtitle", "Chart interval, strategy regimes, condition switches, and Rerun affect the historical paper simulation only.");
      this.setText("lblCritScaleInTitle", "➕ Dip Scale-In (Buy Rung / Lower Harvester)");
      this.setText("lblCritTPTitle", "🎯 Rebalance & Take-Profit (Mean Reversion)");
      this.setText("lblOrderNotional", "Order Notional (USDT)");
      this.setText("lblStepTrancheSize", `➕ Buy / Long ${sym}`);
      this.setText("lblStepTrancheSub", "SIMULATED");
      this.setText("lblReduceTrancheText", `Close ${sym} Tranches`);
      const trancheHeading = lid("valHedgedTranches")?.previousElementSibling;
      if (trancheHeading) trancheHeading.textContent = "Campaign Entry Slots";
      const utilizationHeading = lid("lblTranchePct")?.previousElementSibling;
      if (utilizationHeading) utilizationHeading.textContent = "Gross Leverage Utilization (separate from campaign slot cap):";

      // Custom-labeled Scale-In Checklist for Grid Bands
      const entryLabelMap = {
        rowCondEntryMaStretch: "1. Grid Band Trigger (Upper Rung ≥ +0.12%)",
        rowCondEntryBase: "2. ATR Dynamic Volatility Spacing",
        rowCondEntryPeak: "3. 5m Peak Rollover Filter (Exhaustion Gate)",
        rowCondEntryMaStack5m: "4. 5m Micro-Trend Neutrality Confirmation",
        rowCondEntryMaStack1h: "5. 1h Macro Divergence Boundary",
        rowCondEntryCapacity: "6. Max Active Grid Tiers (Cap: 8 Rungs)",
        rowCondEntryLeverage: "7. Account-Wide Gross Leverage (≤ 8.0x)",
        rowCondEntryMargin: "8. Buffered Margin Reserve (≥ 125%)",
        rowCondEntryEngine: "9. Grid Engine State & Configured Rate Limit",
        rowCondEntryGuard: "10. Anti-Whipsaw Bar Cadence (1 bar/rung)",
      };
      Object.entries(entryLabelMap).forEach(([id, text]) => {
        const el = lid(id)?.querySelector(".condLabel");
        if (el) el.textContent = text;
      });

      // Custom-labeled Take-Profit Checklist for Grid Rebalancing
      const exitLabelMap = {
        rowCondExitConvergence: "1. Benchmark Convergence (≤ Target Price)",
        rowCondExitDwell: "2. Anti-Churn Dwell Time (≥ 120s Hold)",
        rowCondExitBottoming: "3. Bottoming-Out Momentum Inflection",
        rowCondExitNetPnl: "4. Zero-Loss Hurdle (> +$0.05 / tranche)",
        rowCondExitActive: "5. Core Inventory Ratchet (+0.01 / +0.20)",
        rowCondExitMaStack5m: "6. 5m Exit Stack Alignment",
        rowCondExitMaStack1h: "7. 1h Macro Sizing Neutralization",
        rowCondExitPosition: "8. Position Symmetry Gate",
      };
      Object.entries(exitLabelMap).forEach(([id, text]) => {
        const el = lid(id)?.querySelector(".condLabel");
        if (el) el.textContent = text;
      });

      const paper = lid("modePaper");
      const semi = lid("modeSemiAuto");
      const live = lid("modeLive");
      const kill = lid("btnKillSwitch");
      const resetPaper = lid("btnResetPaperBalance");
      const auto = lid("lblAutoPeriodicText");
      if (auto) auto.textContent = "24/7 Autonomous Crypto Bot (continues when this browser closes)";
      if (resetPaper) resetPaper.textContent = "↺ Reset Paper $10k";

      [paper, semi, live, kill, resetPaper].forEach((btn) => {
        if (btn) {
          btn.disabled = false;
          btn.classList.remove("terminal-action-control");
          btn.style.cursor = "pointer";
        }
      });
      if (paper && !paper._boundMode) {
        paper._boundMode = true;
        paper.textContent = "✋ Manual / Paper";
        paper.addEventListener("click", () => this.setMode("paper"));
      }
      if (semi && !semi._boundMode) {
        semi._boundMode = true;
        semi.textContent = "⚡ Manual Live";
        semi.addEventListener("click", () => this.setMode("semi_auto"));
      }
      if (live && !live._boundMode) {
        live._boundMode = true;
        live.textContent = "🤖 Full-Auto";
        live.addEventListener("click", () => this.setMode("live"));
      }
      if (kill && !kill._boundKill) {
        kill._boundKill = true;
        kill.textContent = "🚨 Kill-Switch";
        kill.addEventListener("click", () => this.emergencyFlatten());
      }
      if (resetPaper && !resetPaper._boundReset) {
        resetPaper._boundReset = true;
        resetPaper.addEventListener("click", () => this.resetPaperBalance());
      }

      this.mountExecutionChartFrame();

      const replayControls = lid("shortTermExecutionSection")?.firstElementChild?.lastElementChild;
      if (replayControls && !$("crypto_btnMatchLiveReplay")) {
        const matchButton = document.createElement("button");
        matchButton.id = "crypto_btnMatchLiveReplay";
        matchButton.type = "button";
        matchButton.textContent = "Align to saved bot thresholds";
        matchButton.style.cssText = "padding:5px 10px;border:1px solid #f59e0b;border-radius:6px;background:#fff7ed;color:#9a3412;font-size:11px;font-weight:800;cursor:pointer";
        matchButton.addEventListener("click", () => this.alignReplayToLive());
        replayControls.appendChild(matchButton);
      }

      const entry = lid("btnStepTranche");
      const longEntry = lid("btnStepLongTranche");
      const exit = lid("btnReduceTranche");
      const flatten = lid("btnEmergencyFlatten");

      // Inject Direction Dropdown & Paper Indicator if not already present
      if (entry && !lid("selTrancheDirection") && entry.parentNode) {
        const dirSelect = document.createElement("select");
        dirSelect.id = "crypto_selTrancheDirection";
        dirSelect.style.cssText = "height:38px;padding:0 10px;font-size:12px;font-weight:700;background:#fff;color:#0f172a;border:1.5px solid #0284c7;border-radius:6px;cursor:pointer;";
        dirSelect.innerHTML = `
          <option value="auto">⚡ Auto (Signal Based)</option>
          <option value="long">▲ Buy / Long Dip</option>
          <option value="short">▼ Sell / Short Rip</option>
        `;
        entry.parentNode.insertBefore(dirSelect, entry);

        const paperBadge = document.createElement("span");
        paperBadge.id = "crypto_paperBadge";
        paperBadge.style.cssText = "display:inline-flex;align-items:center;padding:2px 8px;border-radius:4px;font-size:10.5px;font-weight:800;background:#fef3c7;color:#92400e;border:1px solid #fde68a;";
        paperBadge.textContent = "PAPER SIMULATION ONLY";
        entry.parentNode.appendChild(paperBadge);

        const enforceLabel = document.createElement("label");
        enforceLabel.id = "crypto_lblEnforceConditions";
        enforceLabel.style.cssText = "display:inline-flex;align-items:center;gap:6px;font-size:11px;font-weight:700;color:#334155;cursor:pointer;background:#f8fafc;padding:5px 9px;border-radius:6px;border:1.5px solid #cbd5e1;user-select:none;";
        enforceLabel.title = "When enabled, manual paper trades validate against active criteria checklist (MA Stretch, Peak, Spacing). Uncheck to trade unrestricted.";
        enforceLabel.innerHTML = `
          <input type="checkbox" id="crypto_chkEnforceConditions" checked style="cursor:pointer;accent-color:#0284c7;margin:0;width:14px;height:14px;">
          <span>Enforce Paper Conditions</span>
        `;
        entry.parentNode.appendChild(enforceLabel);
      }

      [entry, longEntry, exit, flatten].forEach((button) => {
        if (button) {
          button.disabled = false;
          button.classList.remove("terminal-action-control");
          button.style.cursor = "pointer";
        }
      });
      if (flatten && !flatten._boundFlatten) {
        flatten._boundFlatten = true;
        flatten.textContent = "🚨 Reset Paper State";
        flatten.addEventListener("click", () => this.emergencyFlatten());
      }
      if (entry && !entry._boundClick) {
        entry._boundClick = true;
        entry.addEventListener("click", () => {
          if (this.mode === "live" || this.mode === "semi_auto") {
            this.stepTrancheLive(-1);
          } else {
            this.addVirtualEntry(-1);
          }
        });
      }
      if (longEntry && !longEntry._boundClick) {
        longEntry._boundClick = true;
        longEntry.addEventListener("click", () => {
          if (this.mode === "live" || this.mode === "semi_auto") {
            this.stepTrancheLive(1);
          } else {
            this.addVirtualEntry(1);
          }
        });
      }
      if (exit && !exit._boundClick) {
        exit._boundClick = true;
        exit.addEventListener("click", () => {
          if (this.mode === "live" || this.mode === "semi_auto") {
            this.reduceTrancheLive();
          } else {
            this.exitVirtual();
          }
        });
      }
      ["1m", "5m", "15m", "1h", "4h", "1d"].forEach((value) => {
        const button = lid(`btnShortInterval${value}`);
        if (!button) return;
        button.disabled = false;
        button.addEventListener("click", () => {
          this._userSelectedInterval = true;
          this.interval = value;
          ["1m", "5m", "15m", "1h", "4h", "1d"].forEach((candidate) => {
            lid(`btnShortInterval${candidate}`)?.classList.toggle("active", candidate === value);
          });
          this._historyExhausted = false;
          this.backtestMarkers = [];
          this.setEntryTrendLoading("interval changing…");
          this.latestReplayConditionResult = null;
          this.renderMarkers();
          this.renderCurrentPositionReferenceLines();
          this.updateRulesMatchStatus();
          this.refreshChart();
          this.runBacktestIfChanged();
        });
      });

      const ticket = lid("pairOrderTicket");
      if (ticket && !lid("crypto_failClosedWarning")) {
        const warning = document.createElement("div");
        warning.id = "crypto_failClosedWarning";
        warning.style.cssText = "grid-column:1/-1;padding:9px 11px;border-radius:6px;background:#fef3c7;color:#92400e;font-size:11px;font-weight:700;margin-bottom:8px";
        const isKo = window.currentLang === "ko";
        warning.textContent = isKo
          ? "바이낸스 선물 실거래는 터미널 잠금 해제와 확인이 필요합니다. 일시정지 상태에서 선택한 전략을 실시간 봇에 배포할 수 있습니다."
          : "Real Binance Futures orders require terminal unlock and confirmation. The selected quantitative strategy can be deployed to the live bot while it is paused.";
        ticket.prepend(warning);
      }
      if (ticket) {
        const rows = ticket.querySelectorAll(":scope > .ticketRow");
        rows.forEach((row, index) => { if (index > 0) row.style.display = "none"; });
        ticket.querySelector(".presetButtonGroup")?.setAttribute("style", "display:none");
        ticket.querySelector(".dualActionButtons")?.setAttribute("style", "display:none");
        this.setText("valCalculatedMargin", "Single-leg perpetual contract");
      }

      const scalingBox = lid("cryptoDirectionalScalingBox");
      if (scalingBox) scalingBox.style.display = "block";
      const hedgeScalingBox = lid("trancheScalingBox");
      if (hedgeScalingBox) hedgeScalingBox.style.display = "none";

      const titleScaling = lid("lblTitleCryptoScaling");
      if (titleScaling) titleScaling.textContent = "Directional Sizing Multipliers";
      const subScaling = lid("lblCryptoScalingSubtitle");
      if (subScaling) subScaling.textContent = "Single-Leg Perpetual Notional Sizing";
      window.TerminalCommon?.bindSingleLegDirectionControl("crypto_", (entryDirectionMode) =>
        this.saveCryptoScaling({ entry_direction_mode: entryDirectionMode }));
      const shortTitle = lid("lblTitleShortMultiplier");
      if (shortTitle) shortTitle.textContent = "🔴 SHORT MULTIPLIER (SELL RIP)";
      const longTitle = lid("lblTitleLongMultiplier");
      if (longTitle) longTitle.textContent = "🟢 LONG MULTIPLIER (BUY DIP)";

      const notionalInput = lid("inputOrderNotional");
      if (notionalInput) {
        notionalInput.disabled = false;
        notionalInput.min = "10";
        notionalInput.max = "500";
        notionalInput.step = "5";
        notionalInput.value = "150";
        notionalInput.addEventListener("input", () => {
          this.updateLeverageMetrics();
          this.renderCryptoNotionals();
        });
      }

      const syncCryptoLong = (val) => {
        const num = parseFloat(val);
        if (!Number.isFinite(num) || num < 0.1) return;
        if (lid("badgeCryptoLongMultiplier")) lid("badgeCryptoLongMultiplier").textContent = `${num.toFixed(2)}×`;
        this.renderCryptoNotionals();
      };
      const syncCryptoShort = (val) => {
        const num = parseFloat(val);
        if (!Number.isFinite(num) || num < 0.1) return;
        if (lid("badgeCryptoShortMultiplier")) lid("badgeCryptoShortMultiplier").textContent = `${num.toFixed(2)}×`;
        this.renderCryptoNotionals();
      };

      lid("rangeCryptoLongMultiplier")?.addEventListener("input", (e) => {
        if (lid("inputCryptoLongMultiplier")) lid("inputCryptoLongMultiplier").value = parseFloat(e.target.value).toFixed(2);
        syncCryptoLong(e.target.value);
        this.lastUserMultiplierUpdate = Date.now();
        this.requestBacktest();
      });
      lid("rangeCryptoLongMultiplier")?.addEventListener("change", (e) => {
        this.lastUserMultiplierUpdate = Date.now();
        this.saveCryptoScaling({ long_multiplier: parseFloat(e.target.value) });
        this.requestBacktest();
      });
      lid("inputCryptoLongMultiplier")?.addEventListener("input", (e) => {
        const val = parseFloat(e.target.value);
        if (Number.isFinite(val) && val >= 0.1) {
          if (lid("rangeCryptoLongMultiplier")) lid("rangeCryptoLongMultiplier").value = Math.min(5.0, val).toFixed(2);
          syncCryptoLong(val);
          this.lastUserMultiplierUpdate = Date.now();
          this.requestBacktest();
        }
      });
      lid("inputCryptoLongMultiplier")?.addEventListener("change", (e) => {
        const val = parseFloat(e.target.value);
        if (Number.isFinite(val) && val >= 0.1) {
          this.lastUserMultiplierUpdate = Date.now();
          this.saveCryptoScaling({ long_multiplier: val });
          this.requestBacktest();
        }
      });

      lid("rangeCryptoShortMultiplier")?.addEventListener("input", (e) => {
        if (lid("inputCryptoShortMultiplier")) lid("inputCryptoShortMultiplier").value = parseFloat(e.target.value).toFixed(2);
        syncCryptoShort(e.target.value);
        this.lastUserMultiplierUpdate = Date.now();
        this.requestBacktest();
      });
      lid("rangeCryptoShortMultiplier")?.addEventListener("change", (e) => {
        this.lastUserMultiplierUpdate = Date.now();
        this.saveCryptoScaling({ short_multiplier: parseFloat(e.target.value) });
        this.requestBacktest();
      });
      lid("inputCryptoShortMultiplier")?.addEventListener("input", (e) => {
        const val = parseFloat(e.target.value);
        if (Number.isFinite(val) && val >= 0.1) {
          if (lid("rangeCryptoShortMultiplier")) lid("rangeCryptoShortMultiplier").value = Math.min(5.0, val).toFixed(2);
          syncCryptoShort(val);
          this.lastUserMultiplierUpdate = Date.now();
          this.requestBacktest();
        }
      });
      lid("inputCryptoShortMultiplier")?.addEventListener("change", (e) => {
        const val = parseFloat(e.target.value);
        if (Number.isFinite(val) && val >= 0.1) {
          this.lastUserMultiplierUpdate = Date.now();
          this.saveCryptoScaling({ short_multiplier: val });
          this.requestBacktest();
        }
      });
      this.renderCryptoNotionals();
      const autoToggle = lid("chkAutoPeriodic48h");
      if (autoToggle) autoToggle.addEventListener("change", () => this.toggleLiveBot(autoToggle.checked));
      const switchPosTab = (activeTab) => {
        ["tabPositions", "tabAssets", "tabDaemonActivity", "tabOrderLog"].forEach((id) => {
          const tabEl = lid(id);
          if (tabEl) tabEl.classList.toggle("active", id === activeTab);
        });
        const paneMap = {
          tabPositions: "panePositions",
          tabAssets: "paneAssets",
          tabDaemonActivity: "paneDaemonActivity",
          tabOrderLog: "paneOrderLog"
        };
        Object.entries(paneMap).forEach(([tabId, paneId]) => {
          const paneEl = lid(paneId);
          if (paneEl) paneEl.style.display = (tabId === activeTab) ? "block" : "none";
        });
      };
      ["tabPositions", "tabAssets", "tabDaemonActivity", "tabOrderLog"].forEach((id) => {
        const tabEl = lid(id);
        if (tabEl) {
          tabEl.disabled = false;
          tabEl.style.cursor = "pointer";
          tabEl.addEventListener("click", () => switchPosTab(id));
        }
      });
      const irrelevantUpbitTab = lid("tabUpbit");
      const irrelevantUpbitPane = lid("paneUpbit");
      if (irrelevantUpbitTab) irrelevantUpbitTab.style.display = "none";
      if (irrelevantUpbitPane) irrelevantUpbitPane.style.display = "none";
      const orderPane = lid("paneOrderLog");
      if (orderPane) {
        const headers = ["Timestamp (KST)", "Event", "Direction", "Filled Qty / USDT Size", "Price / Level", "Fees", "Net P&L / Return", "Status"];
        orderPane.querySelectorAll("thead th").forEach((cell, index) => {
          if (headers[index]) cell.textContent = headers[index];
        });
        if (!lid("executionHistorySummary")) {
          const summary = document.createElement("div");
          summary.id = "crypto_executionHistorySummary";
          summary.style.cssText = "display:flex;gap:14px;flex-wrap:wrap;padding:10px 13px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-size:11px;color:#475569";
          summary.textContent = "Loading persisted single-leg crypto executions…";
          orderPane.prepend(summary);
        }
      }
      const positionsPane = lid("panePositions");
      if (positionsPane) {
        const headers = ["Position", "Asset", "Side", "Quantity", "Entry Price", "USDT Size", "Est. Margin", "Unrealized P&L / ROE"];
        positionsPane.querySelectorAll("thead th").forEach((cell, index) => {
          if (headers[index]) cell.textContent = headers[index];
        });
        if (!lid("activePositionsSummary")) {
          const summary = document.createElement("div");
          summary.id = "crypto_activePositionsSummary";
          summary.style.cssText = "display:flex;gap:14px;flex-wrap:wrap;padding:10px 13px;background:#f8fafc;border-bottom:1px solid #e2e8f0;font-size:11px;color:#475569";
          summary.textContent = "Loading current single-leg crypto position sizes…";
          positionsPane.prepend(summary);
        }
      }

      const progressBar = lid("barTrancheProgress");
      const utilizationLabel = progressBar?.parentElement?.previousElementSibling?.querySelector("span");
      if (utilizationLabel) utilizationLabel.textContent = "Gross Leverage Utilization (separate from campaign slot cap):";

      this.renderLiveRulesPanel();
      const saveLiveCooldown = lid("btnSaveLiveCooldown");
      if (saveLiveCooldown && !saveLiveCooldown._boundClick) {
        saveLiveCooldown._boundClick = true;
        saveLiveCooldown.addEventListener("click", () => this.saveLiveBotRate());
      }
      const liveTradeRate = lid("inputLiveTradeRate");
      if (liveTradeRate && !liveTradeRate._boundInput) {
        liveTradeRate._boundInput = true;
        liveTradeRate.addEventListener("input", () => this.renderTradeRatePreview());
      }
      window.terminalLockManager?.applyState?.();

      const tab = $("tabContentCrypto");
      if (tab) {
        Array.from(tab.querySelectorAll("span")).forEach((element) => {
          if (element.textContent.trim() === "LIVE BINANCE EXECUTION") element.textContent = "PAPER / BACKTEST ONLY";
          if (element.textContent.trim() === "ARMED & LIVE") element.textContent = "PAPER LADDER";
        });
      }

      this.bindResearchConditions();
      this.renderParadigmNav();
      this.renderGridLadderSection();
      this.setParadigm(this.currentParadigm || "grid");
    },

    bindResearchConditions() {
      const researchIds = [
        "chkCondEntryMaStretch", "chkCondEntryBase", "chkCondEntryPeak", "chkCondEntryMaStack5m",
        "chkCondEntryMaStack1h",
        "chkCondExitConvergence", "chkCondExitDwell", "chkCondExitBottoming",
      ];
      researchIds.forEach((id) => {
        const input = lid(id);
        if (!input) return;
        input.onchange = null;
        input.dataset.terminalPaperControl = "true";
        input.disabled = false;
        input.addEventListener("change", () => {
          input.dataset.unsaved = "true";
          this.updateDeployButtonState();
          this.updateRulesMatchStatus();
          this.requestBacktest();
        });
      });
      const labels = {
        valCondEntryMaStretch: "Replay: require selected Entry Z",
        valCondEntryBase: "Replay: require +0.10pt spacing from prior same-side entry",
        valCondEntryPeak: "Replay: require z-score rollover",
        valCondEntryMaStack5m: "Replay: require MA7 / MA24 alignment",
        valCondEntryMaStack1h: "Replay: require 1h macro support alignment",
        valCondExitConvergence: "Replay: require selected Exit Z",
        valCondExitDwell: "Replay: minimum four bars held",
        valCondExitBottoming: "Replay: require convergence rollover",
      };
      Object.entries(labels).forEach(([id, text]) => this.setText(id, text));
      ["chkCondEntryCapacity", "chkCondEntryLeverage",
       "chkCondEntryMargin", "chkCondEntryEngine", "chkCondEntryGuard", "chkCondExitActive",
       "chkCondExitNetPnl", "chkCondExitMaStack5m", "chkCondExitMaStack1h", "chkCondExitPosition"].forEach((id) => {
        const input = lid(id); if (input) { input.dataset.terminalUnavailable = "true"; input.disabled = true; input.title = "Not a Tab 4 replay condition; live exchange safeguards are shown separately"; }
      });
    },

    gridMatrixTemplate() {
      return `
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;margin-bottom:9px">
          <strong style="font-size:13px;color:#0f172a">Paper Grid replay thresholds</strong>
          <span style="font-size:10px;font-weight:800;color:#0369a1;background:#e0f2fe;padding:3px 8px;border-radius:5px">PAPER ONLY · no resting orders</span>
        </div>
        <div style="display:flex;gap:16px;align-items:center;flex-wrap:wrap;font-size:11px;color:#334155">
          <label>Entry |Z| ≥ <input id="crypto_gridReplayEntryZ" type="number" min="0.1" max="10" step="0.1" value="${Number(this.gridReplayEntryZ ?? 1.5)}" style="width:62px;font-weight:800"></label>
          <label>Exit |Z| ≤ <input id="crypto_gridReplayExitZ" type="number" min="0" max="5" step="0.05" value="${Number(this.gridReplayExitZ ?? 0.25)}" style="width:62px;font-weight:800"></label>
          <button id="crypto_gridReplayRerun" type="button" style="background:#0284c7;color:white;border:0;border-radius:5px;padding:6px 10px;font-size:11px;font-weight:800;cursor:pointer">Rerun paper</button>
        </div>
        <p style="margin:8px 0 0;font-size:10.5px;color:#64748b">These thresholds and the enabled replay filters determine the paper arrows. Live Grid settings are saved separately in the authenticated bot panel.</p>
      `;
    },

    renderParadigmNav() {
      const criteriaGrid = $("tabContentCrypto")?.querySelector(".shortTermCriteriaGrid");
      if (!criteriaGrid) return;
      let nav = $("crypto_paradigmNav");
      if (!nav) {
        nav = document.createElement("div");
        nav.id = "crypto_paradigmNav";
        nav.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:8px;margin:14px 0 10px;padding:10px 14px;background:#f8fafc;border:1.5px solid #cbd5e1;border-radius:10px;flex-wrap:wrap;";
        nav.innerHTML = `
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span style="font-size:11px;font-weight:800;color:#475569;margin-right:2px;letter-spacing:0.5px;">STRATEGY REGIME:</span>
            <button id="crypto_tabParadigm_grid" class="lighterParadigmBtn" type="button" data-mode="grid" style="border:1.5px solid #7c3aed;background:#7c3aed;color:#fff;border-radius:6px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">🏛️ Dynamic Grid</button>
            <button id="crypto_tabParadigm_ou_quant" class="lighterParadigmBtn" type="button" data-mode="ou_quant" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">🔬 Ornstein-Uhlenbeck SDE</button>
            <button id="crypto_tabParadigm_ma_stack" class="lighterParadigmBtn" type="button" data-mode="ma_stack" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">📈 Trend MA Stack</button>
            <button id="crypto_tabParadigm_multi_factor" class="lighterParadigmBtn" type="button" data-mode="multi_factor" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">⚖️ Multi-Factor Gate</button>
            <button id="crypto_tabParadigm_trend_pullback" class="lighterParadigmBtn" type="button" data-mode="trend_pullback" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">🌊 Macro Trend Reversion</button>
            <button id="crypto_tabParadigm_ma_acceleration" class="lighterParadigmBtn" type="button" data-mode="ma_acceleration" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">🚀 MA Acceleration</button>
            <button id="crypto_tabParadigm_ma_proximity" class="lighterParadigmBtn" type="button" data-mode="ma_proximity" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">↔ MA Pullback</button>
            <button id="crypto_tabParadigm_golden_death_cross" class="lighterParadigmBtn" type="button" data-mode="golden_death_cross" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">⚔️ Golden & Death Cross</button>
            <button id="crypto_tabParadigm_macd_reversal" class="lighterParadigmBtn" type="button" data-mode="macd_reversal" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">〽️ MACD Reversal</button>
            <button id="crypto_tabParadigm_macd_zero_cross" class="lighterParadigmBtn" type="button" data-mode="macd_zero_cross" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">↕️ MACD Zero Cross</button>
            <button id="crypto_tabParadigm_macd_hist_turn" class="lighterParadigmBtn" type="button" data-mode="macd_hist_turn" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">↪️ MACD ΔH Turn</button>
            <button id="crypto_tabParadigm_macd_strength_scaleout" class="lighterParadigmBtn" type="button" data-mode="macd_strength_scaleout" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">📶 MACD 30% + 2 Peaks</button>
            <button id="crypto_tabParadigm_custom" class="lighterParadigmBtn" type="button" data-mode="custom" style="border:1.5px solid #cbd5e1;background:#fff;color:#475569;border-radius:6px;padding:6px 12px;font-size:11.5px;font-weight:700;cursor:pointer;">🛠️ Rule Composer</button>
          </div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span id="crypto_liveBotStrategyBadge" style="font-size:10px;font-weight:800;padding:4px 8px;border-radius:6px;background:#dcfce7;color:#166534;border:1px solid #86efac;display:none;">
              ● LIVE BOT: DYNAMIC GRID
            </span>
            <div id="crypto_paradigmBadge" style="font-size:10px;font-weight:800;padding:4px 10px;border-radius:999px;background:#e0e7ff;color:#4338ca;border:1px solid #c7d2fe;">
              PARITY HARVESTING · GRID ARB
            </div>
          </div>
        `;
        criteriaGrid.parentNode.insertBefore(nav, criteriaGrid);
        ["grid", "ou_quant", "ma_stack", "multi_factor", "trend_pullback", "ma_acceleration", "ma_proximity", "golden_death_cross", "macd_reversal", "macd_zero_cross", "macd_strength_scaleout", "custom", "macd_hist_turn"].forEach((mode) => {
          const btn = $(`crypto_tabParadigm_${mode}`);
          if (btn) btn.addEventListener("click", () => {
            this._userSelectedParadigm = true;
            this.setParadigm(mode);
          });
        });
      }
    },

    async setParadigm(mode, options = {}) {
      if (!this.paradigms[mode]) return;
      this.currentParadigm = mode;
      const macroPeriod = lid("macroMaPeriod");
      if (macroPeriod) macroPeriod.disabled = ["ou_quant", "ma_stack", "ma_proximity"].includes(mode);
      safeStorage.setItem(STRATEGY_STORAGE_KEY, mode);
      this.backtestMarkers = [];
      this.clearEntryTrend();
      this.latestReplayConditionResult = null;
      const targets = lid("tradeMarkerTargets");
      if (targets) targets.textContent = "";
      const svg = lid("tradeTrianglesLayer");
      if (svg) svg.innerHTML = "";
      const summary = lid("dynamicBacktestStatus");
      if (summary) summary.textContent = "Calculating strategy signals…";
      this.renderMarkers();
      this.renderCurrentPositionReferenceLines();
      const p = this.paradigms[mode];

      if (typeof document.querySelectorAll === "function") {
        $("tabContentCrypto").querySelectorAll(".lighterParadigmBtn").forEach((btn) => {
          const isCurrent = btn.dataset.mode === mode;
          btn.style.background = isCurrent ? "#7c3aed" : "#fff";
          btn.style.color = isCurrent ? "#fff" : "#475569";
          btn.style.borderColor = isCurrent ? "#7c3aed" : "#cbd5e1";
          btn.style.fontWeight = isCurrent ? "800" : "700";
        });
      }

      const badge = $("crypto_paradigmBadge");
      if (badge) badge.textContent = p.badge;

      this.setText("lblCritScaleInTitle", p.title);
      const descEl = lid("txtCritScaleInDesc");
      if (descEl) descEl.innerHTML = p.desc;
      this.setText("lblCritTPTitle", p.tpTitle);
      const tpDescEl = lid("txtCritTPDesc");
      if (tpDescEl) tpDescEl.innerHTML = p.tpDesc;

      Object.entries(p.entryLabels).forEach(([id, text]) => {
        const el = lid(id)?.querySelector(".condLabel");
        if (el) el.textContent = text;
      });
      Object.entries(p.exitLabels).forEach(([id, text]) => {
        const el = lid(id)?.querySelector(".condLabel");
        if (el) el.textContent = text;
      });
      Object.entries(p.researchLabels).forEach(([id, text]) => this.setText(id, text));

      // The inherited paired-asset checklist contains rules that this
      // single-leg replay does not evaluate. Show only wired replay switches;
      // live-only exchange safeguards are reported in the separate bot panel.
      const sharedRules = window.TerminalCommon.inheritedStrategyConditions(mode, "crypto_");
      const wiredReplayRows = Object.fromEntries(sharedRules.map(rule => [`rowCond${rule.suffix}`, rule.label]));
      const inheritedRows = typeof document.querySelectorAll === "function"
        ? Array.from(document.querySelectorAll('[id^="crypto_rowCondEntry"], [id^="crypto_rowCondExit"]')).map(node => node.id.slice("crypto_".length)) : [];
      [...new Set([...Object.keys(p.entryLabels), ...Object.keys(p.exitLabels), ...inheritedRows, "rowCondEntryMaStack1h"])].forEach((id) => {
        const row = lid(id);
        if (!row) return;
        row.dataset.terminalRuleSelected = wiredReplayRows[id] ? "true" : "false";
        row.style.display = wiredReplayRows[id] ? "" : "none";
        if (wiredReplayRows[id]) {
          const label = row.querySelector(".condLabel");
          if (label) label.textContent = wiredReplayRows[id];
        }
      });

      const ladderSec = $("crypto_gridMatrixSection");
      let detailSec = $("crypto_paradigmDetailSection");
      const rulesPanel = $("cryptoLiveRulesPanel");
      if (!detailSec && ladderSec) {
        detailSec = document.createElement("div");
        detailSec.id = "crypto_paradigmDetailSection";
        detailSec.style.cssText = "margin-top:14px;background:#ffffff;border:1.5px solid #cbd5e1;border-radius:10px;padding:16px;box-shadow:0 1px 3px rgba(0,0,0,0.05);display:none;";
        if (rulesPanel) {
          ladderSec.parentNode.insertBefore(detailSec, rulesPanel);
        } else {
          ladderSec.parentNode.insertBefore(detailSec, ladderSec.nextSibling);
        }
      }

      window.TerminalCommon?.prepareConditionGroups?.("crypto_", detailSec);
      window.TerminalCommon?.mountHourlyHistogram?.("crypto_", detailSec, this);
      window.TerminalCommon?.mountTakeProfitControls?.("crypto_", detailSec, this);
      window.TerminalCommon?.mountTakeProfitControls?.("crypto_", detailSec, this, "stop_loss");
      if (mode === "grid") {
        if (ladderSec) ladderSec.style.display = "block";
        if (detailSec) detailSec.style.display = "none";
      } else {
        if (ladderSec) ladderSec.style.display = "none";
        if (detailSec) {
          detailSec.style.display = "block";
          detailSec.innerHTML = this.renderParadigmDetail(mode);
          if (!["ou_quant", "ma_stack", "macd_reversal", "macd_zero_cross", "macd_strength_scaleout", "macd_hist_turn"].includes(mode)) detailSec.insertAdjacentHTML("beforeend",
            '<div id="crypto_replayConditions" style="display:grid;gap:6px;margin-top:14px;"></div>');
          this.bindParadigmDetailEvents(mode);
        }
      }

      window.TerminalCommon?.groupConditionControls?.("crypto_", detailSec, mode);
      if (mode === "ma_proximity" && this.botState) this.renderLiveConditionStatus(this.botState);

      if ($("tabContentCrypto")?.style.display !== "none") this.runBacktest();
      this.updateRulesMatchStatus();
      this.updateDeployButtonState();
      this.applyExecutionLock();
      if (options.deployLive) await this.deployLiveStrategy({ skipConfirm: true, source: "regime" });
    },

    renderParadigmDetail(mode) {
      if (mode === "ou_quant") {
        const liveEntryZ = Number(this.botState?.strategy_params?.entry_z ?? this.botState?.entry_z ?? 1.4).toFixed(1);
        const liveExitZ = Number(this.botState?.strategy_params?.exit_z ?? this.botState?.exit_z ?? 0.20).toFixed(2);
        const liveOu = this.botState?.strategy_mode === "ou_quant" ? this.botState : {};
        const ouChecked = (key) => liveOu[key] !== false ? "checked" : "";
        const ouNumber = (key, fallback) => Number(liveOu[key] ?? fallback);
        const ouRowStyle = "display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:7px 9px;border:1px solid #e2e8f0;border-radius:6px;background:#f8fafc;font-size:12px;color:#334155;";
        const ouToggleStyle = "appearance:auto;display:inline-block;width:16px;height:16px;min-width:16px;margin:0;flex:none;";
        const ouNumberStyle = "display:inline-block;width:62px;height:26px;margin:0;padding:2px 5px;border:1px solid #cbd5e1;border-radius:4px;font-size:12px;";
        return `
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;border-bottom:1.5px solid #e2e8f0;padding-bottom:12px;margin-bottom:14px;">
            <div>
              <div style="display:flex;align-items:center;gap:8px;">
                <span style="font-size:18px;">🔬</span>
                <strong style="font-size:14px;color:#0f172a;text-transform:uppercase;letter-spacing:0.5px;">Ornstein-Uhlenbeck Continuous Drift & Cointegration Matrix</strong>
                <span style="background:#e0e7ff;color:#4338ca;font-size:10px;font-weight:800;padding:2px 8px;border-radius:999px;border:1px solid #c7d2fe;">SDE CALIBRATED</span>
              </div>
              <p style="margin:4px 0 0;color:#64748b;font-size:11.5px;">Continuous stochastic differential equation calibration: dX = θ(μ - X)dt + σdW · Normalized Z-score mean reversion.</p>
            </div>
            <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap;">
              <div style="display:flex;align-items:center;gap:6px;">
                <span style="font-size:11px;font-weight:700;color:#475569;">Entry Z:</span>
                <input id="crypto_rangeOuEntryZ" type="range" min="0.8" max="3.0" step="0.05" value="${liveEntryZ}" aria-label="OU Entry Z-score threshold slider" style="width:90px;height:24px;margin:0;cursor:pointer;accent-color:#7c3aed;">
                <input id="crypto_inpOuEntryZ" type="number" step="0.05" min="0.8" max="3.0" value="${liveEntryZ}" style="width:54px;height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 5px;font-size:11px;font-weight:700;">
                <span id="crypto_valOuEntryZBadge" style="font-size:10px;font-weight:800;color:#6d28d9;background:#f5f3ff;border:1px solid #ddd6fe;padding:2px 6px;border-radius:4px;">≥ ${liveEntryZ}σ</span>
              </div>
              <div style="display:flex;align-items:center;gap:6px;">
                <span style="font-size:11px;font-weight:700;color:#475569;">Exit Z:</span>
                <input id="crypto_rangeOuExitZ" type="range" min="0.05" max="0.80" step="0.05" value="${liveExitZ}" aria-label="OU Exit Z-score threshold slider" style="width:90px;height:24px;margin:0;cursor:pointer;accent-color:#0284c7;">
                <input id="crypto_inpOuExitZ" type="number" step="0.05" min="0.05" max="0.80" value="${liveExitZ}" style="width:54px;height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 5px;font-size:11px;font-weight:700;">
                <span id="crypto_valOuExitZBadge" style="font-size:10px;font-weight:800;color:#0369a1;background:#f0f9ff;border:1px solid #bae6fd;padding:2px 6px;border-radius:4px;">≤ ${liveExitZ}σ</span>
              </div>
              <button id="crypto_btnOuReplay" type="button" style="border:1px solid #7c3aed;background:#7c3aed;color:#fff;border-radius:4px;padding:4px 10px;font-size:11px;font-weight:700;cursor:pointer;">Rerun SDE</button>
            </div>
          </div>
          <div data-terminal-rule-group="entry" id="crypto_ouEntryConditions" style="display:grid;gap:8px;margin:12px 0 14px;">
            <strong style="font-size:12px;color:#0f172a;">Entry conditions · switches and values apply to replay; Deploy saves them to the live bot</strong>
            <div style="${ouRowStyle}"><input id="crypto_ouUseEntryZ" type="checkbox" aria-label="Enable minimum entry Z" style="${ouToggleStyle}" ${ouChecked("ou_use_entry_z")}><span>1. Minimum |Z| (Entry Z above)</span><span class="condBadge neutral" id="crypto_ouStatusEntryZ">WAITING</span></div>
            <div style="${ouRowStyle}"><input id="crypto_ouUseHalflife" type="checkbox" aria-label="Enable maximum half-life" style="${ouToggleStyle}" ${ouChecked("ou_use_halflife")}><span>2. Maximum half-life</span><input id="crypto_ouHalflifeMax" type="number" aria-label="Maximum half-life parameter" min="1" max="50" step="0.5" value="${ouNumber("ou_halflife_max", 8)}" style="${ouNumberStyle}"><span>× 4 bars</span><span class="condBadge neutral" id="crypto_ouStatusHalflife">WAITING</span></div>
            <div style="${ouRowStyle}"><input id="crypto_ouUseMinDeviation" type="checkbox" aria-label="Enable minimum OU deviation" style="${ouToggleStyle}" ${ouChecked("ou_use_min_abs_deviation")}><span>3. Minimum deviation from OU mean</span><input id="crypto_ouMinDeviation" type="number" aria-label="Minimum OU deviation in percentage points" min="0" max="5" step="0.01" value="${ouNumber("ou_min_abs_deviation_pp", 0.25)}" style="${ouNumberStyle}"><span>pp</span><span class="condBadge neutral" id="crypto_ouStatusMinDeviation">WAITING</span></div>
            <div style="${ouRowStyle}"><input id="crypto_ouUseMacroTrend" type="checkbox" aria-label="Enable macro EMA alignment" style="${ouToggleStyle}" ${ouChecked("ou_use_macro_trend")}><span>4. Macro EMA slope aligned · EMA</span><input id="crypto_ouMacroSpan" type="number" aria-label="Macro EMA span" min="5" max="120" step="1" value="${ouNumber("ou_macro_ema_span", 60)}" style="${ouNumberStyle}"><span>over</span><input id="crypto_ouMacroSlopeBars" type="number" aria-label="Macro EMA slope comparison bars" min="1" max="60" step="1" value="${ouNumber("ou_macro_slope_bars", 12)}" style="${ouNumberStyle}"><span>bars</span><span class="condBadge neutral" id="crypto_ouStatusMacroTrend">WAITING</span></div>
            <div style="${ouRowStyle}"><input id="crypto_ouUseStopZone" type="checkbox" aria-label="Enable upper entry Z limit" style="${ouToggleStyle}" ${ouChecked("ou_use_stop_zone")}><span>5. Entry below emergency |Z| limit</span><input id="crypto_ouStopZ" type="number" aria-label="Emergency Z limit" min="1.5" max="6" step="0.05" value="${ouNumber("ou_stop_z", 3.5)}" style="${ouNumberStyle}"><span>σ</span><span class="condBadge neutral" id="crypto_ouStatusStopZone">WAITING</span></div>
            <small style="color:#64748b;">Live order-book quote confirmation and account safety checks are separate. Historical replay has no order-book quotes.</small>
          </div>
          <div data-terminal-rule-group="exit" id="crypto_ouExitConditions" style="display:grid;gap:8px;margin:12px 0 14px;">
            <strong style="font-size:12px;color:#0f172a;">Exit condition</strong>
            <div style="${ouRowStyle}"><input id="crypto_ouUseExitZ" type="checkbox" aria-label="Enable neutral Z exit" style="${ouToggleStyle}" ${ouChecked("ou_use_exit_z")}><span>1. OU neutral |Z| target (Exit Z above)</span><span class="condBadge neutral" id="crypto_ouStatusExitZ">WAITING</span></div>
            <div style="${ouRowStyle}"><span>Emergency stop (always active)</span><span class="condBadge neutral" id="crypto_ouStatusEmergencyStop">WAITING</span></div>
            <small id="crypto_ouStatusSource" style="color:#64748b;">PAPER · Awaiting completed-candle replay</small>
            <small style="color:#64748b;">Emergency stop at the upper Z limit remains active. Replay uses price signals only; live execution also checks current quotes and positions.</small>
          </div>
          <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;">
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">Reversion Speed (θ)</small>
              <strong id="crypto_valOuTheta" style="font-size:15px;color:#0f172a;">Awaiting replay</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">Equilibrium Half-Life (τ)</small>
              <strong id="crypto_valOuHalfLife" style="font-size:15px;color:#0284c7;">Awaiting replay</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">Replay macro EMA slope</small>
              <strong id="crypto_valOuMacroSlope" style="font-size:15px;color:#16a34a;">Awaiting completed bars</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">Current SDE Divergence</small>
              <strong id="crypto_valOuZScore" style="font-size:15px;color:#7c3aed;">Awaiting replay</strong>
            </div>
          </div>
        `;
      }
      if (mode === "ma_stack") {
        const savedMa = this.botState?.strategy_mode === "ma_stack" ? this.botState : {};
        return `
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;border-bottom:1.5px solid #e2e8f0;padding-bottom:12px;margin-bottom:14px;">
            <div>
              <div style="display:flex;align-items:center;gap:8px;">
                <span style="font-size:18px;">📈</span>
                <strong style="font-size:14px;color:#0f172a;text-transform:uppercase;letter-spacing:0.5px;">Multi-Timeframe Trend & Momentum Exhaustion Tracker</strong>
                <span style="background:#fef3c7;color:#b45309;font-size:10px;font-weight:800;padding:2px 8px;border-radius:999px;border:1px solid #fde68a;">MOMENTUM DIP MONITOR</span>
              </div>
              <p style="margin:4px 0 0;color:#64748b;font-size:11.5px;">Tracks 5m & 1h moving average cascade (MA7 / MA24 / MA60) · Filters out violent trend crashes with counter-leg absorption.</p>
            </div>
            <div style="display:flex;align-items:center;gap:8px;">
              <span style="font-size:11px;font-weight:700;color:#475569;">Min Stretch %:</span>
              <input id="crypto_inpMaStretchMin" type="number" step="0.05" value="0.30" style="width:58px;height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 6px;font-size:11px;font-weight:700;">
              <span style="font-size:11px;font-weight:700;color:#475569;">Trailing Stop %:</span>
              <input id="crypto_inpMaTrailingStop" type="number" step="0.05" value="0.15" style="width:58px;height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 6px;font-size:11px;font-weight:700;">
              <span style="font-size:11px;font-weight:700;color:#475569;">Min Neg Bars:</span>
              <input id="crypto_inpMaMinDiffBars" type="number" min="1" max="10" step="1" value="2" style="width:50px;height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 6px;font-size:11px;font-weight:700;" aria-label="Minimum consecutive bars in MA diff series">
              <button id="crypto_btnMaReplay" type="button" style="border:1px solid #7c3aed;background:#7c3aed;color:#fff;border-radius:4px;padding:4px 10px;font-size:11px;font-weight:700;cursor:pointer;">Rerun Trend</button>
            </div>
          </div>
          <div style="display:grid;gap:8px;margin-bottom:12px;">
            <label data-terminal-rule-group="entry" style="display:flex;flex-direction:row !important;justify-content:flex-start;flex-wrap:wrap;align-items:center;gap:8px;font-size:12px;"><input id="crypto_maUseDiffHook" type="checkbox" style="width:16px;height:16px;" ${savedMa.use_ma_diff_hook !== false ? "checked" : ""}>Entry · MA diff turnaround after the configured streak<span class="condBadge neutral" id="crypto_maStatusDiffHook">UNAVAILABLE</span></label>
            <label data-terminal-rule-group="exit" style="display:flex;flex-direction:row !important;justify-content:flex-start;flex-wrap:wrap;align-items:center;gap:8px;font-size:12px;"><input id="crypto_maUseDiffExit" type="checkbox" style="width:16px;height:16px;" ${savedMa.use_ma_diff_exit !== false ? "checked" : ""}>Exit · Opposite MA diff turnaround<span class="condBadge neutral" id="crypto_maStatusDiffExit">N/A</span></label>
            <small id="crypto_maDiffStatusSource" style="color:#64748b;">PAPER · Awaiting completed-candle replay</small>
          </div>
          <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;">
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">5m MA Cascade</small>
              <strong style="font-size:15px;color:#dc2626;">P &lt; MA7 &lt; MA24 &lt; MA60</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">60-MA Stretch Gap</small>
              <strong id="crypto_valMaStretchGap" style="font-size:15px;color:#7c3aed;">-0.38% (Oversold Dip)</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">1h Macro Trend Anchor</small>
              <strong style="font-size:15px;color:#16a34a;">Bullish Support ($138.80)</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">Golden Cross Distance</small>
              <strong style="font-size:15px;color:#0284c7;">+0.075 pts to MA24</strong>
            </div>
          </div>
        `;
      }
      if (mode === "multi_factor") {
        return `
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;border-bottom:1.5px solid #e2e8f0;padding-bottom:12px;margin-bottom:14px;">
            <div>
              <div style="display:flex;align-items:center;gap:8px;">
                <span style="font-size:18px;">⚖️</span>
                <strong style="font-size:14px;color:#0f172a;text-transform:uppercase;letter-spacing:0.5px;">Multi-Factor Quantitative Confluence Voting Panel</strong>
                <span style="background:#f0fdf4;color:#15803d;font-size:10px;font-weight:800;padding:2px 8px;border-radius:999px;border:1px solid #bbf7d0;">VOTING ACTIVE</span>
              </div>
              <p style="margin:4px 0 0;color:#64748b;font-size:11.5px;">Requires multi-signal quorum consensus: Z-Score stretch, velocity acceleration, MA divergence, and local extremum.</p>
            </div>
            <div style="display:flex;align-items:center;gap:8px;">
              <span style="font-size:11px;font-weight:700;color:#475569;">Quorum Required:</span>
              <select id="crypto_selFactorQuorum" style="height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 6px;font-size:11px;font-weight:700;">
                <option value="2">2 of 4 Votes</option>
                <option value="3" selected>3 of 4 Votes (Default)</option>
                <option value="4">4 of 4 (Strict)</option>
              </select>
              <button id="crypto_btnFactorReplay" type="button" style="border:1px solid #7c3aed;background:#7c3aed;color:#fff;border-radius:4px;padding:4px 10px;font-size:11px;font-weight:700;cursor:pointer;">Rerun Voting</button>
            </div>
          </div>
          <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;">
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <small style="color:#64748b;font-weight:700;font-size:10px;text-transform:uppercase;">Factor 1: Z-Score</small>
                <span style="background:#dcfce7;color:#166534;font-size:9px;font-weight:800;padding:1px 5px;border-radius:4px;">YES (1.84σ)</span>
              </div>
              <strong style="font-size:13px;color:#0f172a;display:block;margin-top:4px;">Price Dislocation</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <small style="color:#64748b;font-weight:700;font-size:10px;text-transform:uppercase;">Factor 2: Velocity</small>
                <span style="background:#dcfce7;color:#166534;font-size:9px;font-weight:800;padding:1px 5px;border-radius:4px;">YES (ΔV &gt; 0)</span>
              </div>
              <strong style="font-size:13px;color:#0f172a;display:block;margin-top:4px;">Acceleration Crest</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <small style="color:#64748b;font-weight:700;font-size:10px;text-transform:uppercase;">Factor 3: 7-MA Gap</small>
                <span style="background:#dcfce7;color:#166534;font-size:9px;font-weight:800;padding:1px 5px;border-radius:4px;">YES (0.11pt)</span>
              </div>
              <strong style="font-size:13px;color:#0f172a;display:block;margin-top:4px;">Short-Term Stretch</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <small style="color:#64748b;font-weight:700;font-size:10px;text-transform:uppercase;">Factor 4: Extremum</small>
                <span style="background:#fee2e2;color:#991b1b;font-size:9px;font-weight:800;padding:1px 5px;border-radius:4px;">NO (Mid-Band)</span>
              </div>
              <strong style="font-size:13px;color:#0f172a;display:block;margin-top:4px;">12-Bar Range Extremum</strong>
            </div>
          </div>
        `;
      }
      if (mode === "trend_pullback") {
        return `
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;border-bottom:1.5px solid #e2e8f0;padding-bottom:12px;margin-bottom:14px;">
            <div>
              <div style="display:flex;align-items:center;gap:8px;">
                <span style="font-size:18px;">🌊</span>
                <strong style="font-size:14px;color:#0f172a;text-transform:uppercase;letter-spacing:0.5px;">Macro Trendline Pullback & Micro-Reversion Engine</strong>
                <span id="crypto_valTrendRegimeBadge" style="background:#dcfce7;color:#166534;font-size:10px;font-weight:800;padding:2px 8px;border-radius:999px;border:1px solid #bbf7d0;">REGIME: ACTIVE</span>
              </div>
              <p style="margin:4px 0 0;color:#64748b;font-size:11.5px;">Buys dips under rising macro trendlines when short-term hooks up · Sells rips above falling trendlines when short-term hooks down.</p>
            </div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <span style="font-size:11px;font-weight:700;color:#475569;">Pullback Δ:</span>
              <input id="crypto_inpTrendPullbackDist" type="number" step="0.05" value="0.15" style="width:58px;height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 6px;font-size:11px;font-weight:700;">
              <span style="font-size:11px;font-weight:700;color:#475569;">TP Offset:</span>
              <input id="crypto_inpTrendTpDist" type="number" step="0.05" value="0.05" style="width:58px;height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 6px;font-size:11px;font-weight:700;">
              <span style="font-size:11px;font-weight:700;color:#475569;">Macro Win:</span>
              <input id="crypto_inpTrendMacroWindow" type="number" step="4" value="24" style="width:52px;height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 6px;font-size:11px;font-weight:700;">
              <button id="crypto_btnTrendReplay" type="button" style="border:1px solid #7c3aed;background:#7c3aed;color:#fff;border-radius:4px;padding:4px 10px;font-size:11px;font-weight:700;cursor:pointer;">Rerun Trend</button>
            </div>
          </div>
          <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;">
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">Macro Trend Slope (β)</small>
              <strong id="crypto_valTrendSlope" style="font-size:15px;color:#0f172a;">+0.0034 / bar</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">Current Trendline Level</small>
              <strong id="crypto_valTrendlinePrice" style="font-size:15px;color:#0284c7;">139.24%</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">Distance to Trendline (Δ)</small>
              <strong id="crypto_valTrendDistance" style="font-size:15px;color:#16a34a;">-0.18% (Dip Active)</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">Micro-Reversal Hook</small>
              <strong id="crypto_valTrendMicroState" style="font-size:15px;color:#7c3aed;">Armed (Hook Detected)</strong>
            </div>
          </div>
        `;
      }
      if (mode === "ma_proximity") {
        const saved = this.botState?.strategy_mode === mode ? this.botState?.strategy_params : null;
        return window.TerminalCommon.renderMaProximityControls("crypto_", saved);
      }
      if (mode === "ma_acceleration") {
        const selectedMaPeriod = this.botState?.strategy_mode === mode ? Number(this.botState.ma_accel_period ?? 24) : 24;
        return `
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;border-bottom:1.5px solid #e2e8f0;padding-bottom:12px;margin-bottom:14px;">
            <div>
              <div style="display:flex;align-items:center;gap:8px;">
                <span style="font-size:18px;">🚀</span>
                <strong style="font-size:14px;color:#0f172a;text-transform:uppercase;letter-spacing:0.5px;">Newtonian MA Velocity & Acceleration Engine</strong>
                <span id="crypto_valMaAccelRegimeBadge" style="background:#ecfdf5;color:#065f46;font-size:10px;font-weight:800;padding:2px 8px;border-radius:999px;border:1px solid #a7f3d0;">2ND ORDER DERIVATIVE</span>
              </div>
              <p style="margin:4px 0 0;color:#64748b;font-size:11.5px;">Kinetic Trigger: MA rising & accelerating (dMA/dt &gt; 0, d²MA/dt² &gt; 0) + price pullback below MA for Long; or MA falling & decelerating (dMA/dt &lt; 0, d²MA/dt² &lt; 0) + price bounce above MA for Short.</p>
            </div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <span style="font-size:11px;font-weight:700;color:#475569;">MA Window:</span>
              <select id="crypto_inpMaAccelPeriod" aria-label="MA acceleration chart period" style="width:118px;height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 6px;font-size:11px;font-weight:700;">${chartMaPeriodOptions(selectedMaPeriod)}</select>
              <span style="font-size:11px;font-weight:700;color:#475569;">Min Velocity (V):</span>
              <input id="crypto_inpMaAccelMinSlope" type="number" step="0.001" value="0.0" style="width:64px;height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 6px;font-size:11px;font-weight:700;">
              <span style="font-size:11px;font-weight:700;color:#475569;">Min Accel (A):</span>
              <input id="crypto_inpMaAccelMinAccel" type="number" step="0.0001" value="0.0" style="width:68px;height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 6px;font-size:11px;font-weight:700;">
              <label>Max distance from MA (%) <input id="crypto_inpMaMaxDistance" type="number" min="0" max="100" step="0.01" value="${this.botState?.strategy_mode === mode ? Number(this.botState?.strategy_params?.ma_max_distance_pct ?? 0) : 0}" style="width:70px;"> <small>Try 0.15% with MA direction and Price pullback on, and MA acceleration off. 0 uses the original below/above MA rule.</small></label>
              <button id="crypto_btnMaAccelReplay" type="button" style="border:1px solid #0284c7;background:#0284c7;color:#fff;border-radius:4px;padding:4px 10px;font-size:11px;font-weight:700;cursor:pointer;">Rerun MA Accel</button>
            </div>
          </div>
          <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;">
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">1st Derivative (Velocity dMA/dt)</small>
              <strong id="crypto_valMaVelocity" style="font-size:15px;color:#0f172a;">Awaiting replay</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">2nd Derivative (Curvature d²MA/dt²)</small>
              <strong id="crypto_valMaAcceleration" style="font-size:15px;color:#0284c7;">Awaiting replay</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">Current Moving Average (MA)</small>
              <strong id="crypto_valMaCurrentLevel" style="font-size:15px;color:#16a34a;">Awaiting replay</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">Price Pullback vs MA Gap (Δ)</small>
              <strong id="crypto_valMaPriceGap" style="font-size:15px;color:#7c3aed;">Awaiting replay</strong>
            </div>
          </div>
        `;
      }
      if (mode === "golden_death_cross") {
        const selectedFastPeriod = this.botState?.strategy_mode === mode ? Number(this.botState.fast_ma_period ?? 7) : 7;
        const selectedSlowPeriod = this.botState?.strategy_mode === mode ? Number(this.botState.slow_ma_period ?? 24) : 24;
        return `
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;border-bottom:1.5px solid #e2e8f0;padding-bottom:12px;margin-bottom:14px;">
            <div>
              <div style="display:flex;align-items:center;gap:8px;">
                <span style="font-size:18px;">⚔️</span>
                <strong style="font-size:14px;color:#0f172a;text-transform:uppercase;letter-spacing:0.5px;">Dual Moving Average Crossover Engine</strong>
                <span id="crypto_valCrossStateBadge" style="background:#ecfdf5;color:#065f46;font-size:10px;font-weight:800;padding:2px 8px;border-radius:999px;border:1px solid #a7f3d0;">GOLDEN / DEATH CROSS</span>
              </div>
              <p style="margin:4px 0 0;color:#64748b;font-size:11.5px;">Crossover Trigger: Fast MA crosses above Slow MA (Golden Cross) for Long; Fast MA crosses below Slow MA (Death Cross) for Short. Opposite cross closes position.</p>
            </div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <span style="font-size:11px;font-weight:700;color:#475569;">Fast MA:</span>
              <select id="crypto_inpCrossFastPeriod" aria-label="Fast MA chart period" style="width:118px;height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 6px;font-size:11px;font-weight:700;">${chartMaPeriodOptions(selectedFastPeriod, [7, 24])}</select>
              <span style="font-size:11px;font-weight:700;color:#475569;">Slow MA:</span>
              <select id="crypto_inpCrossSlowPeriod" aria-label="Slow MA chart period" style="width:118px;height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 6px;font-size:11px;font-weight:700;">${chartMaPeriodOptions(selectedSlowPeriod, [24, 60])}</select>
              <span style="font-size:11px;font-weight:700;color:#475569;">Min Spread (bps):</span>
              <input id="crypto_inpCrossMinSpreadBps" type="number" step="0.1" value="0.0" min="0" style="width:60px;height:26px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 6px;font-size:11px;font-weight:700;">
              <button id="crypto_btnCrossReplay" type="button" style="border:1px solid #0284c7;background:#0284c7;color:#fff;border-radius:4px;padding:4px 10px;font-size:11px;font-weight:700;cursor:pointer;">Rerun Cross</button>
            </div>
          </div>
          <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;">
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">Fast Moving Average</small>
              <strong id="crypto_valCrossFastMa" style="font-size:15px;color:#0284c7;">Awaiting replay</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">Slow Moving Average</small>
              <strong id="crypto_valCrossSlowMa" style="font-size:15px;color:#7c3aed;">Awaiting replay</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">MA Gap Spread</small>
              <strong id="crypto_valCrossSpread" style="font-size:15px;color:#0f172a;">Awaiting replay</strong>
            </div>
            <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;">
              <small style="color:#64748b;font-weight:700;font-size:10px;display:block;text-transform:uppercase;">Crossover Signal Regime</small>
              <strong id="crypto_valCrossRegime" style="font-size:15px;color:#16a34a;">Awaiting replay</strong>
            </div>
          </div>
        `;
      }
      if (["macd_zero_cross", "macd_hist_turn"].includes(mode)) {
        const isTurn = mode === "macd_hist_turn";
        const inheritedPeriods = isTurn ? Object.fromEntries(["macd_fast_period", "macd_slow_period", "macd_signal_period"].map(key => [key, this.botState?.strategy_params?.[key] ?? this.botState?.[key] ?? ({macd_fast_period:12,macd_slow_period:26,macd_signal_period:9}[key])])) : {};
        const inheritedStreak = Object.fromEntries(["use_macd_signal_streak", "macd_streak_use_timing", "macd_streak_lookback", "macd_streak_min_samples", "macd_streak_min_percentile", "macd_streak_min_reversal_prob_pct", "macd_streak_require_turn"].map(key => [key, this.botState?.strategy_params?.[key] ?? this.botState?.[key]]));
        const live = { ...inheritedPeriods, ...inheritedStreak, ...(this.botState?.strategy_mode === mode ? { ...this.botState, ...(this.botState?.strategy_params || {}) } : {}),
          ...(this.botState?.strategy_drafts?.[mode] || {}) };
        const checked = (key) => (live[key] ?? (key !== "use_macd_signal_zone")) ? "checked" : "";
        const row = "display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:9px 10px;border:1px solid #e2e8f0;border-radius:6px;background:#f8fafc;font-size:12px;color:#334155;";
        const toggle = "appearance:auto;display:inline-block;width:16px;height:16px;min-width:16px;margin:0;flex:none;";
        return `
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;border-bottom:1.5px solid #e2e8f0;padding-bottom:12px;margin-bottom:14px;">
            <div><strong style="font-size:14px;color:#0f172a;text-transform:uppercase;">${isTurn ? "↪️ MACD Histogram Momentum Turn" : "↕️ MACD Histogram Zero Cross"}</strong>
              <p style="margin:4px 0 0;color:#64748b;font-size:11.5px;">${isTurn ? "Completed candles only. ΔH = H − previous H. Long: previous ΔH ≤ 0, current ΔH &gt; 0 and H &lt; 0. Short: previous ΔH ≥ 0, current ΔH &lt; 0 and H &gt; 0. Signal-line sign is optional (default OFF)." : "Completed candles only. Long: histogram crosses −→+. Short: histogram crosses +→−. Optional signal-line filter is OFF by default."} The hourly entry filter applies independently.</p>
              <p style="margin:4px 0 0;color:#64748b;font-size:11.5px;">Adjust Fast / Slow / Signal periods here: the server saves the shared replay draft and every browser loads it. Live trading changes only when you deploy this strategy.</p></div>
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:11px;font-weight:700;color:#475569;">
              <label>Fast <input id="crypto_macdFastPeriod" type="number" min="2" max="100" step="1" value="${Number(live.macd_fast_period ?? 12)}" style="width:52px"></label>
              <label>Slow <input id="crypto_macdSlowPeriod" type="number" min="3" max="200" step="1" value="${Number(live.macd_slow_period ?? 26)}" style="width:52px"></label>
              <label>Signal <input id="crypto_macdSignalPeriod" type="number" min="2" max="100" step="1" value="${Number(live.macd_signal_period ?? 9)}" style="width:52px"></label>
              <button id="crypto_btnMacdReplay" type="button" style="border:1px solid #7c3aed;background:#7c3aed;color:#fff;border-radius:4px;padding:4px 10px;font-size:11px;font-weight:700;cursor:pointer;">Rerun MACD</button>
            </div>
          </div>
          <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;">
            <div data-terminal-rule-group="entry" style="display:grid;gap:8px;"><strong style="font-size:12px;">Strategy entry pattern</strong>
              ${isTurn ? `<div style="${row}"><input id="crypto_macdTurnUseTurn" aria-label="Enable histogram delta turn entry" type="checkbox" style="${toggle}" ${checked("use_macd_hist_turn")}><span>ΔH zero turn: ≤0→positive long; ≥0→negative short</span><span id="crypto_macdStatusDeltaTurn" class="condBadge neutral">WAITING</span></div>
              <div style="${row}"><input id="crypto_macdTurnUseZone" aria-label="Enable histogram sign zone for entry" type="checkbox" style="${toggle}" ${checked("use_macd_hist_zone")}><span>Histogram zone: H &lt; 0 long; H &gt; 0 short</span><span id="crypto_macdStatusHistogramZone" class="condBadge neutral">WAITING</span></div>
              <div style="${row}"><input id="crypto_macdTurnUseSignalSlope5m" aria-label="Enable completed 5 minute MACD signal slope entry filter" type="checkbox" style="${toggle}" ${checked("use_macd_signal_slope_5m")}><span>Completed 5m MACD signal: rising long; falling short</span><span id="crypto_macdStatusSignalSlope5m" class="condBadge neutral">WAITING</span></div>` : `<div style="${row}"><input id="crypto_macdZeroUseCross" type="checkbox" style="${toggle}" ${checked("use_macd_zero_cross")}><span>Histogram zero cross: −→+ long; +→− short</span><span id="crypto_macdStatusZeroCross" class="condBadge neutral">WAITING</span></div>`}
              <div style="${row}"><input id="crypto_macdZeroUseSignalZone" type="checkbox" style="${toggle}" ${checked("use_macd_signal_zone")}><span>Optional signal-line filter: &lt; 0 long; &gt; 0 short (default OFF)</span><span id="crypto_macdStatusSignalZone" class="condBadge neutral">WAITING</span></div>
              ${window.TerminalCommon?.macdSignalStreakControls?.("crypto_", live, row, toggle) || ""}
            </div>
            <div data-terminal-rule-group="exit" style="display:grid;gap:8px;"><strong style="font-size:12px;">${isTurn ? "Opposite ΔH turn + histogram zone" : "Opposite histogram cross"} · one LIFO tranche</strong>
              <div style="${row}"><input id="crypto_macdZeroUseExitCross" type="checkbox" style="${toggle}" ${checked("use_macd_hist_exit")}><span>${isTurn ? "Exit ΔH turn: ≥0→negative for long; ≤0→positive for short" : "Exit long: histogram +→− · Exit short: −→+ (signal-line zone ignored)"}</span><span id="crypto_macdStatusExitCross" class="condBadge neutral">N/A</span></div>
              ${isTurn ? `<div style="${row}"><input id="crypto_macdTurnUseExitZone" type="checkbox" style="${toggle}" ${checked("use_macd_hist_exit_zone")}><span>Exit histogram zone: H &gt; 0 for long; H &lt; 0 for short</span><span id="crypto_macdStatusExitZone" class="condBadge neutral">N/A</span></div>` : ""}
            </div>
          </div>
          <small id="crypto_macdStatusSource" style="display:block;margin-top:10px;color:#64748b;">PAPER · Awaiting completed-candle replay</small>
        `;
      }
      if (["macd_reversal", "macd_strength_scaleout"].includes(mode)) {
        const chartInterval = this.interval || "5m";
        const inheritedStreak = Object.fromEntries(["use_macd_signal_streak", "macd_streak_use_timing", "macd_streak_lookback", "macd_streak_min_samples", "macd_streak_min_percentile", "macd_streak_min_reversal_prob_pct", "macd_streak_require_turn"].map(key => [key, this.botState?.strategy_params?.[key] ?? this.botState?.[key]]));
        const live = { ...inheritedStreak, ...(this.botState?.strategy_mode === mode ? { ...this.botState, ...(this.botState?.strategy_params || {}) } : {}),
          ...(this.botState?.strategy_drafts?.[mode] || {}) };
        const checked = (key) => live[key] !== false ? "checked" : "";
        const macroMode = ["ma_slope", "macd_hist_accel", "hybrid"].includes(live.macro_regime_mode)
          ? live.macro_regime_mode : "ma_slope";
        const row = "display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:7px 9px;border:1px solid #e2e8f0;border-radius:6px;background:#f8fafc;font-size:12px;color:#334155;";
        const toggle = "appearance:auto;display:inline-block;width:16px;height:16px;min-width:16px;margin:0;flex:none;";
        return `
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;border-bottom:1.5px solid #e2e8f0;padding-bottom:12px;margin-bottom:14px;">
            <div><strong style="font-size:14px;color:#0f172a;text-transform:uppercase;">〽️ MACD Histogram Reversal</strong>
              <p style="margin:4px 0 0;color:#64748b;font-size:11.5px;">Completed bars only. Negative trough = long; positive peak = short. The wider-trend switch is a real directional entry gate.</p></div>
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:11px;font-weight:700;color:#475569;">
              <label>Fast <input id="crypto_macdFastPeriod" type="number" min="2" max="100" step="1" value="${Number(live.macd_fast_period ?? 12)}" style="width:52px"></label>
              <label>Slow <input id="crypto_macdSlowPeriod" type="number" min="3" max="200" step="1" value="${Number(live.macd_slow_period ?? 26)}" style="width:52px"></label>
              <label>Signal <input id="crypto_macdSignalPeriod" type="number" min="2" max="100" step="1" value="${Number(live.macd_signal_period ?? 9)}" style="width:52px"></label>
              <button id="crypto_btnMacdReplay" type="button" style="border:1px solid #7c3aed;background:#7c3aed;color:#fff;border-radius:4px;padding:4px 10px;font-size:11px;font-weight:700;cursor:pointer;">Rerun MACD</button>
            </div>
          </div>
          <div data-terminal-rule-group="entry" style="margin:0 0 12px;padding:10px;border:1px solid #c4b5fd;border-radius:7px;background:#f5f3ff;font-size:11px;font-weight:700;color:#4c1d95;">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px;"><span style="background:#7c3aed;color:#fff;border-radius:999px;padding:2px 7px;font-size:9px;">NEW</span><strong>Wider trend filters</strong><span style="font-weight:500;color:#6d28d9;">Every checked filter must agree.</span></div>
            <input id="crypto_macroRegimeMode" type="hidden" value="${macroMode}">
            <fieldset aria-label="Completed-candle wider trend filters" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:8px;margin:0;padding:0;border:0;min-width:0;">
              <div id="crypto_macroMaGroup" style="display:grid;gap:8px;align-content:start;padding:9px;border:1px solid #c4b5fd;border-radius:7px;background:#fff;min-width:0;">
                <label style="display:flex;flex-direction:row !important;align-items:center;gap:6px;"><input id="crypto_macroUseMa" type="checkbox" style="width:16px;height:16px;min-width:16px;margin:0;accent-color:#7c3aed;" ${macroMode !== "macd_hist_accel" ? "checked" : ""}> <strong>Chart MA slope</strong></label>
                <label id="crypto_lblMacroMaPeriod" style="display:flex;flex-direction:row !important;align-items:center;gap:6px;flex-wrap:wrap;">Period
                  <select id="crypto_macroMaPeriodSlider" aria-label="Chart regime SMA period" style="width:150px;">${chartMaPeriodOptions(Number(live.macro_ma_period ?? 60))}</select>
                </label>
              </div>
              <div id="crypto_macroMacdGroup" style="display:grid;gap:8px;align-content:start;padding:9px;border:1px solid #c4b5fd;border-radius:7px;background:#fff;min-width:0;">
                <label style="display:flex;flex-direction:row !important;align-items:center;gap:6px;"><input id="crypto_macroUseMacd" type="checkbox" style="width:16px;height:16px;min-width:16px;margin:0;accent-color:#7c3aed;" ${macroMode !== "ma_slope" ? "checked" : ""}> <strong>Chart MACD-H zone + slope</strong></label>
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <label>Fast <input id="crypto_macroMacdFastPeriod" aria-label="Chart regime MACD fast period" type="number" min="2" max="100" step="1" value="${Number(live.macro_macd_fast_period ?? 12)}" style="width:48px;"></label>
                  <label>Slow <input id="crypto_macroMacdSlowPeriod" aria-label="Chart regime MACD slow period" type="number" min="3" max="200" step="1" value="${Number(live.macro_macd_slow_period ?? 26)}" style="width:48px;"></label>
                  <label>Signal <input id="crypto_macroMacdSignalPeriod" aria-label="Chart regime MACD signal period" type="number" min="2" max="100" step="1" value="${Number(live.macro_macd_signal_period ?? 9)}" style="width:48px;"></label>
                </div>
                <input id="crypto_macroMacdConfirmBars" type="hidden" value="${Number(live.macro_macd_confirm_bars ?? 1)}">
              </div>
            </fieldset>
            <span id="crypto_macroRegimeReadout" style="display:block;margin-top:8px;">Completed ${chartInterval} · MACD-H(${Number(live.macro_macd_fast_period ?? 12)}, ${Number(live.macro_macd_slow_period ?? 26)}, ${Number(live.macro_macd_signal_period ?? 9)}) · H &lt; 0 and rising = long · H &gt; 0 and falling = short</span>
          </div>
          <div data-terminal-rule-group="entry" style="display:grid;gap:8px;margin-bottom:12px;">
            ${window.TerminalCommon?.macdSignalStreakControls?.("crypto_", live, row, toggle) || ""}
          </div>
          <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;">
            <div data-terminal-rule-group="entry" style="display:grid;gap:8px;"><strong style="font-size:12px;">Directional entry · negative set for long</strong>
              <div style="${row}"><input id="crypto_macdUseEntrySignalNegative" type="checkbox" style="${toggle}" ${checked("use_macd_signal_negative")}><span>Long entry / short exit: Signal &lt; 0</span><span id="crypto_macdStatusEntrySignal" class="condBadge neutral">WAITING</span></div>
              <div style="${row}"><input id="crypto_macdUseEntryHistogramNegative" type="checkbox" style="${toggle}" ${checked("use_macd_hist_negative")}><span>Long entry / short exit: Histogram &lt; 0</span><span id="crypto_macdStatusEntryHistogram" class="condBadge neutral">WAITING</span></div>
              <div style="${row}"><input id="crypto_macdUseEntryReversal" type="checkbox" style="${toggle}" ${checked("use_macd_hist_reversal")}><span>Long entry / short exit: trough turns up</span><span id="crypto_macdStatusEntryReversal" class="condBadge neutral">WAITING</span></div>
              <div style="${row}"><span id="crypto_macdMacroConditionLabel">Entry direction agrees with completed ${chartInterval} MACD-H regime</span><span id="crypto_macdStatusMacro" class="condBadge neutral">WAITING</span></div>
              ${mode === "macd_strength_scaleout" ? `<div style="${row}"><input id="crypto_macdUseStrength" type="checkbox" style="${toggle}" ${checked("use_macd_strength")}><span>Rebound ≥ <input id="crypto_macdStrengthPct" type="number" min="0" max="1000" step="1" value="${Number(live.macd_strength_min_pct ?? 30)}" style="width:58px">%</span><span id="crypto_macdStatusEntryStrength" class="condBadge neutral">WAITING</span></div>` : ""}
            </div>
            <div data-terminal-rule-group="entry" style="display:grid;gap:8px;"><strong style="font-size:12px;">Directional entry · positive set for short</strong>
              <div style="${row}"><input id="crypto_macdUseExitSignalPositive" type="checkbox" style="${toggle}" ${checked("use_macd_signal_positive")}><span>Short entry / long exit: Signal &gt; 0</span><span id="crypto_macdStatusExitSignal" class="condBadge neutral">WAITING</span></div>
              <div style="${row}"><input id="crypto_macdUseExitHistogramPositive" type="checkbox" style="${toggle}" ${checked("use_macd_hist_positive")}><span>Short entry / long exit: Histogram &gt; 0</span><span id="crypto_macdStatusExitHistogram" class="condBadge neutral">WAITING</span></div>
              <div style="${row}"><input id="crypto_macdUseExitReversal" type="checkbox" style="${toggle}" ${checked("use_macd_hist_reversal_exit")}><span>Short entry / long exit: peak turns down</span><span id="crypto_macdStatusExitReversal" class="condBadge neutral">WAITING</span></div>
              ${mode === "macd_strength_scaleout" ? `<div data-terminal-rule-group="exit" style="${row}"><input id="crypto_macdUseTwoStageExit" type="checkbox" style="${toggle}" ${checked("use_macd_two_stage_exit")}><span>Two-stage: first peak closes <input id="crypto_macdFirstExitPct" type="number" min="1" max="99" step="1" value="${Number(live.macd_first_exit_pct ?? 50)}" style="width:58px">%; second closes remainder</span></div>` : ""}
            </div>
          </div>
          <small data-terminal-rule-group="exit" style="color:#64748b;">Opposite directional pattern exits use the same pattern switches shown under Entry conditions. These shared switches also control opposite entries; hourly and wider-trend entry gates do not block exits.</small>
          <small id="crypto_macdStatusSource" style="display:block;margin-top:10px;color:#64748b;">PAPER · Awaiting completed-candle replay</small>
        `;
      }
      return `
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;border-bottom:1.5px solid #e2e8f0;padding-bottom:12px;margin-bottom:14px;">
          <div>
            <div style="display:flex;align-items:center;gap:8px;">
              <span style="font-size:18px;">🛠️</span>
              <strong style="font-size:14px;color:#0f172a;text-transform:uppercase;letter-spacing:0.5px;">Custom Condition Composer & Sandbox Matrix</strong>
              <span style="background:#f1f5f9;color:#334155;font-size:10px;font-weight:800;padding:2px 8px;border-radius:999px;border:1px solid #cbd5e1;">SANDBOX BUILDER</span>
            </div>
            <p style="margin:4px 0 0;color:#64748b;font-size:11.5px;">Freely combine mathematical triggers, adjust parameters, and save custom rule profiles to local storage.</p>
          </div>
          <div style="display:flex;align-items:center;gap:8px;">
            <button id="crypto_btnCustomSave" type="button" style="border:1px solid #16a34a;background:#16a34a;color:#fff;border-radius:4px;padding:5px 12px;font-size:11px;font-weight:700;cursor:pointer;">💾 Save My Preset</button>
            <button id="crypto_btnCustomReset" type="button" style="border:1px solid #cbd5e1;background:#fff;color:#475569;border-radius:4px;padding:5px 10px;font-size:11px;font-weight:700;cursor:pointer;">↺ Reset</button>
          </div>
        </div>
        <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:12px 14px;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;">
          <div>
            <label style="display:block;font-size:11px;font-weight:700;color:#334155;margin-bottom:4px;">Custom Entry Z-Score (σ):</label>
            <input id="crypto_inpCustomEntryZ" type="number" step="0.1" value="1.5" style="width:100%;height:28px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 8px;font-size:12px;font-weight:700;">
          </div>
          <div>
            <label style="display:block;font-size:11px;font-weight:700;color:#334155;margin-bottom:4px;">Custom Exit Z-Score (σ):</label>
            <input id="crypto_inpCustomExitZ" type="number" step="0.05" value="0.25" style="width:100%;height:28px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 8px;font-size:12px;font-weight:700;">
          </div>
          <div>
            <label style="display:block;font-size:11px;font-weight:700;color:#334155;margin-bottom:4px;">Min Dwell Candles (Hold):</label>
            <input id="crypto_inpCustomDwell" type="number" step="1" value="4" style="width:100%;height:28px;border:1px solid #cbd5e1;border-radius:4px;padding:2px 8px;font-size:12px;font-weight:700;">
          </div>
        </div>
      `;
    },

    bindParadigmDetailEvents(mode) {
      if (mode === "ma_proximity") TerminalCommon.bindMaPivotControls("crypto_");
      const detailSec = $("crypto_paradigmDetailSection");
      if (mode === "golden_death_cross") {
        const fast = $("crypto_inpCrossFastPeriod");
        const slow = $("crypto_inpCrossSlowPeriod");
        const keepOrdered = (changed) => {
          if (!fast || !slow || Number(fast.value) < Number(slow.value)) return;
          if (changed === fast) slow.value = "60";
          else fast.value = "7";
        };
        fast?.addEventListener("change", () => keepOrdered(fast));
        slow?.addEventListener("change", () => keepOrdered(slow));
      }
      if (detailSec && typeof detailSec.querySelectorAll === "function") {
        detailSec.querySelectorAll("input, select").forEach((input) => {
          if (typeof input.addEventListener === "function") {
            input.addEventListener("input", () => {
              input._userModified = true;
              if (["crypto_macdFastPeriod", "crypto_macdSlowPeriod", "crypto_macdSignalPeriod"].includes(input.id)) {
                clearTimeout(this.macdDraftSaveTimer);
                this.macdDraftSaveTimer = setTimeout(() => this.saveMacdDraft(mode), 250);
              }
              this.updateRulesMatchStatus();
              if (["macd_reversal", "macd_zero_cross", "macd_strength_scaleout", "macd_hist_turn"].includes(mode)) this.updateMaAndDiffs(this.bars);
            });
            if (!["crypto_macdTurnUseTurn", "crypto_macdTurnUseZone", "crypto_macdTurnUseExitZone", "crypto_macdZeroUseCross", "crypto_macdZeroUseSignalZone", "crypto_macdZeroUseExitCross"].includes(input.id))
              input.addEventListener("change", () => this.runBacktest());
          }
        });
      }
      if (mode === "ou_quant") {
        const rangeEntry = $("crypto_rangeOuEntryZ");
        const inpEntry = $("crypto_inpOuEntryZ");
        const badgeEntry = $("crypto_valOuEntryZBadge");
        const rangeExit = $("crypto_rangeOuExitZ");
        const inpExit = $("crypto_inpOuExitZ");
        const badgeExit = $("crypto_valOuExitZBadge");

        const syncEntry = (val, fromSlider = false) => {
          const num = Number(val);
          if (!Number.isFinite(num)) return;
          const formatted = num.toFixed(2);
          if (fromSlider && inpEntry) {
            inpEntry.value = formatted;
            inpEntry._userModified = true;
          } else if (!fromSlider && rangeEntry) {
            rangeEntry.value = formatted;
          }
          if (badgeEntry) badgeEntry.textContent = `≥ ${formatted}σ`;
          this.updateRulesMatchStatus();
        };

        const syncExit = (val, fromSlider = false) => {
          const num = Number(val);
          if (!Number.isFinite(num)) return;
          const formatted = num.toFixed(2);
          if (fromSlider && inpExit) {
            inpExit.value = formatted;
            inpExit._userModified = true;
          } else if (!fromSlider && rangeExit) {
            rangeExit.value = formatted;
          }
          if (badgeExit) badgeExit.textContent = `≤ ${formatted}σ`;
          this.updateRulesMatchStatus();
        };

        if (rangeEntry && typeof rangeEntry.addEventListener === "function") {
          rangeEntry.addEventListener("input", (e) => syncEntry(e.target.value, true));
          rangeEntry.addEventListener("change", () => this.runBacktest());
        }
        if (inpEntry && typeof inpEntry.addEventListener === "function") {
          inpEntry.addEventListener("input", (e) => syncEntry(e.target.value, false));
        }
        if (rangeExit && typeof rangeExit.addEventListener === "function") {
          rangeExit.addEventListener("input", (e) => syncExit(e.target.value, true));
          rangeExit.addEventListener("change", () => this.runBacktest());
        }
        if (inpExit && typeof inpExit.addEventListener === "function") {
          inpExit.addEventListener("input", (e) => syncExit(e.target.value, false));
        }

        const btnReplay = $("crypto_btnOuReplay");
        if (btnReplay && typeof btnReplay.addEventListener === "function") {
          btnReplay.addEventListener("click", () => this.runBacktest());
        }
      } else if (mode === "ma_stack") {
        $("crypto_btnMaReplay")?.addEventListener("click", () => this.runBacktest());
        ["crypto_maUseDiffHook", "crypto_maUseDiffExit"].forEach((id) => {
          const input = $(id);
          input?.addEventListener("change", () => {
            input.dataset.unsaved = "true";
            this.updateDeployButtonState();
            this.updateRulesMatchStatus();
            this.runBacktest();
          });
        });
        $("crypto_inpMaMinDiffBars")?.addEventListener("change", () => {
          this.updateDeployButtonState();
          this.updateRulesMatchStatus();
          this.runBacktest();
        });
      } else if (mode === "multi_factor") {
        $("crypto_btnFactorReplay")?.addEventListener("click", () => this.runBacktest());
      } else if (mode === "trend_pullback") {
        $("crypto_btnTrendReplay")?.addEventListener("click", () => this.runBacktest());
      } else if (["ma_acceleration", "ma_proximity"].includes(mode)) {
        $("crypto_btnMaAccelReplay")?.addEventListener("click", () => this.runBacktest());
      } else if (mode === "golden_death_cross") {
        $("crypto_btnCrossReplay")?.addEventListener("click", () => this.runBacktest());
      } else if (["macd_zero_cross", "macd_hist_turn"].includes(mode)) {
        $("crypto_btnMacdReplay")?.addEventListener("click", () => this.runBacktest());
        ["crypto_macdTurnUseTurn", "crypto_macdTurnUseZone", "crypto_macdTurnUseExitZone", "crypto_macdZeroUseCross", "crypto_macdZeroUseSignalZone", "crypto_macdZeroUseExitCross"].forEach((id) => {
          const input = $(id);
          input?.addEventListener("change", () => {
            input.dataset.unsaved = "true";
            this.updateDeployButtonState();
            this.updateRulesMatchStatus();
            this.runBacktest();
          });
        });
      } else if (["macd_reversal", "macd_strength_scaleout"].includes(mode)) {
        $("crypto_btnMacdReplay")?.addEventListener("click", () => this.runBacktest());
        ["crypto_macroUseMa", "crypto_macroUseMacd"].forEach((id) => {
          const checkbox = $(id);
          checkbox?.addEventListener("change", () => {
            const ma = $("crypto_macroUseMa");
            const macd = $("crypto_macroUseMacd");
            const modeInput = $("crypto_macroRegimeMode");
            if (!ma || !macd || !modeInput) return;
            if (!ma.checked && !macd.checked) checkbox.checked = true;
            modeInput.value = ma.checked && macd.checked ? "hybrid" : macd.checked ? "macd_hist_accel" : "ma_slope";
            modeInput.dispatchEvent(new Event("change", { bubbles: true }));
          });
        });
        const slider = $("crypto_macroMaPeriodSlider");
        slider?.addEventListener("change", () => {
          const topInput = $("crypto_macroMaPeriod");
          setMaPeriodSelectValue(topInput, slider.value);
        });
        ["crypto_macroRegimeMode", "crypto_macroMaPeriodSlider",
         "crypto_macroMacdFastPeriod",
         "crypto_macroMacdSlowPeriod", "crypto_macroMacdSignalPeriod",
         "crypto_macroMacdConfirmBars"].forEach((id) => {
          const control = $(id);
          control?.addEventListener("change", () => {
            control.dataset.unsaved = "true";
            this.updateDeployButtonState?.();
            this.updateRulesMatchStatus();
            this.runBacktest();
          });
        });
      } else if (mode === "custom") {
        $("crypto_btnCustomSave")?.addEventListener("click", () => {
          const ez = $("crypto_inpCustomEntryZ")?.value || "1.5";
          const xz = $("crypto_inpCustomExitZ")?.value || "0.25";
          const dw = $("crypto_inpCustomDwell")?.value || "4";
          safeStorage.setItem("skhynix_custom_rule_preset", JSON.stringify({ entry_z: ez, exit_z: xz, dwell: dw }));
          alert("Custom strategy preset saved to local storage!");
          this.runBacktest();
        });
        $("crypto_btnCustomReset")?.addEventListener("click", () => {
          if ($("crypto_inpCustomEntryZ")) $("crypto_inpCustomEntryZ").value = "1.5";
          if ($("crypto_inpCustomExitZ")) $("crypto_inpCustomExitZ").value = "0.25";
          if ($("crypto_inpCustomDwell")) $("crypto_inpCustomDwell").value = "4";
          this.runBacktest();
        });
      }
    },

    renderGridLadderSection() {
      const criteriaGrid = $("tabContentCrypto")?.querySelector(".shortTermCriteriaGrid");
      if (!criteriaGrid) return;
      let section = $("crypto_gridMatrixSection");
      if (!section) {
        section = document.createElement("div");
        section.id = "crypto_gridMatrixSection";
        section.style.cssText = "margin-top:14px;background:#ffffff;border:1.5px solid #cbd5e1;border-radius:10px;padding:16px;box-shadow:0 1px 3px rgba(0,0,0,0.05);";
        section.innerHTML = this.gridMatrixTemplate();
        const rulesPanel = $("cryptoLiveRulesPanel");
        if (rulesPanel) {
          criteriaGrid.parentNode.insertBefore(section, rulesPanel);
        } else {
          criteriaGrid.parentNode.insertBefore(section, criteriaGrid.nextSibling);
        }
        this.bindGridMatrixEvents();
      }
      this.updateGridLadderData();
    },

    renderLiveRulesPanel() {
      const criteriaGrid = $("tabContentCrypto")?.querySelector(".shortTermCriteriaGrid");
      if (!criteriaGrid || $("cryptoLiveRulesPanel")) return;
      const panel = document.createElement("section");
      panel.id = "cryptoLiveRulesPanel";
      panel.style.cssText = "margin:14px 0 10px;padding:14px 16px;border:2px solid #059669;border-radius:10px;background:#ecfdf5;color:#064e3b;box-shadow:0 1px 3px rgba(0,0,0,0.05);";
      panel.innerHTML = `
        <h3 style="margin:0 0 10px;font-size:14px;">Execution safeguards &amp; live deployment</h3>
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px;border-bottom:1px solid rgba(5,150,105,0.2);padding-bottom:8px;">
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
            <strong style="font-size:13px;letter-spacing:.35px">REAL BINANCE FUTURES BOT</strong>
            <span id="crypto_liveBotEnginePill" style="font-size:10px;font-weight:800;padding:3px 8px;border-radius:6px;background:#059669;color:#fff;">LIVE: DYNAMIC GRID</span>
          </div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <button id="crypto_btnDeployLiveStrategy" type="button" class="terminal-action-control" style="display:inline-flex;align-items:center;gap:5px;height:28px;padding:0 12px;background:#0284c7;color:#fff;border:none;border-radius:6px;font-size:11px;font-weight:800;cursor:pointer;">
              <span>⚡</span> <span id="crypto_btnDeployLiveStrategyLabel">Deploy Current Strategy to Live Bot</span>
            </button>
            <span id="cryptoLiveRulesState" style="font-size:10px;font-weight:900;padding:3px 8px;border-radius:999px;background:#f1f5f9;color:#475569">LOADING</span>
            <button id="crypto_btnReconcileBot" type="button" class="terminal-action-control" style="display:none;height:28px;padding:0 10px;border:1px solid #b45309;border-radius:6px;background:#fff7ed;color:#92400e;font-size:11px;font-weight:800;cursor:pointer">Reconcile exchange order</button>
          </div>
        </div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:9px;font-size:11px;line-height:1.4">
          <div>
            <b>Active Live Engine</b><br>
            <span id="cryptoLiveEngine">Dynamic Grid</span>
            <div id="cryptoLiveEngineDesc" style="font-size:10px;color:#047857;margin-top:2px;">Price harvesting mean-reversion</div>
          </div>
          <div>
            <b>Execution Data & Interval</b><br>
            <span id="cryptoLiveInterval">Completed 5m candles</span> · 24-bar window
          </div>
          <div id="cryptoLiveGridEntryRule">
            <b>Entry Trigger</b><br>
            |Z| ≥ <input id="crypto_inputLiveGridEntryZ" type="number" min="0.1" max="10" step="0.1" value="1.5" aria-label="Live Grid entry Z threshold" style="width:65px;font-weight:800">
            <span id="crypto_liveEntryVerdict" class="condBadge neutral">UNAVAILABLE</span>
            <div id="cryptoLiveEntryDetail" style="font-size:10px;color:#047857;margin-top:2px;">Z high: short selected contract<br>Z low: long selected contract</div>
          </div>
          <div id="cryptoLiveGridExitRule">
            <b>Exit Target</b><br>
            |Z| ≤ <input id="crypto_inputLiveGridExitZ" type="number" min="0" max="5" step="0.05" value="0.25" aria-label="Live Grid exit Z threshold" style="width:65px;font-weight:800"> · no separate PnL gate
            <span id="crypto_liveExitVerdict" class="condBadge neutral">UNAVAILABLE</span>
            <div id="cryptoLiveExitDetail" style="font-size:10px;color:#047857;margin-top:2px;">Reduce one bot-owned tranche per closed-bar convergence signal</div>
          </div>
          <div>
            <b>Size / dynamic capacity</b><br>
            Single-leg target $<span id="cryptoLiveNotional">50</span> · gross ≈ $<span id="cryptoLivePairGross">—</span><br>
            <span id="cryptoLiveMaxTranches">—</span> bot-owned tranches · max <select id="crypto_inputLiveMaxTranches" aria-label="Maximum live entry count" style="width:95px;font-weight:800">${Array.from({length:100}, (_, i) => `<option value="${i + 1}"${i === 4 ? " selected" : ""}>${i + 1}</option>`).join("")}<option value="unlimited">Unlimited</option></select> · selected contract ≤1x Futures equity
          </div>
          <div>
            <b>Next-entry risk estimate</b><br>
            <span id="crypto_LiveRiskBudget">Awaiting account equity and order size</span>
          </div>
          <div>
            <b>Execution guards</b><br>
            Book spread ≤ <input id="crypto_inputLiveMaxSpread" type="number" min="1" max="100" step="1" value="45" aria-label="Maximum executable book spread in basis points" style="width:55px;font-weight:800"> bps
            <div class="terminal-action-control" style="display:flex;align-items:center;gap:7px;margin-top:5px">
              <input id="crypto_inputLiveTradeRate" type="range" min="0.2" max="10" step="0.2" value="0.2" aria-label="Maximum single-leg orders per minute" style="width:118px;height:28px;margin:0;cursor:pointer;accent-color:#0284c7">
              <output id="cryptoLiveTradeRateValue" for="crypto_inputLiveTradeRate" style="min-width:48px;font-weight:900;color:#0369a1">0.2/min</output>
              <button id="crypto_btnSaveLiveCooldown" type="button" style="height:28px;padding:0 8px;border:0;border-radius:5px;background:#0284c7;color:#fff;font-size:10px;font-weight:800;cursor:pointer">Save</button>
            </div>
            <small id="cryptoLiveCooldown" style="display:block;margin-top:3px;color:#64748b">Current: 0.2 single-leg orders/min · 300s minimum · unlock required</small>
          </div>
          <div>
            <b>Current evaluation</b><br>
            <span id="cryptoLiveEvaluation">Awaiting completed bar</span>
          </div>
        </div>
        <div id="cryptoLiveConditions" style="display:grid;gap:6px;margin-top:10px;"></div>
        <div style="margin-top:10px;padding:8px 10px;border-radius:6px;background:#f0fdf4;color:#166534;font-size:11px;font-weight:800;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;">
          <span>All testable quantitative strategies can be deployed to live execution. Manual live orders require separate confirmation.</span>
          <span style="font-size:10px;font-weight:700;color:#15803d;">Causal completed-candle &amp; executable-quote validation enforced.</span>
        </div>
      `;
      const detailSec = $("crypto_paradigmDetailSection");
      const ladderSec = $("crypto_gridMatrixSection");
      if (detailSec) {
        detailSec.parentNode.insertBefore(panel, detailSec.nextSibling);
      } else if (ladderSec) {
        ladderSec.parentNode.insertBefore(panel, ladderSec.nextSibling);
      } else {
        criteriaGrid.parentNode.appendChild(panel);
      }

      const deployBtn = $("crypto_btnDeployLiveStrategy");
      if (deployBtn && !deployBtn._boundClick) {
        deployBtn._boundClick = true;
        deployBtn.addEventListener("click", () => this.deployLiveStrategy());
      }
      const saveBtn = $("crypto_btnSaveLiveCooldown");
      if (saveBtn && !saveBtn._boundClick) {
        saveBtn._boundClick = true;
        saveBtn.addEventListener("click", () => this.saveLiveBotRate());
      }
      const rateInput = $("crypto_inputLiveTradeRate");
      if (rateInput && !rateInput._boundInput) {
        rateInput._boundInput = true;
        rateInput.addEventListener("input", () => this.renderTradeRatePreview());
      }
      const reconcileButton = $("crypto_btnReconcileBot");
      if (reconcileButton) reconcileButton.addEventListener("click", () => this.reconcileLiveBot());
      ["crypto_inputLiveGridEntryZ", "crypto_inputLiveGridExitZ", "crypto_inputLiveMaxTranches",
        "crypto_inputLiveMaxSpread"].forEach((id) => {
        const input = $(id);
        if (input) input.addEventListener("input", () => { input.dataset.unsaved = "true"; });
      });
      this.updateDeployButtonState();
      window.terminalLockManager?.applyState?.();
    },

    updateDeployButtonState() {
      const btnLabel = $("crypto_btnDeployLiveStrategyLabel");
      const btn = $("crypto_btnDeployLiveStrategy");
      if (!btn || !btnLabel) return;
      const currentMode = this.currentParadigm || "grid";
      const liveMode = this.botState?.strategy_mode || "grid";
      const currentName = this.paradigms[currentMode]?.name || currentMode;
      if (this.botState?.enabled) {
        btnLabel.textContent = `Pause live bot before changing ${currentName} rules`;
        btn.disabled = true;
        return;
      }
      if (window.terminalLockManager?.isLocked !== false) {
        btnLabel.textContent = `Unlock to deploy ${currentName} to Live Bot`;
        btn.disabled = true;
        return;
      }
      btn.disabled = false;
      const hasUnsaved = Boolean(
        $("tabContentCrypto")?.querySelector("input[data-unsaved='true'], select[data-unsaved='true']") ||
        [
          "chkCondEntryMaStretch", "chkCondEntryBase", "chkCondEntryPeak", "chkCondEntryMaStack5m",
          "chkCondExitConvergence", "chkCondExitDwell", "chkCondExitBottoming"
        ].some((id) => lid(id)?.dataset?.unsaved === "true")
      );
      if (hasUnsaved) {
        btnLabel.textContent = currentMode === liveMode
          ? `⚡ Save & Deploy ${currentName} Changes to Live Bot`
          : `⚡ Deploy ${currentName} to Live Bot`;
        btn.style.background = "#0284c7";
      } else if (currentMode === liveMode) {
        btnLabel.textContent = `✓ ${currentName} deployed on paused bot (Re-apply)`;
        btn.style.background = "#059669";
      } else {
        btnLabel.textContent = `⚡ Deploy ${currentName} to Live Bot`;
        btn.style.background = "#0284c7";
      }
    },

    applyExecutionLock() {
      const locked = window.terminalLockManager?.isLocked !== false;
      const botEnabled = Boolean(this.botState?.enabled);
      const recovering = Boolean(this.botState?.recovery_required);
      window.TerminalCommon?.syncLiveToggleAvailability?.("crypto_", this.liveVenue, this.botState, {
        locked,
        halted: recovering,
      });
      ["btnDeployLiveStrategy", "inputLiveGridEntryZ", "inputLiveGridExitZ",
       "inputLiveMaxTranches"].forEach((id) => {
        const control = lid(id);
        if (control) control.disabled = locked || botEnabled;
      });
      ["inputLiveMaxSpread", "inputLiveTradeRate", "btnSaveLiveCooldown"].forEach((id) => {
        const control = lid(id);
        if (control) control.disabled = locked;
      });
      const reconcile = lid("btnReconcileBot");
      if (reconcile) reconcile.disabled = locked || !recovering;
      this.updateDeployButtonState();
    },

    entryCountLimit() {
      const raw = lid("inputLiveMaxTranches")?.value;
      if (raw === "unlimited" || (raw == null && this.botState?.max_tranches === null)) return null;
      return Number(raw == null || raw === "" ? (this.botState?.max_tranches ?? 5) : raw);
    },

    entryCountLabel(value = this.botState?.max_tranches) {
      return value === null ? "Unlimited" : String(value ?? 5);
    },

    liveStrategyPayload(mode = this.currentParadigm || "grid") {
      const numeric = (id, fallback) => {
        const raw = $(id)?.value;
        const value = raw == null || raw === "" ? NaN : Number(raw);
        return Number.isFinite(value) ? value : fallback;
      };
      const payload = {
        strategy_mode: mode,
        strategy_interval: this.interval || "5m",
        selected_symbol: this.selectedSymbol || "BTCUSDT",
        notional_usd: Number(this.orderNotional()),
        long_multiplier: this.longMultiplier(),
        short_multiplier: this.shortMultiplier(),
        max_tranches: this.entryCountLimit(),
        macro_ma_period: numeric("crypto_macroMaPeriodSlider", numeric("crypto_macroMaPeriod", Number(this.botState?.macro_ma_period ?? 60))),
        ...(window.TerminalCommon?.hourlyHistogramSettings?.("crypto_", this.botState) || {}),
        ...(window.TerminalCommon?.takeProfitSettings?.("crypto_", this.botState) || {}),
        ...(window.TerminalCommon?.takeProfitSettings?.("crypto_", this.botState, "stop_loss") || {}),
        max_book_spread_bps: numeric("crypto_inputLiveMaxSpread", Number(this.botState?.max_book_spread_bps ?? 45)),
      };
      if (mode === "ou_quant") {
        payload.entry_z = numeric("crypto_inpOuEntryZ", Number(this.botState?.strategy_params?.entry_z ?? this.botState?.entry_z ?? 1.4));
        payload.exit_z = numeric("crypto_inpOuExitZ", Number(this.botState?.strategy_params?.exit_z ?? this.botState?.exit_z ?? 0.20));
        Object.assign(payload, this.ouConditionSettings());
      } else if (mode === "ma_stack") {
        payload.ma_stretch_min = numeric("crypto_inpMaStretchMin", Number(this.botState?.ma_stretch_min ?? 0.30));
        payload.ma_trailing_stop = numeric("crypto_inpMaTrailingStop", Number(this.botState?.ma_trailing_stop ?? 0.15));
        payload.min_diff_bars = numeric("crypto_inpMaMinDiffBars", Number(this.botState?.min_diff_bars ?? 2));
        Object.assign(payload, this.maDiffConditionSettings());
      } else if (mode === "multi_factor") {
        payload.min_consensus_votes = numeric("crypto_selFactorQuorum", Number(this.botState?.min_consensus_votes ?? 3));
      } else if (mode === "trend_pullback") {
        payload.trend_pullback_dist = numeric("crypto_inpTrendPullbackDist", Number(this.botState?.trend_pullback_dist ?? 0.15));
        payload.trend_tp_dist = numeric("crypto_inpTrendTpDist", Number(this.botState?.trend_tp_dist ?? 0.05));
        payload.trend_macro_window = numeric("crypto_inpTrendMacroWindow", Number(this.botState?.trend_macro_window ?? 24));
      } else if (["ma_acceleration", "ma_proximity"].includes(mode)) {
        payload.ma_accel_period = numeric("crypto_inpMaAccelPeriod", Number(this.botState?.ma_accel_period ?? 24));
        payload.ma_accel_min_slope = numeric("crypto_inpMaAccelMinSlope", Number(this.botState?.ma_accel_min_slope ?? 0.0));
        if (mode === "ma_acceleration") payload.ma_max_distance_pct = numeric("crypto_inpMaMaxDistance", 0);
        if (mode === "ma_proximity") payload.ma_direction_period = numeric("crypto_inpMaDirectionPeriod", 0);
        if (mode === "ma_proximity") Object.assign(payload, TerminalCommon.maPivotSettings("crypto_"));
        if (mode === "ma_proximity") Object.assign(payload, this.macdSettings(), window.TerminalCommon?.macdSignalStreakSettings?.("crypto_", this.botState?.strategy_params) || {});
        payload.ma_accel_min_accel = numeric("crypto_inpMaAccelMinAccel", Number(this.botState?.ma_accel_min_accel ?? 0.0));
        payload.use_ma_slope = lid("chkCondEntryMaStretch")?.checked !== false;
        if (mode === "ma_acceleration") payload.use_ma_accel = lid("chkCondEntryBase")?.checked !== false;
        payload.use_ma_pullback = lid("chkCondEntryPeak")?.checked !== false;
        payload.use_ma_cross_exit = lid("chkCondExitConvergence")?.checked !== false;
      } else if (mode === "golden_death_cross") {
        payload.fast_ma_period = numeric("crypto_inpCrossFastPeriod", Number(this.botState?.fast_ma_period ?? 9));
        payload.slow_ma_period = numeric("crypto_inpCrossSlowPeriod", Number(this.botState?.slow_ma_period ?? 21));
        payload.min_cross_spread_bps = numeric("crypto_inpCrossMinSpreadBps", Number(this.botState?.min_cross_spread_bps ?? 0.0));
        payload.use_golden_cross = lid("chkCondEntryMaStretch")?.checked !== false;
        payload.use_death_cross = lid("chkCondEntryBase")?.checked !== false;
        payload.use_cross_spread = lid("chkCondEntryPeak")?.checked !== false;
        payload.use_cross_exit = lid("chkCondExitConvergence")?.checked !== false;
      } else if (["macd_zero_cross", "macd_hist_turn"].includes(mode)) {
        Object.assign(payload, this.macdSettings());
        Object.assign(payload, window.TerminalCommon?.macdSignalStreakSettings?.("crypto_", this.botState?.strategy_params) || {});
        if (mode === "macd_hist_turn") {
          payload.use_macd_hist_turn = $("crypto_macdTurnUseTurn")?.checked !== false;
          payload.use_macd_hist_zone = $("crypto_macdTurnUseZone")?.checked !== false;
          payload.use_macd_hist_exit_zone = $("crypto_macdTurnUseExitZone")?.checked !== false;
          payload.use_macd_signal_slope_5m = $("crypto_macdTurnUseSignalSlope5m")?.checked !== false;
        } else {
        payload.use_macd_zero_cross = $("crypto_macdZeroUseCross")?.checked !== false;
        }
        payload.use_macd_signal_zone = $("crypto_macdZeroUseSignalZone")?.checked === true;
        payload.use_macd_hist_exit = $("crypto_macdZeroUseExitCross")?.checked !== false;
      } else if (["macd_reversal", "macd_strength_scaleout"].includes(mode)) {
        Object.assign(payload, this.macdSettings());
        Object.assign(payload, window.TerminalCommon?.macdSignalStreakSettings?.("crypto_", this.botState?.strategy_params) || {});
        Object.assign(payload, this.macroRegimeSettings());
        payload.use_macd_signal_negative = $("crypto_macdUseEntrySignalNegative")?.checked !== false;
        payload.use_macd_hist_negative = $("crypto_macdUseEntryHistogramNegative")?.checked !== false;
        payload.use_macd_hist_reversal = $("crypto_macdUseEntryReversal")?.checked !== false;
        payload.use_macd_signal_positive = $("crypto_macdUseExitSignalPositive")?.checked !== false;
        payload.use_macd_hist_positive = $("crypto_macdUseExitHistogramPositive")?.checked !== false;
        payload.use_macd_hist_reversal_exit = $("crypto_macdUseExitReversal")?.checked !== false;
        if (mode === "macd_strength_scaleout") {
          payload.use_macd_strength = $("crypto_macdUseStrength")?.checked !== false;
          payload.macd_strength_min_pct = numeric("crypto_macdStrengthPct", 30);
          payload.use_macd_two_stage_exit = $("crypto_macdUseTwoStageExit")?.checked !== false;
          payload.macd_first_exit_pct = numeric("crypto_macdFirstExitPct", 50);
        }
      } else if (mode === "custom") {
        payload.entry_z = numeric("crypto_inpCustomEntryZ", Number(this.botState?.entry_z ?? 1.5));
        payload.exit_z = numeric("crypto_inpCustomExitZ", Number(this.botState?.exit_z ?? 0.25));
      } else if (mode === "grid") {
        payload.entry_z = numeric("crypto_inputLiveGridEntryZ", Number(this.botState?.entry_z ?? 1.5));
        payload.exit_z = numeric("crypto_inputLiveGridExitZ", Number(this.botState?.exit_z ?? 0.25));
      }
      payload.use_ma_stretch = lid("chkCondEntryMaStretch")?.checked !== false;
      payload.use_base_spacing = lid("chkCondEntryBase")?.checked !== false;
      payload.use_peak = lid("chkCondEntryPeak")?.checked !== false;
      payload.use_ma_stack = lid("chkCondEntryMaStack5m")?.checked === true;
      payload.use_ma_stack_1h = lid("chkCondEntryMaStack1h")?.checked !== false;
      payload.use_convergence = lid("chkCondExitConvergence")?.checked !== false;
      payload.use_dwell = lid("chkCondExitDwell")?.checked !== false;
      payload.use_bottoming = lid("chkCondExitBottoming")?.checked === true;
      return payload;
    },

    async deployLiveStrategy(options = {}) {
      if (window.terminalLockManager?.isLocked) {
        window.showToast?.("🔒 Terminal is in read-only mode. Unlock using the slide switch at the top.", "warn");
        window.terminalLockManager?.openPasswordModal?.();
        return false;
      }
      const mode = this.currentParadigm || "grid";
      const invalidProximity = mode === "ma_proximity" && window.TerminalCommon.invalidMaProximityInput("crypto_");
      if (invalidProximity) {
        invalidProximity.reportValidity();
        return false;
      }
      const pName = this.paradigms[mode]?.name || mode;
      const confirmed = options.skipConfirm || window.confirm(`Save ${pName} (${this.interval}) for real Binance Futures trading?\n\nPause the bot before changing strategy. Saving while paused places no order.`);
      if (!confirmed) return false;

      const btn = $("crypto_btnDeployLiveStrategy");
      if (btn) btn.disabled = true;

      const payload = this.liveStrategyPayload(mode);

      try {
        const data = await apiPost("/api/crypto/bot/config", payload);
        if (data?.bot) {
          [
            "crypto_inputLiveGridEntryZ", "crypto_inputLiveGridExitZ", "crypto_inputLiveMaxTranches",
            "crypto_inputLiveMaxSpread", "crypto_inpOuEntryZ", "crypto_inpOuExitZ",
            "crypto_macroRegimeMode", "crypto_macroMaPeriodSlider",
            "crypto_macroMacdFastPeriod", "crypto_macroMacdSlowPeriod", "crypto_macroMacdSignalPeriod",
            "crypto_macroMacdConfirmBars"
          ].forEach((id) => { if ($(id)) delete $(id).dataset.unsaved; });
          [
            "chkCondEntryMaStretch", "chkCondEntryBase", "chkCondEntryPeak", "chkCondEntryMaStack5m",
            "chkCondEntryMaStack1h",
            "chkCondExitConvergence", "chkCondExitDwell", "chkCondExitBottoming"
          ].forEach((id) => { const el = lid(id); if (el) delete el.dataset.unsaved; });
          this.updateBotStatus(data.bot, this.liveVenue || { execution_enabled: true });
        }
        window.showToast?.(`✅ Live EC2 strategy changed to ${pName} (${payload.strategy_interval}).`, "success");
        return true;
      } catch (err) {
        window.alert(`Failed to deploy strategy: ${err.message}`);
        return false;
      } finally {
        if (btn) btn.disabled = false;
      }
    },

    async reconcileLiveBot() {
      if (window.terminalLockManager?.isLocked) {
        window.showToast?.("Unlock the terminal to reconcile the Binance order.", "warn");
        return false;
      }
      const button = $("crypto_btnReconcileBot");
      if (button) button.disabled = true;
      try {
        await apiPost("/api/crypto/bot/reconcile", {});
        await this.refresh();
        window.showToast?.("Exchange order and position reconciled. Review inventory before re-enabling.", "success");
        return true;
      } catch (error) {
        window.showToast?.(`Reconciliation still required: ${error.message}`, "danger");
        return false;
      } finally {
        if (button) button.disabled = false;
      }
    },

    bindGridMatrixEvents() {
      [["crypto_gridReplayEntryZ", "gridReplayEntryZ", 1.5],
        ["crypto_gridReplayExitZ", "gridReplayExitZ", 0.25]].forEach(([id, field, fallback]) => {
        const input = $(id);
        if (!input) return;
        input.addEventListener("change", () => {
          const value = Number(input.value);
          if (!Number.isFinite(value) || value < Number(input.min) || value > Number(input.max)) {
            input.value = String(this[field] ?? fallback);
            return;
          }
          this[field] = value;
          this.runBacktest();
          this.updateRulesMatchStatus();
        });
      });
      $("crypto_gridReplayRerun")?.addEventListener("click", () => this.runBacktest());
    },

    setRiskTier(tierNum) {
      this.currentTier = tierNum;
      const tier = this.tiers[tierNum];
      if (!tier) return;
      [1, 2, 3].forEach((num) => {
        const btn = $(`crypto_btnTier${num}`);
        if (btn) {
          if (num === tierNum) {
            btn.style.borderColor = "#7c3aed";
            btn.style.background = "#7c3aed";
            btn.style.color = "#fff";
            btn.style.fontWeight = "800";
          } else {
            btn.style.borderColor = "#cbd5e1";
            btn.style.background = "#fff";
            btn.style.color = "#475569";
            btn.style.fontWeight = "700";
          }
        }
      });
      this.setText("lblDaemonUpbitBadge", `PAPER LADDER TIER ${tierNum} · LIVE CAP 1x`);
      this.updateGridLadderData();
    },

    updateGridLadderData() {
      const tier = this.tiers[this.currentTier] || this.tiers[2];
      const benchmark = Number(this.currentRatio);
      const stepPct = tier.spacingPct;
      const count = tier.rungCount;
      const sym = this.selectedSymbol || "BTCUSDT";
      const base = sym.replace("USDT", "");

      const spacingEl = $("crypto_valGridSpacing");
      const tbody = $("crypto_gridLadderBody");
      if (!Number.isFinite(benchmark) || benchmark <= 0) {
        if (spacingEl) spacingEl.textContent = "Loading live price…";
        if (tbody) tbody.innerHTML = '<tr><td colspan="7" style="padding:14px;text-align:center;color:#64748b;font-weight:700">Loading live price…</td></tr>';
        return;
      }
      const step = benchmark * stepPct;
      if (spacingEl) spacingEl.textContent = `±${(stepPct * 100).toFixed(2)}% (${this.formatCryptoPrice(step)} / rung)`;

      const activeRungsEl = $("crypto_valActiveRungs");
      const activeCount = (this.mode === "live" || Boolean(this.botState?.enabled))
        ? ((this.botState?.tranches || []).length)
        : this.entries.length;
      if (activeRungsEl) activeRungsEl.textContent = `${activeCount} / ${count} Tiers Active`;

      if (!tbody) return;

      const rows = [];
      // Upper Rungs (Rip Harvester: Short / Take-Profit)
      for (let i = count; i >= 1; i--) {
        const target = benchmark + (i * step);
        const dist = target - benchmark;
        const qty = tier.notional > 0 ? (tier.notional / target) : (0.01 * i);
        const estPnl = (tier.minProfit * i).toFixed(2);
        const isTriggered = benchmark >= target;
        rows.push(`
          <tr style="border-bottom:1px solid #f1f5f9;background:${isTriggered ? "#fef3c7" : "#fff"};">
            <td style="padding:7px 12px;font-weight:700;color:#92400e;">UPPER #${i}</td>
            <td style="padding:7px 12px;font-weight:700;color:#0f172a;font-family:monospace;">${this.formatCryptoPrice(target)}</td>
            <td style="padding:7px 12px;color:#d97706;font-weight:600;">+${this.formatCryptoPrice(dist)} (+${((dist/benchmark)*100).toFixed(2)}%)</td>
            <td style="padding:7px 12px;font-family:monospace;color:#475569;">-${this.formatCryptoQty(qty)} ${base} ($${tier.notional})</td>
            <td style="padding:7px 12px;"><span style="background:#fee2e2;color:#991b1b;padding:1px 6px;border-radius:4px;font-size:9.5px;font-weight:800;">SELL / RIP</span></td>
            <td style="padding:7px 12px;"><span style="color:${isTriggered ? "#b45309" : "#64748b"};font-weight:700;">${isTriggered ? "● TRIGGERED" : "○ ARMED"}</span></td>
            <td style="padding:7px 12px;text-align:right;font-weight:700;color:#059669;">+$${estPnl}</td>
          </tr>
        `);
      }

      // Benchmark Equilibrium Center
      rows.push(`
        <tr style="background:#f0f9ff;border-top:2px solid #0284c7;border-bottom:2px solid #0284c7;">
          <td style="padding:8px 12px;font-weight:800;color:#0284c7;">BENCHMARK MEAN</td>
          <td style="padding:8px 12px;font-weight:800;color:#0284c7;font-family:monospace;">${this.formatCryptoPrice(benchmark)}</td>
          <td style="padding:8px 12px;font-weight:700;color:#0284c7;">0.000 (Equilibrium)</td>
          <td style="padding:8px 12px;font-weight:700;color:#0284c7;">Mean-Reversion Reference</td>
          <td style="padding:8px 12px;"><span style="background:#e0f2fe;color:#0369a1;padding:2px 6px;border-radius:4px;font-size:9.5px;font-weight:800;">CENTER</span></td>
          <td style="padding:8px 12px;font-weight:800;color:#0284c7;">● ACTIVE REF</td>
          <td style="padding:8px 12px;text-align:right;color:#64748b;">—</td>
        </tr>
      `);

      // Lower Rungs (Dip Harvester: Buy / Scale-In)
      for (let i = 1; i <= count; i++) {
        const target = benchmark - (i * step);
        const dist = benchmark - target;
        const qty = tier.notional > 0 ? (tier.notional / target) : (0.01 * i);
        const estPnl = (tier.minProfit * i).toFixed(2);
        const isRebalancing = benchmark <= target;
        rows.push(`
          <tr style="border-bottom:1px solid #f1f5f9;background:${isRebalancing ? "#ecfdf5" : "#fff"};">
            <td style="padding:7px 12px;font-weight:700;color:#065f46;">LOWER #${i}</td>
            <td style="padding:7px 12px;font-weight:700;color:#0f172a;font-family:monospace;">${this.formatCryptoPrice(target)}</td>
            <td style="padding:7px 12px;color:#059669;font-weight:600;">-${this.formatCryptoPrice(dist)} (-${((dist/benchmark)*100).toFixed(2)}%)</td>
            <td style="padding:7px 12px;font-family:monospace;color:#475569;">+${this.formatCryptoQty(qty)} ${base} ($${tier.notional})</td>
            <td style="padding:7px 12px;"><span style="background:#dcfce7;color:#166534;padding:1px 6px;border-radius:4px;font-size:9.5px;font-weight:800;">BUY / DIP</span></td>
            <td style="padding:7px 12px;"><span style="color:${isRebalancing ? "#16a34a" : "#64748b"};font-weight:700;">${isRebalancing ? "● REBALANCED" : "○ PENDING"}</span></td>
            <td style="padding:7px 12px;text-align:right;font-weight:700;color:#059669;">+$${estPnl}</td>
          </tr>
        `);
      }

      tbody.innerHTML = rows.join("");
    },

    init() {
      if (this.initialized || !$("tabContentCrypto")) return;
      if (!window.TerminalCommon || $("tabContentCrypto").dataset.terminalInstance !== "crypto") {
        throw new Error("Shared terminal module did not initialize the Crypto instance");
      }
      $("tabContentCrypto").querySelectorAll("button,input,select").forEach((element) => { element.disabled = !element.classList?.contains("section-collapse-btn"); });
      $("tabContentCrypto").querySelectorAll(".terminalLockBanner").forEach((element) => { element.style.display = "none"; });
      try {
        const saved = JSON.parse(safeStorage.getItem(STORAGE_KEY) || "{}");
        this.entries = Array.isArray(saved.entries) ? saved.entries : [];
        this.ledger = Array.isArray(saved.ledger) ? saved.ledger : [];
      } catch (_) {}
      const selectedStrategy = safeStorage.getItem(STRATEGY_STORAGE_KEY);
      if (this.paradigms[selectedStrategy]) this.currentParadigm = selectedStrategy;
      this.mode = safeStorage.getItem("skhynix_crypto_mode") || "paper";
      this.labelTerminal();
      this.applyMode(this.mode, false);
      this.initialized = true;
      this.renderVirtualState();
      TerminalCommon.setTerminalLoading("crypto_");
      if ($("tabContentCrypto")?.style.display !== "none") this.syncBotStatus();
    },

    async syncBotStatus() {
      try {
        const data = await api("/api/crypto/bot/status");
        if (data?.bot) {
          this.updateBotStatus(data.bot, this.liveVenue || { execution_enabled: true });
        }
      } catch (err) {
        console.warn("Crypto bot status sync failed:", err);
      }
    },

    renderMaLegendValues(targetTime = null) {
      if (!this._currentMaData) return;
      const { 7: ma7, 24: ma24, 60: ma60 } = this._currentMaData;
      if (!ma7 || !ma24 || !ma60) return;

      const getVal = (seriesData, time) => {
        if (!seriesData || !seriesData.length) return null;
        if (time == null) return seriesData.at(-1)?.value;
        const exact = seriesData.find((d) => d.time === time);
        if (exact) return exact.value;
        if (time >= seriesData.at(-1).time) return seriesData.at(-1).value;
        for (let i = seriesData.length - 1; i >= 0; i--) {
          if (seriesData[i].time <= time) return seriesData[i].value;
        }
        return null;
      };

      const v7 = getVal(ma7, targetTime);
      const v24 = getVal(ma24, targetTime);
      const v60 = getVal(ma60, targetTime);

      this.setText("valShortTermMa7", Number.isFinite(v7) ? this.formatCryptoPrice(v7) : "$—");
      this.setText("valShortTermMa24", Number.isFinite(v24) ? this.formatCryptoPrice(v24) : "$—");
      this.setText("valShortTermMa60", Number.isFinite(v60) ? this.formatCryptoPrice(v60) : "$—");

      const assetDetails = lid("shortTermAssetDetails");
      if (assetDetails) {
        const macdValue = getVal(this._currentMacd?.macd, targetTime);
        const signalValue = getVal(this._currentMacd?.signal, targetTime);
        const histogramValue = getVal(this._currentMacd?.histogram, targetTime);
        assetDetails.textContent = Number.isFinite(histogramValue)
          ? `| MACD: ${this.formatCryptoDiff(macdValue)} | Signal: ${this.formatCryptoDiff(signalValue)} | Hist: ${this.formatCryptoDiff(histogramValue)}`
          : "";
      }
    },

    updateMaAndDiffs(bars) {
      if (!Array.isArray(bars) || !bars.length) return;
      const ma7 = TerminalCommon.movingAverage(bars, 7);
      const ma24 = TerminalCommon.movingAverage(bars, 24);
      const ma60 = TerminalCommon.movingAverage(bars, 60);

      this._currentMaData = { 7: ma7, 24: ma24, 60: ma60 };

      [7, 24, 60].forEach((w) => {
        const data = w === 7 ? ma7 : (w === 24 ? ma24 : ma60);
        this.maSeries[w]?.setData(data);
      });

      const { macd_fast_period: macdFast, macd_slow_period: macdSlow,
        macd_signal_period: macdSignal } = this.macdSettings();
      const macd = TerminalCommon.macd(bars, macdFast, macdSlow, macdSignal);
      const macdLegendPeriods = $("crypto_macdLegendPeriods");
      if (macdLegendPeriods) macdLegendPeriods.textContent = `MACD (${macdFast}, ${macdSlow}, ${macdSignal}):`;
      this._currentMacd = macd;

      if (this.assetSeries) {
        if (this.assetSeries.macd) this.assetSeries.macd.setData(macd.macd);
        if (this.assetSeries.signal) this.assetSeries.signal.setData(macd.signal);
        if (this.assetSeries.histogram) this.assetSeries.histogram.setData(macd.histogram);
        if (this.assetSeries.zeroLine && bars.length) {
          this.assetSeries.zeroLine.setData(bars.map((b) => ({ time: b.time, value: 0 })));
        }
      }
      this.renderTrendRanges();

      this.renderMaLegendValues(bars.at(-1)?.time);
    },

    ensureChart() {
      if (!lid("shortTermSpreadChartHost") || !this.executionChartFrame) {
        this.mountExecutionChartFrame();
      }
      const host = lid("shortTermSpreadChartHost");
      if (this.chart || !host || !window.LightweightCharts) return;
      const initialWidth = Math.max(host.clientWidth || host.parentElement?.clientWidth || host.parentElement?.parentElement?.clientWidth || 0, 320);
      this.chart = LightweightCharts.createChart(host, {
        width: initialWidth, height: 420,
        layout: { background: { color: "#f8fafc" }, textColor: "#475569" },
        localization: {
          timeFormatter: (time) => formatKstDateTime(Number(time) * 1000, false),
        },
        grid: { vertLines: { color: "#f1f5f9" }, horzLines: { color: "#f1f5f9" } },
        rightPriceScale: { borderColor: "#e2e8f0" },
        timeScale: {
          borderColor: "#e2e8f0", timeVisible: true,
          tickMarkFormatter: (time) => formatKstChartTime(time),
        },
        crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
      });
      StrategyExecutionChartController.compactCrosshairMarkers(this.chart);
      StrategyExecutionChartController.configureStandardTimeScale(this.chart);
      this.series = this.chart.addAreaSeries({ topColor: "rgba(2,132,199,.25)", bottomColor: "rgba(2,132,199,.02)", lineColor: "#0284c7", lineWidth: 1,
        priceFormat: { type: "price", precision: 2, minMove: .01 } });

      const ControllerClass = window.StrategyExecutionChartController || (typeof StrategyExecutionChartController !== "undefined" ? StrategyExecutionChartController : null);
      if (ControllerClass) {
        this.executionChartController = new ControllerClass({
          series: this.series,
          lineStyle: LightweightCharts.LineStyle,
        });
        this.executionChartController.setVisibility("actual", this.showActualMarkers);
        this.executionChartController.setVisibility("virtual", this.showVirtualMarkers);
      }

      this.activeHoveredExecutionMarkerTime = null;
      this.activeHoveredExecutionMarkerKey = null;
      this.activeHoveredPairKey = null;
      this.selectedExecutionMarkerTime = null;
      this.selectedExecutionMarkerKey = null;
      this.selectedPairKey = null;

      host.style.position = "relative";
      if (!lid("tradeMarkerHover")) {
        const hoverLabel = document.createElement("div");
        hoverLabel.id = "crypto_tradeMarkerHover";
        hoverLabel.setAttribute("role", "status");
        hoverLabel.setAttribute("aria-live", "polite");
        hoverLabel.style.cssText = "display:none;position:absolute;z-index:8;top:8px;left:12px;max-width:min(420px,calc(100% - 24px));padding:6px 10px;border-radius:6px;border:1px solid #cbd5e1;background:rgba(255,255,255,.97);box-shadow:0 2px 8px rgba(15,23,42,.12);font-size:11px;font-weight:800;line-height:1.35;color:#0f172a;pointer-events:auto;white-space:normal";
        host.appendChild(hoverLabel);
      }
      if (!lid("tradeTrianglesLayer")) {
        const svgLayer = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svgLayer.id = "crypto_tradeTrianglesLayer";
        svgLayer.setAttribute("aria-label", "Trade entry-exit triangles");
        svgLayer.style.cssText = "position:absolute;inset:0;width:100%;height:100%;z-index:6;pointer-events:none;overflow:hidden";
        host.appendChild(svgLayer);
      }
      if (!lid("tradeMarkerTargets")) {
        const targetLayer = document.createElement("div");
        targetLayer.id = "crypto_tradeMarkerTargets";
        targetLayer.setAttribute("aria-label", "Individual trade markers");
        targetLayer.style.cssText = "position:absolute;inset:0;z-index:7;pointer-events:none;overflow:hidden";
        host.appendChild(targetLayer);
      }

      // The native crosshair owns x-axis/price inspection. Trade details are
      // driven only by the individual DOM marker targets rendered above it.
      this.chart.subscribeClick((param) => this.onChartClick(param));
      this.chart.timeScale().subscribeVisibleLogicalRangeChange(() => {
        if (this._rangeChangeRaf) return;
        this._rangeChangeRaf = requestAnimationFrame(() => {
          this._rangeChangeRaf = null;
          this.renderTrendRanges();
          this.renderTradeMarkerTargets();
          this.renderTradeTriangles();
        });
      });
      this.stopPriceScaleWatch = StrategyExecutionChartController.watchPriceScale({
        series: this.series,
        host,
        samplePrice: () => this.bars?.at(-1)?.value,
        onChange: () => {
          this.renderTrendRanges();
          this.renderTradeMarkerTargets();
          this.renderTradeTriangles();
        },
      });

      this.maSeries = {
        7: this.chart.addLineSeries({ color: "#f59e0b", lineWidth: 1, priceLineVisible: false, lastValueVisible: false }),
        24: this.chart.addLineSeries({ color: "#8b5cf6", lineWidth: 1, priceLineVisible: false, lastValueVisible: false }),
        60: this.chart.addLineSeries({ color: "#06b6d4", lineWidth: 1, priceLineVisible: false, lastValueVisible: false }),
      };
      this.maExtremumHoverSeries = TerminalCommon.createMaExtremumHoverSeries(this.chart, {
        7: "#f59e0b", 24: "#8b5cf6", 60: "#06b6d4",
      }, LightweightCharts.LineStyle?.Dashed || 2, this.series);

      const assetHost = lid("shortTermAssetHost");
      if (assetHost && !this.assetChart) {
        const initialAssetWidth = Math.max(assetHost.clientWidth || assetHost.parentElement?.clientWidth || 0, 320);
        this.assetChart = LightweightCharts.createChart(assetHost, {
          width: initialAssetWidth, height: 185,
          layout: { background: { color: "#ffffff" }, textColor: "#475569" },
          grid: { vertLines: { color: "#f1f5f9" }, horzLines: { color: "#f1f5f9" } },
          leftPriceScale: { visible: false, borderColor: "#e2e8f0" },
          rightPriceScale: { visible: true, borderColor: "#e2e8f0" },
          timeScale: { visible: false, borderColor: "#e2e8f0" },
          crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
        });
        StrategyExecutionChartController.compactCrosshairMarkers(this.assetChart);
        StrategyExecutionChartController.configureStandardTimeScale(this.assetChart);
        this.assetSeries = {
          histogram: typeof this.assetChart.addHistogramSeries === "function" ? this.assetChart.addHistogramSeries({
            priceScaleId: "right",
            priceLineVisible: false,
            lastValueVisible: false,
            base: 0,
            title: "Histogram",
            priceFormat: {
              type: "custom",
              formatter: (p) => `${Number(p) >= 0 ? "+" : ""}${Number(p).toFixed(2)}`,
            },
          }) : null,
          macd: this.assetChart.addLineSeries({
            priceScaleId: "right",
            color: "#2563eb",
            lineWidth: 2,
            priceLineVisible: false,
            lastValueVisible: true,
            title: "MACD",
          }),
          signal: this.assetChart.addLineSeries({
            priceScaleId: "right",
            color: "#f59e0b",
            lineWidth: 2,
            priceLineVisible: false,
            lastValueVisible: true,
            title: "Signal",
          }),
          zeroLine: this.assetChart.addLineSeries({
            priceScaleId: "right",
            color: "#94a3b8",
            lineWidth: 1,
            lineStyle: LightweightCharts.LineStyle?.Dotted || 1,
            priceLineVisible: false,
            lastValueVisible: false,
          }),
        };

        this.chartSync = StrategyExecutionChartController.linkTimeScales(this.chart, this.assetChart, { hasLeftScale: false, rightWidth: 90 });
        this.crosshairSync?.dispose?.();
        this.crosshairSync = StrategyExecutionChartController.linkCrosshairs([
          { chart: this.chart, series: this.series, valueAtTime: (time) => this.bars?.find((bar) => bar.time === time)?.value },
          { chart: this.assetChart, series: this.assetSeries.macd, valueAtTime: (time) => this._currentMacd?.macd?.find((point) => point.time === time)?.value },
        ]);
      }

      const handleCrosshair = (param) => {
        if (!param || !param.time) {
          this.renderMaLegendValues(this.bars?.at(-1)?.time);
          TerminalCommon.renderMaExtremumHover(this.maExtremumHoverSeries, this._currentMaData, null, this.maVisibility);
          return;
        }
        const t = typeof param.time === "number" ? param.time : (param.time.timestamp || param.time);
        this.renderMaLegendValues(t);
        TerminalCommon.renderMaExtremumHover(this.maExtremumHoverSeries, this._currentMaData, t, this.maVisibility, this.currentParadigm === "ma_proximity" ? TerminalCommon.maPivotGuideSettings("crypto_", this.interval) : null);
      };
      this.chart.subscribeCrosshairMove(handleCrosshair);
      if (this.assetChart) {
        this.assetChart.subscribeCrosshairMove(handleCrosshair);
      }

      // Attach ResizeObserver to guarantee chart redraws whenever container width changes
      if (typeof ResizeObserver !== "undefined" && host) {
        this.resizeObserver?.disconnect();
        this.resizeObserver = new ResizeObserver((entries) => {
          for (const entry of entries) {
            const w = Math.floor(entry.contentRect.width || host.clientWidth);
            if (w > 0 && this.chart) {
              this.chart.applyOptions({ width: w });
              if (this.assetChart && assetHost) {
                this.assetChart.applyOptions({ width: w });
              }
              this.renderTrendRanges();
              this.renderTradeMarkerTargets();
              this.renderTradeTriangles();
              this.chartSync?.sync();
            }
          }
        });
        this.resizeObserver.observe(host);
      }

      // Optimistic instant paint from cached candles
      const cacheKey = `crypto_candles_${this.selectedSymbol || "BTCUSDT"}_${this.interval || "5m"}`;
      const cached = typeof TerminalCommon !== "undefined" ? TerminalCommon.getCachedCandles(cacheKey) : null;
      if (cached && cached.length) {
        this.bars = cached;
        this.trendRanges = this.calculateTrendRanges(cached);
        this.series.setData(cached.map((bar) => ({ time: bar.time, value: bar.value })));
        this.updateMaAndDiffs(cached);
        const initial = StrategyExecutionChartController.initialRange(cached.length, 48);
        if (this.chartSync) this.chartSync.setRange(initial);
        else this.chart.timeScale().setVisibleLogicalRange(initial);
      }

      // Attach zoom-aware prefetcher and edge clamping
      this.prefetchDetach = StrategyExecutionChartController.attachZoomAwarePrefetch(this.chart, {
        getTotalBars: () => this.bars?.length || 0,
        onPrefetchNeeded: async (needed) => this.loadOlderBars(needed),
        isExhausted: () => Boolean(this._historyExhausted),
      });

      window.addEventListener("resize", () => this.resize());
    },

    async loadOlderBars(needed = 300) {
      if (this._loadingOlderBars || this._historyExhausted || !this.bars?.length) return 0;
      this._loadingOlderBars = true;
      try {
        const oldestBarTime = this.bars[0].time;
        const sym = this.selectedSymbol || "BTCUSDT";
        const interval = this.interval || "5m";
        const endMs = Math.floor(oldestBarTime * 1000) - 1;
        const data = await api(`/api/crypto/candles?symbol=${encodeURIComponent(sym)}&interval=${interval}&endTime=${endMs}&limit=${needed}`);
        if (!data || !data.success || !data.bars || !data.bars.length) {
          this._historyExhausted = true;
          return 0;
        }
        const existingTimes = new Set(this.bars.map((b) => b.time));
        const newBars = data.bars.filter((b) => !existingTimes.has(b.time) && b.time < oldestBarTime);
        if (!newBars.length) {
          this._historyExhausted = true;
          return 0;
        }
        const addedCount = newBars.length;
        this.bars = [...newBars, ...this.bars];
        this.trendRanges = this.calculateTrendRanges(this.bars);

        const currentRange = this.chart?.timeScale()?.getVisibleLogicalRange?.();
        const assetRange = this.assetChart?.timeScale()?.getVisibleLogicalRange?.();

        this.chartSync?.pause();
        try {
          this.series.setData(this.bars.map((bar) => ({ time: bar.time, value: bar.value })));
          this.updateMaAndDiffs(this.bars);

          StrategyExecutionChartController.applyPrependedRange(this.chart, addedCount, currentRange);
          if (this.assetChart) StrategyExecutionChartController.applyPrependedRange(this.assetChart, addedCount, assetRange);
        } finally {
          this.chartSync?.resume();
        }
        return addedCount;
      } catch (err) {
        console.warn("Binance crypto loadOlderBars failed:", err);
        return 0;
      } finally {
        this._loadingOlderBars = false;
      }
    },

    async onTabActivated() {
      this.init();
      TerminalCommon.revealChartSection(lid("shortTermExecutionSection"));
      this.mountExecutionChartFrame();
      this.renderSymbolSelector();
      this.renderParadigmNav();
      this.renderGridLadderSection();
      this.renderLiveRulesPanel();
      this.ensureChart();
      this.resize();
      window.requestAnimationFrame(() => this.resize());
      setTimeout(() => this.resize(), 50);
      setTimeout(() => this.resize(), 200);
      if (!this.bars || !this.bars.length) {
        const cacheKey = `crypto_candles_${this.selectedSymbol || "BTCUSDT"}_${this.interval || "5m"}`;
        const cached = typeof TerminalCommon !== "undefined" ? TerminalCommon.getCachedCandles(cacheKey) : null;
        if (cached && cached.length && this.series) {
          this.bars = cached;
          this.trendRanges = this.calculateTrendRanges(cached);
          this.series.setData(cached.map((bar) => ({ time: bar.time, value: bar.value })));
          this.updateMaAndDiffs(cached);
          const initial = StrategyExecutionChartController.initialRange(cached.length, 48);
          if (this.chartSync) this.chartSync.setRange(initial);
          else this.chart.timeScale().setVisibleLogicalRange(initial);
        }
      }
      await this.refresh();
      setTimeout(() => {
        this.runBacktest().catch((e) => console.warn("Background backtest error:", e));
      }, 300);
    },

    resize() {
      const host = lid("shortTermSpreadChartHost");
      const targetWidth = Math.max(host?.clientWidth || host?.parentElement?.clientWidth || 0, 0);
      if (host && this.chart && targetWidth > 0) {
        this.chart.applyOptions({ width: targetWidth });
        this.renderTrendRanges();
        this.renderTradeMarkerTargets();
        this.renderTradeTriangles();
      }
      const assetHost = lid("shortTermAssetHost");
      const targetAssetWidth = Math.max(assetHost?.clientWidth || assetHost?.parentElement?.clientWidth || 0, 0);
      if (assetHost && this.assetChart && targetAssetWidth > 0) {
        this.assetChart.applyOptions({ width: targetAssetWidth });
      }
      this.chartSync?.sync();
    },

    async refresh() {
      const sym = this.selectedSymbol || "BTCUSDT";
      const chartRefresh = this.refreshChart().catch((error) => {
        this.setText("lblShortTermChartStatus", `Chart unavailable: ${error.message}`);
        return false;
      });
      try {
        const sParam = encodeURIComponent(this.smallTrendInterval || "5m");
        const bParam = encodeURIComponent(this.bigTrendInterval || "1h");
        const [statusResult, botStatus, trendStatus] = await Promise.all([
          api(`/api/crypto/status?symbol=${encodeURIComponent(sym)}`).catch(() => null),
          api("/api/crypto/bot/status").catch(() => null),
          api(`/api/crypto/trends?symbol=${encodeURIComponent(sym)}&small=${sParam}&big=${bParam}`).catch(() => null),
        ]);
        const status = statusResult || { success: false, error: "Account response unavailable", positions: [] };
        const accountReady = status.success !== false && status.authenticated === true;
        this.accountDataReady = accountReady;
        this.liveVenue = status;
        this.livePositions = accountReady && Array.isArray(status?.positions) ? status.positions : [];
        if (status && (status.mark_price != null || status.price_ratio != null)) {
          this.currentRatio = Number(status.mark_price ?? status.price_ratio);
          const priceBadge = $("crypto_valLivePriceBadge");
          if (priceBadge) {
            const chgSign = (status.change_pct ?? 0) >= 0 ? "+" : "";
            priceBadge.textContent = `${sym}: ${this.formatCryptoPrice(this.currentRatio)} (${chgSign}${status.change_pct ?? 0}%)`;
            priceBadge.style.background = (status.change_pct ?? 0) >= 0 ? "#f0fdf4" : "#fef2f2";
            priceBadge.style.color = (status.change_pct ?? 0) >= 0 ? "#15803d" : "#b91c1c";
            priceBadge.style.borderColor = (status.change_pct ?? 0) >= 0 ? "#bbf7d0" : "#fecaca";
          }
        }
        this.setText("lblDaemonSyncTime", accountReady && status.server_time_ms
          ? `Last Sync: ${formatKstDateTime(status.server_time_ms, false)}`
          : `Account unavailable: ${status.error || "authentication pending"} · retrying`);
      this.setText("lblDaemonLatency", botStatus?.bot?.enabled ? "Single-Leg Engine: Trading" : "Single-Leg Engine: Paused");
        this.setText("lblDaemonStats", `Binance Futures · ${sym}`);
      this.setText("lblHedgedSyncBadge", accountReady
        ? (botStatus?.bot?.enabled ? "CRYPTO BOT TRADING" : "CRYPTO BOT PAUSED")
        : "BINANCE ACCOUNT LOADING");
        this.setText("lblDaemonMainStatus", `Daemon: Single-Leg Crypto · ${sym}`);
      this.setText("lblDaemonAuthBadge", status.authenticated ? "BINANCE FUTURES CONNECTED" : "ACCOUNT UNAVAILABLE");
      this.setText("valAccountEquity", Number.isFinite(Number(status.collateral)) && status.collateral != null
        ? `$${Number(status.collateral).toFixed(2)}` : "—");
      this.setText("badgeEquitySource", status.authenticated ? "REAL FUTURES" : "UNAVAILABLE");
      this.setText("valAvailMargin", Number.isFinite(Number(status.available_margin)) && status.available_margin != null
        ? `$${Number(status.available_margin).toFixed(2)}` : "—");

        const hasCurrentPrice = Number.isFinite(Number(this.currentRatio)) && Number(this.currentRatio) > 0;
        const formattedPrice = hasCurrentPrice ? this.formatCryptoPrice(this.currentRatio) : "—";
        this.setText("valShortTermCurrentPrice", formattedPrice);
        this.setText("valShortTermCurrentParity", formattedPrice);
        this.setText("valHedgedCombinedPnl", this.virtualPnlText());
        this.setText("valAutoCurrentEdge", formattedPrice);
        this.setText("valCritCurrentSpread", formattedPrice);
        this.setText("valCritTpCurrentSpread", formattedPrice);
        if (botStatus?.bot) this.updateBotStatus(botStatus.bot, status);
        if (trendStatus?.success && trendStatus?.trends && Object.keys(trendStatus.trends).length) {
          if (this.trendRetryTimer) clearTimeout(this.trendRetryTimer);
          this.renderTrends(trendStatus.trends);
        } else this.scheduleTrendRetry();
        this.renderVirtualState();
        this.updateGridLadderData();
      } catch (error) {
        this.setText("lblHedgedSyncBadge", `CRYPTO ENGINE: ${error.message}`);
      }
      await chartRefresh;
      this.renderCurrentPositionReferenceLines();
    },

    renderTrends(trends) {
      const sInt = this.smallTrendInterval || "5m";
      const bInt = this.bigTrendInterval || "1h";
      [[sInt, "cryptoTrendSmall"], [bInt, "cryptoTrendBig"]].forEach(([interval, id]) => {
        const trend = trends?.[interval] || trends?.[id === "cryptoTrendSmall" ? "small" : "big"] || {};
        const badge = $(id);
        if (!badge) return;
        const direction = trend.regime || trend.direction || "FLAT";
        const icon = direction === "BULL" || direction === "UPTREND" ? "▲" : ((direction === "BEAR" || direction === "DOWNTREND") ? "▼" : "◆");
        const score = Number(trend.slope ?? trend.pct_change ?? trend.score ?? 0);
        badge.textContent = `${interval} ${icon} ${direction} ${score >= 0 ? "+" : ""}${score.toFixed(2)}%`;
        const up = direction === "BULL" || direction === "UPTREND", down = direction === "BEAR" || direction === "DOWNTREND";
        badge.style.cssText = `border:1px solid ${up ? "#86efac" : down ? "#fca5a5" : "#cbd5e1"};background:${up ? "#dcfce7" : down ? "#fee2e2" : "#f8fafc"};color:${up ? "#166534" : down ? "#991b1b" : "#475569"};border-radius:999px;padding:3px 7px;font-size:10px;font-weight:900;box-shadow:0 1px 3px rgba(15,23,42,.1)`;
      });
      this.updateRulesMatchStatus();
    },

    async fetchAndRenderTrends() {
      try {
        const sym = encodeURIComponent(this.selectedSymbol || "BTCUSDT");
        const sParam = encodeURIComponent(this.smallTrendInterval || "5m");
        const bParam = encodeURIComponent(this.bigTrendInterval || "1h");
        const res = await api(`/api/crypto/trends?symbol=${sym}&small=${sParam}&big=${bParam}`);
        if (res?.success && res?.trends && Object.keys(res.trends).length) {
          if (this.trendRetryTimer) clearTimeout(this.trendRetryTimer);
          this.trendRetryTimer = null;
          this.renderTrends(res.trends);
        } else this.scheduleTrendRetry();
      } catch (_) { this.scheduleTrendRetry(); }
    },

    scheduleTrendRetry() {
      if (this.trendRetryTimer) return;
      this.trendRetryTimer = setTimeout(() => {
        this.trendRetryTimer = null;
        this.fetchAndRenderTrends();
      }, 5000);
    },

    macdSettings() {
      const read = (id, key, fallback) => {
        const raw = $(id)?.value;
        const saved = this.botState?.[key] ?? this.botState?.strategy_params?.[key] ?? fallback;
        const value = Number(raw == null || raw === "" ? saved : raw);
        return Number.isFinite(value) ? Math.trunc(value) : fallback;
      };
      // Match the effective periods used by the shared strategy evaluator.
      const fast = Math.max(2, read("crypto_macdFastPeriod", "macd_fast_period", 12));
      const slow = Math.max(fast + 1, read("crypto_macdSlowPeriod", "macd_slow_period", 26));
      const signal = Math.max(2, read("crypto_macdSignalPeriod", "macd_signal_period", 9));
      return { macd_fast_period: fast, macd_slow_period: slow, macd_signal_period: signal };
    },

    async saveMacdDraft(mode) {
      try {
        const data = await apiPost("/api/crypto/bot/strategy-draft", { strategy_mode: mode, ...this.macdSettings() });
        if (data?.bot) this.botState = data.bot;
      } catch (error) {
        window.showToast?.(`Could not save MACD settings: ${error.message}`, "error");
        await this.syncBotStatus();
        this.renderParadigmNav();
      }
    },

    syncMacdDraftControls(bot) {
      const mode = this.currentParadigm;
      if (!["ma_proximity", "macd_zero_cross", "macd_reversal", "macd_strength_scaleout", "macd_hist_turn"].includes(mode)) return;
      const values = bot?.strategy_drafts?.[mode]
        || (bot?.strategy_mode === mode ? { ...bot, ...(bot.strategy_params || {}) } : {});
      [["crypto_macdFastPeriod", "macd_fast_period"], ["crypto_macdSlowPeriod", "macd_slow_period"],
        ["crypto_macdSignalPeriod", "macd_signal_period"]].forEach(([id, key]) => {
        const input = $(id);
        if (input && !input._userModified && values[key] != null) input.value = String(values[key]);
      });
    },

    macroRegimeSettings() {
      const saved = { ...(this.botState || {}), ...(this.botState?.strategy_params || {}) };
      const numeric = (id, key, fallback) => {
        const raw = $(id)?.value;
        const value = Number(raw == null || raw === "" ? (saved[key] ?? fallback) : raw);
        return Number.isFinite(value) ? value : fallback;
      };
      const requestedMode = $("crypto_macroRegimeMode")?.value || saved.macro_regime_mode || "ma_slope";
      const macro_regime_mode = ["ma_slope", "macd_hist_accel", "hybrid"].includes(requestedMode)
        ? requestedMode : "ma_slope";
      const macroMaPeriod = Math.max(2, Math.trunc(numeric("crypto_macroMaPeriodSlider", "macro_ma_period", numeric("crypto_macroMaPeriod", "macro_ma_period", 60))));
      const macroFast = Math.max(2, Math.trunc(numeric("crypto_macroMacdFastPeriod", "macro_macd_fast_period", 12)));
      const macroSlow = Math.max(macroFast + 1, Math.trunc(numeric("crypto_macroMacdSlowPeriod", "macro_macd_slow_period", 26)));
      const macroSignal = Math.max(2, Math.trunc(numeric("crypto_macroMacdSignalPeriod", "macro_macd_signal_period", 9)));
      return {
        macro_regime_mode,
        macro_ma_period: macroMaPeriod,
        macro_macd_fast_period: macroFast,
        macro_macd_slow_period: macroSlow,
        macro_macd_signal_period: macroSignal,
        macro_macd_confirm_bars: Math.trunc(numeric("crypto_macroMacdConfirmBars", "macro_macd_confirm_bars", 1)),
      };
    },

    replaySettings() {
      const mode = this.currentParadigm || "grid";
      const numeric = (id, fallback) => {
        const raw = $(id)?.value;
        const value = raw == null || raw === "" ? NaN : Number(raw);
        return Number.isFinite(value) ? value : fallback;
      };
      const liveOuEntryFallback = Number(this.botState?.strategy_params?.entry_z ?? this.botState?.entry_z ?? 1.4);
      const liveOuExitFallback = Number(this.botState?.strategy_params?.exit_z ?? this.botState?.exit_z ?? 0.20);
      return {
        ...(window.TerminalCommon?.hourlyHistogramSettings?.("crypto_", this.botState) || {}),
        ...(window.TerminalCommon?.takeProfitSettings?.("crypto_", this.botState) || {}),
        ...(window.TerminalCommon?.takeProfitSettings?.("crypto_", this.botState, "stop_loss") || {}),
        symbol: this.selectedSymbol || "BTCUSDT",
        interval: this.interval, limit: 500, strategy_mode: mode,
        macro_ma_period: numeric("crypto_macroMaPeriodSlider", numeric("crypto_macroMaPeriod", Number(this.botState?.macro_ma_period ?? 60))),
        long_multiplier: this.longMultiplier(),
        short_multiplier: this.shortMultiplier(),
        ...this.macdSettings(),
        ...(window.TerminalCommon?.macdSignalStreakSettings?.("crypto_", this.botState?.strategy_params) || {}),
        ...this.macroRegimeSettings(),
        use_macd_signal_negative: $("crypto_macdUseEntrySignalNegative")?.checked !== false,
        use_macd_hist_negative: $("crypto_macdUseEntryHistogramNegative")?.checked !== false,
        use_macd_hist_reversal: $("crypto_macdUseEntryReversal")?.checked !== false,
        use_macd_signal_positive: $("crypto_macdUseExitSignalPositive")?.checked !== false,
        use_macd_hist_positive: $("crypto_macdUseExitHistogramPositive")?.checked !== false,
        use_macd_hist_reversal_exit: $("crypto_macdUseExitReversal")?.checked !== false,
        use_macd_hist_turn: $("crypto_macdTurnUseTurn")?.checked !== false,
        use_macd_hist_zone: $("crypto_macdTurnUseZone")?.checked !== false,
        use_macd_hist_exit_zone: $("crypto_macdTurnUseExitZone")?.checked !== false,
        use_macd_signal_slope_5m: $("crypto_macdTurnUseSignalSlope5m")?.checked !== false,
        use_macd_zero_cross: $("crypto_macdZeroUseCross")?.checked !== false,
        use_macd_signal_zone: $("crypto_macdZeroUseSignalZone")?.checked === true,
        use_macd_hist_exit: $("crypto_macdZeroUseExitCross")?.checked !== false,
        use_macd_strength: $("crypto_macdUseStrength")?.checked !== false,
        macd_strength_min_pct: numeric("crypto_macdStrengthPct", 30),
        use_macd_two_stage_exit: $("crypto_macdUseTwoStageExit")?.checked !== false,
        macd_first_exit_pct: numeric("crypto_macdFirstExitPct", 50),
        entry_z: mode === "ou_quant" ? numeric("crypto_inpOuEntryZ", liveOuEntryFallback) :
          mode === "custom" ? numeric("crypto_inpCustomEntryZ", 1.5) :
          mode === "grid" ? Number(this.gridReplayEntryZ ?? 1.5) : 1.5,
        exit_z: mode === "ou_quant" ? numeric("crypto_inpOuExitZ", liveOuExitFallback) :
          mode === "custom" ? numeric("crypto_inpCustomExitZ", 0.25) :
          mode === "grid" ? Number(this.gridReplayExitZ ?? 0.25) : 0.25,
        ...this.ouConditionSettings(),
        base_spacing_pct: numeric("crypto_replaySpacingPct", 0.2),
        min_dwell_bars: numeric("crypto_replayDwellBars", 4),
        ma_stretch_min: numeric("crypto_inpMaStretchMin", 0.30),
        ma_trailing_stop: numeric("crypto_inpMaTrailingStop", 0.15),
        min_consensus_votes: numeric("crypto_selFactorQuorum", 3),
        trend_pullback_dist: numeric("crypto_inpTrendPullbackDist", 0.15),
        trend_tp_dist: numeric("crypto_inpTrendTpDist", 0.05),
        trend_macro_window: numeric("crypto_inpTrendMacroWindow", 24),
        trend_slope_min: numeric("crypto_replayTrendSlope", 0.002),
        ma_accel_period: numeric("crypto_inpMaAccelPeriod", 24),
        ma_accel_min_slope: numeric("crypto_inpMaAccelMinSlope", 0.0),
        ma_max_distance_pct: numeric("crypto_inpMaMaxDistance", 0),
        ma_direction_period: numeric("crypto_inpMaDirectionPeriod", 0),
        ...(mode === "ma_proximity" ? TerminalCommon.maPivotSettings("crypto_") : {}),
        ma_accel_min_accel: numeric("crypto_inpMaAccelMinAccel", 0.0),
        use_ma_slope: lid("chkCondEntryMaStretch")?.checked !== false,
        use_ma_accel: lid("chkCondEntryBase")?.checked !== false,
        use_ma_pullback: lid("chkCondEntryPeak")?.checked !== false,
        use_ma_cross_exit: lid("chkCondExitConvergence")?.checked !== false,
        fast_ma_period: numeric("crypto_inpCrossFastPeriod", 9),
        slow_ma_period: numeric("crypto_inpCrossSlowPeriod", 21),
        min_cross_spread_bps: numeric("crypto_inpCrossMinSpreadBps", 0.0),
        use_golden_cross: lid("chkCondEntryMaStretch")?.checked !== false,
        use_death_cross: lid("chkCondEntryBase")?.checked !== false,
        use_cross_spread: lid("chkCondEntryPeak")?.checked !== false,
        use_cross_exit: lid("chkCondExitConvergence")?.checked !== false,
        use_ma_stretch: lid("chkCondEntryMaStretch")?.checked !== false,
        use_base_spacing: lid("chkCondEntryBase")?.checked !== false,
        use_peak: lid("chkCondEntryPeak")?.checked !== false,
        use_ma_stack: lid("chkCondEntryMaStack5m")?.checked === true,
        use_ma_stack_1h: lid("chkCondEntryMaStack1h")?.checked !== false,
        use_convergence: lid("chkCondExitConvergence")?.checked !== false,
        use_dwell: lid("chkCondExitDwell")?.checked !== false,
        use_bottoming: lid("chkCondExitBottoming")?.checked === true,
        use_ma_diff_hook: mode === "ma_stack" && this.maDiffConditionSettings().use_ma_diff_hook,
        use_ma_diff_exit: mode === "ma_stack" && this.maDiffConditionSettings().use_ma_diff_exit,
        min_diff_bars: mode === "ma_stack" ? (Number($("crypto_inpMaMinDiffBars")?.value) || 2) : 2,
      };
    },

    maDiffConditionSettings() {
      const saved = this.botState?.strategy_mode === "ma_stack" ? this.botState : {};
      return {
        use_ma_diff_hook: $("crypto_maUseDiffHook")?.checked ?? (saved.use_ma_diff_hook !== false),
        use_ma_diff_exit: $("crypto_maUseDiffExit")?.checked ?? (saved.use_ma_diff_exit !== false),
      };
    },

    ouConditionSettings() {
      const saved = this.botState?.strategy_mode === "ou_quant" ? this.botState : {};
      const number = (id, fallback) => {
        const value = Number($(id)?.value);
        return $(id) && Number.isFinite(value) ? value : Number(fallback);
      };
      const enabled = (id, key) => $(id)?.checked ?? (saved[key] !== false);
      return {
        ou_halflife_max: number("crypto_ouHalflifeMax", saved.ou_halflife_max ?? 8),
        ou_stop_z: number("crypto_ouStopZ", saved.ou_stop_z ?? 3.5),
        ou_min_abs_deviation_pp: number("crypto_ouMinDeviation", saved.ou_min_abs_deviation_pp ?? 0.25),
        ou_macro_ema_span: number("crypto_ouMacroSpan", saved.ou_macro_ema_span ?? 60),
        ou_macro_slope_bars: number("crypto_ouMacroSlopeBars", saved.ou_macro_slope_bars ?? 12),
        ou_use_entry_z: enabled("crypto_ouUseEntryZ", "ou_use_entry_z"),
        ou_use_halflife: enabled("crypto_ouUseHalflife", "ou_use_halflife"),
        ou_use_min_abs_deviation: enabled("crypto_ouUseMinDeviation", "ou_use_min_abs_deviation"),
        ou_use_macro_trend: enabled("crypto_ouUseMacroTrend", "ou_use_macro_trend"),
        ou_use_stop_zone: enabled("crypto_ouUseStopZone", "ou_use_stop_zone"),
        ou_use_exit_z: enabled("crypto_ouUseExitZ", "ou_use_exit_z"),
      };
    },

    bindMatchPill(pill) {
      if (!pill || pill._boundAlignClick) return;
      pill._boundAlignClick = true;
      pill.setAttribute("role", "button");
      const align = () => {
        if (pill.dataset.matchState === "divergent" && this.botState) this.alignReplayToLive();
      };
      pill.addEventListener("click", align);
      pill.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          align();
        }
      });
    },

    updateRulesMatchStatus() {
      const pill = $("cryptoMatchPill");
      if (!pill) return;
      this.bindMatchPill(pill);
      const settings = this.replaySettings();
      const signature = new URLSearchParams(settings).toString();
      if (this.replayConditionSignature !== signature) this.latestReplayConditionResult = null;
      const liveMode = this.botState?.strategy_mode || "grid";
      const liveInterval = this.botState?.strategy_interval || "5m";
      const liveName = this.botState?.strategy_name || this.paradigms[liveMode]?.name || liveMode;
      const currentMode = settings.strategy_mode;
      const currentInterval = settings.interval;
      const isIntervalMatch = currentInterval === liveInterval;
      const isParadigmMatch = currentMode === liveMode;
      const diffs = [];
      if (!this.botState) diffs.push("Live settings unavailable");
      if (!isIntervalMatch) diffs.push(`Interval ${currentInterval} ≠ ${liveInterval}`);
      if (!isParadigmMatch) diffs.push(`Strategy ${currentMode} ≠ ${liveMode}`);
      for (const key of ["use_take_profit", "take_profit_pct", "use_stop_loss", "stop_loss_pct", "use_hourly_hist", "hourly_hist_fast", "hourly_hist_slow", "hourly_hist_signal"]) {
        const saved = this.botState?.strategy_params?.[key] ?? this.botState?.[key] ?? ({use_take_profit:true,take_profit_pct:0.2,use_stop_loss:false,stop_loss_pct:0.2,use_hourly_hist:true,hourly_hist_fast:20,hourly_hist_slow:60,hourly_hist_signal:9}[key]);
        if (settings[key] != null && settings[key] !== saved) diffs.push(`${key}: ${settings[key]} ≠ ${saved}`);
      }
      const parameterKeys = {
        grid: ["entry_z", "exit_z"], custom: ["entry_z", "exit_z"],
        ou_quant: ["entry_z", "exit_z", "ou_halflife_max", "ou_stop_z",
          "ou_min_abs_deviation_pp", "ou_macro_ema_span", "ou_macro_slope_bars",
          "ou_use_entry_z", "ou_use_halflife", "ou_use_min_abs_deviation",
          "ou_use_macro_trend", "ou_use_stop_zone", "ou_use_exit_z"],
        ma_stack: ["ma_stretch_min", "ma_trailing_stop", "min_diff_bars"],
        multi_factor: ["entry_z", "exit_z", "min_consensus_votes"],
        trend_pullback: ["trend_pullback_dist", "trend_tp_dist", "trend_macro_window", "trend_slope_min"],
        ma_proximity: ["ma_direction_period", "ma_accel_period", "ma_accel_min_accel", "use_ma_pivot_7", "use_ma_pivot_24", "use_ma_pivot_60", "use_ma_price_7", "use_ma_price_24", "use_ma_price_60", "use_ma_pivot_slope_fallback", "ma_pivot_lookback", "macd_fast_period", "macd_slow_period", "macd_signal_period", "macd_streak_lookback", "macd_streak_min_samples", "macd_streak_min_percentile", "macd_streak_min_reversal_prob_pct"],
        ma_acceleration: ["ma_accel_period", "ma_accel_min_slope", "ma_accel_min_accel", "ma_max_distance_pct"],
        golden_death_cross: ["fast_ma_period", "slow_ma_period", "min_cross_spread_bps"],
        macd_hist_turn: ["macd_fast_period", "macd_slow_period", "macd_signal_period", "macd_streak_lookback", "macd_streak_min_samples", "macd_streak_min_percentile", "macd_streak_min_reversal_prob_pct"],
        macd_zero_cross: ["macd_fast_period", "macd_slow_period", "macd_signal_period", "macd_streak_lookback", "macd_streak_min_samples", "macd_streak_min_percentile", "macd_streak_min_reversal_prob_pct"],
        macd_reversal: ["macd_fast_period", "macd_slow_period", "macd_signal_period",
          "macd_streak_lookback", "macd_streak_min_samples", "macd_streak_min_percentile", "macd_streak_min_reversal_prob_pct",
          "macro_macd_fast_period", "macro_macd_slow_period", "macro_macd_signal_period",
          "macro_macd_confirm_bars"],
        macd_strength_scaleout: ["macd_fast_period", "macd_slow_period", "macd_signal_period", "macd_strength_min_pct", "macd_first_exit_pct",
          "macd_streak_lookback", "macd_streak_min_samples", "macd_streak_min_percentile", "macd_streak_min_reversal_prob_pct",
          "macro_macd_fast_period", "macro_macd_slow_period", "macro_macd_signal_period",
          "macro_macd_confirm_bars"],
      };
      const liveParams = { use_ma_pivot_direction:false, use_ma_pivot_7:false, use_ma_pivot_24:false, use_ma_pivot_60:false, use_ma_price_7:false, use_ma_price_24:false, use_ma_price_60:false, use_ma_pivot_slope_fallback:true, ma_pivot_period:24, ma_pivot_lookback:120, ...(this.botState || {}), ...(this.botState?.strategy_params || {}) };
      if (isParadigmMatch && currentMode !== "ou_quant" && !["macd_zero_cross", "macd_hist_turn", "ma_proximity"].includes(currentMode)
          && settings.macro_regime_mode !== "macd_hist_accel"
          && settings.macro_ma_period !== Number(liveParams.macro_ma_period ?? 60))
        diffs.push(`Hourly MA ${settings.macro_ma_period} ≠ ${liveParams.macro_ma_period ?? 60}`);
      if (isParadigmMatch) (parameterKeys[currentMode] || []).forEach((key) => {
        const live = liveParams[key];
        if (live == null || !Number.isFinite(Number(live)) || Math.abs(settings[key] - Number(live)) > 1e-9)
          diffs.push(`${key}: ${settings[key]} ≠ ${live ?? "unknown"}`);
      });
      if (isParadigmMatch && ["macd_reversal", "macd_strength_scaleout"].includes(currentMode)) {
        if (String(settings.macro_regime_mode) !== String(liveParams.macro_regime_mode ?? "ma_slope"))
          diffs.push(`Macro regime ${settings.macro_regime_mode} ≠ ${liveParams.macro_regime_mode ?? "ma_slope"}`);
        ["use_macd_signal_negative", "use_macd_hist_negative", "use_macd_hist_reversal",
         "use_macd_signal_positive", "use_macd_hist_positive", "use_macd_hist_reversal_exit",
         "use_macd_signal_streak", "macd_streak_use_timing", "macd_streak_require_turn",
         ...(currentMode === "macd_strength_scaleout" ? ["use_macd_strength", "use_macd_two_stage_exit"] : [])].forEach((key) => {
          const fallback = ["use_macd_signal_streak", "macd_streak_use_timing"].includes(key) ? false : true;
          if (Boolean(settings[key]) !== Boolean(liveParams[key] ?? fallback)) diffs.push(`${key}: paper ≠ live`);
        });
      }
      if (isParadigmMatch && ["macd_zero_cross", "macd_hist_turn"].includes(currentMode)) {
        [...(currentMode === "macd_hist_turn" ? ["use_macd_hist_turn", "use_macd_hist_zone", "use_macd_hist_exit_zone", "use_macd_signal_slope_5m"] : ["use_macd_zero_cross"]), "use_macd_signal_zone", "use_macd_hist_exit"].forEach((key) => {
          if (Boolean(settings[key]) !== Boolean(liveParams[key] ?? (key !== "use_macd_signal_zone"))) diffs.push(`${key}: paper ≠ live`);
        });
        ["use_macd_signal_streak", "macd_streak_use_timing", "macd_streak_require_turn"].forEach((key) => {
          const fallback = key === "macd_streak_require_turn";
          if (Boolean(settings[key]) !== Boolean(liveParams[key] ?? fallback)) diffs.push(`${key}: paper ≠ live`);
        });
      }
      if (isParadigmMatch && currentMode === "ma_proximity") {
        ["use_macd_signal_streak", "macd_streak_use_timing", "macd_streak_require_turn"].forEach((key) => {
          const fallback = key === "macd_streak_require_turn";
          if (Boolean(settings[key]) !== Boolean(liveParams[key] ?? fallback)) diffs.push(`${key}: paper ≠ live`);
        });
      }
      const defaultConditionToggles = {
        use_ma_stretch: true, use_base_spacing: false, use_peak: false,
        use_ma_stack: false, use_ma_stack_1h: true, use_convergence: true, use_dwell: false, use_bottoming: false,
        use_ma_slope: true, use_ma_accel: true, use_ma_pullback: true, use_ma_cross_exit: true,
        use_golden_cross: true, use_death_cross: true, use_cross_spread: true, use_cross_exit: true,
      };
      const sharedRules = window.TerminalCommon.inheritedStrategyConditions(currentMode, "crypto_");
      const rules = sharedRules.map(rule => [rule.suffix, rule.toggle, rule.label]);
      if (currentMode !== "ou_quant" && currentMode !== "ma_stack" && !["macd_zero_cross", "macd_hist_turn", "ma_proximity"].includes(currentMode)) {
        const macroLabel = settings.macro_regime_mode === "macd_hist_accel"
          ? `Wider trend filter · completed ${this.interval} MACD-H(${settings.macro_macd_fast_period}, ${settings.macro_macd_slow_period}, ${settings.macro_macd_signal_period}) zone + slope`
          : settings.macro_regime_mode === "hybrid"
            ? `Wider trend filter · completed ${this.interval} MA${settings.macro_ma_period} slope + MACD-H agree`
            : `Wider trend filter · completed ${this.interval} MA${settings.macro_ma_period} slope`;
        this.setText("valCondEntryMaStack1h", macroLabel);
        const label = lid("rowCondEntryMaStack1h")?.querySelector(".condLabel");
        if (label) label.title = settings.macro_regime_mode === "ma_slope"
          ? `Direction of the completed ${this.interval} moving average; period is adjustable with slider`
          : `Completed ${this.interval} MACD histogram must be negative and rising for long, or positive and falling for short`;
      }
      rules.forEach(([suffix, key, name]) => {
        if (suffix !== "EntryMaStack1h") {
          const rule = sharedRules.find(item => item.suffix === suffix);
          this.setText(`valCond${suffix}`, window.TerminalCommon.inheritedConditionValue(rule, settings, currentMode));
        }
        const input = lid(`chkCond${suffix}`);
        const badge = lid(`badgeCond${suffix}`);
        const liveEnabled = liveParams[key] != null ? Boolean(liveParams[key]) : Boolean(defaultConditionToggles[key]);
        if (input) {
          input.dataset.terminalUnavailable = "false";
          input.disabled = false;
          input.title = `${name} strategy condition`;
        }
        if (badge) {
          const conditionKey = sharedRules.find(rule => rule.suffix === suffix)?.condition;
          const result = this.latestReplayConditionResult;
          const value = result?.latest_conditions?.[conditionKey];
          const state = !settings[key] ? "OFF"
            : value == null ? "N/A" : value ? "PASS" : "WAITING";
          badge.textContent = state;
          badge.className = `condBadge ${state === "PASS" ? "pass" : state === "WAITING" ? "wait" : "neutral"}`;
          badge.title = value == null ? "No completed replay evaluation or open position" :
            `PAPER · ${new Date(Number(result.latest_condition_time) * 1000).toLocaleString()}`;
        }
        if (settings[key] !== liveEnabled)
          diffs.push(`${name} ${settings[key] ? "ON" : "OFF"} (live ${liveEnabled ? "ON" : "OFF"})`);
      });
      if (currentMode === "ma_stack") {
        for (const key of ["use_ma_diff_hook", "use_ma_diff_exit"]) {
          if (settings[key] !== (liveParams[key] !== false)) diffs.push(`${key} differs from saved bot`);
        }
      }
      const matched = diffs.length === 0;
      const canAlign = Boolean(this.botState && parameterKeys[liveMode]
        && (parameterKeys[liveMode] || []).every((key) => liveParams[key] != null));
      const active = Boolean(this.botState?.enabled);
      pill.textContent = matched
        ? `${active ? "●" : "○"} PAPER ALIGNED TO SAVED BOT THRESHOLDS (${liveInterval} · ${liveName})`
        : canAlign ? `▲ PAPER SETTINGS DIFFER (${diffs.join(" · ")}) — Click to align with saved bot thresholds`
          : `▲ PAPER SETTINGS DIFFER (${diffs.join(" · ")}) — Alignment unavailable`;
      pill.title = matched
        ? "Persisted bot thresholds and default replay filters are aligned. Paper fills, costs, and exits can still differ from live execution."
        : canAlign ? "Restore saved bot thresholds and default replay filters, then rerun the paper backtest."
          : "This strategy cannot be aligned exactly, or its saved settings are unavailable.";
      pill.style.cursor = !matched && canAlign ? "pointer" : "default";
      pill.dataset.matchState = !matched && canAlign ? "divergent" : "unavailable";
      pill.setAttribute("aria-disabled", !matched && canAlign ? "false" : "true");
      pill.setAttribute("tabindex", !matched && canAlign ? "0" : "-1");
      const matchButton = $("crypto_btnMatchLiveReplay");
      if (matchButton) {
        matchButton.disabled = matched || !canAlign;
        matchButton.textContent = matched ? "Paper thresholds aligned" : canAlign ? "Align to saved bot thresholds" : "Alignment unavailable";
        matchButton.title = pill.title;
      }
      pill.style.background = matched ? (active ? "#dcfce7" : "#fef3c7") : "#fff7ed";
      pill.style.color = matched ? (active ? "#166534" : "#92400e") : "#c2410c";
      pill.style.borderColor = matched ? (active ? "#86efac" : "#fcd34d") : "#fdba74";
      this.renderReplayConditionStatus(this.latestReplayConditionResult, settings);
      if (this.latestReplayConditionResult || this.replayError) window.TerminalCommon?.settleReplayPlaceholders?.("crypto_");
    },

    renderReplayConditionStatus(result, settings = this.replaySettings()) {
      if (!result && this.replayError) {
        window.TerminalCommon?.renderReplayFailure?.("crypto_", this.replayError);
        return;
      }
      window.TerminalCommon?.renderHourlyHistogram?.("crypto_", "Paper", result?.five_minute_signal_second_diff || result?.hourly_histogram, settings.use_hourly_hist);
      window.TerminalCommon?.renderTakeProfitStatus?.("crypto_", "Paper", result?.take_profit_evaluation, settings.use_take_profit);
      window.TerminalCommon?.renderTakeProfitStatus?.("crypto_", "Paper", result?.stop_loss_evaluation, settings.use_stop_loss === true, "stop_loss");
      if (this.currentParadigm === "ma_proximity") {
        TerminalCommon.renderMaPivotStatus("crypto_", "Paper", result?.latest_evaluation, settings, result?.latest_condition_time);
        window.TerminalCommon?.renderMacdSignalStreakStatus?.("crypto_", "Paper", result?.latest_evaluation, settings, result?.latest_condition_time, this.interval);
      }
      const checks = result?.latest_conditions || {};
      if (this.currentParadigm === "ma_stack") {
        for (const [suffix, key, toggle] of [
          ["DiffHook", "entry_ma_diff_hook", "use_ma_diff_hook"],
          ["DiffExit", "exit_ma_diff_hook", "use_ma_diff_exit"],
        ]) {
          const badge = $(`crypto_maStatus${suffix}`);
          if (!badge) continue;
          const state = !settings[toggle] ? "OFF" : checks[key] == null
            ? (key.startsWith("exit_") ? "N/A" : "UNAVAILABLE") : checks[key] ? "PASS" : "WAITING";
          badge.textContent = state;
          badge.className = `condBadge ${state === "PASS" ? "pass" : state === "WAITING" ? "wait" : "neutral"}`;
          badge.title = `PAPER · MA7 − MA24 · streak ≥ ${settings.min_diff_bars} completed bars`;
        }
        const source = $("crypto_maDiffStatusSource");
        if (source) source.textContent = result?.latest_condition_time
          ? `PAPER · Completed candle ${new Date(Number(result.latest_condition_time) * 1000).toLocaleString()}`
          : "PAPER · Awaiting completed-candle replay";
      }
      if (this.currentParadigm === "ou_quant") {
        const evaluation = result?.latest_evaluation;
        const ouChecks = evaluation?.condition_pass || {};
        const rows = [
          ["EntryZ", "entry_z", "ou_use_entry_z", `|Z| ${Number(evaluation?.z).toFixed(3)} ≥ ${Number(settings.entry_z).toFixed(2)}`],
          ["Halflife", "entry_halflife", "ou_use_halflife", `${Number(evaluation?.half_life_bars).toFixed(1)} ≤ ${(Number(settings.ou_halflife_max) * 4).toFixed(1)} bars`],
          ["MinDeviation", "entry_min_deviation", "ou_use_min_abs_deviation", `${Number(evaluation?.abs_deviation_pp).toFixed(4)} ≥ ${Number(settings.ou_min_abs_deviation_pp).toFixed(2)} pp`],
          ["MacroTrend", "entry_macro_trend", "ou_use_macro_trend", `EMA slope ${evaluation?.macro_ema_slope == null ? "unavailable" : Number(evaluation.macro_ema_slope).toFixed(4)} pp`],
          ["StopZone", "entry_stop_zone", "ou_use_stop_zone", `|Z| ${Number(evaluation?.z).toFixed(3)} < ${Number(settings.ou_stop_z).toFixed(2)}`],
          ["ExitZ", "exit_z", "ou_use_exit_z", `|Z| ${Number(evaluation?.z).toFixed(3)} ≤ ${Number(settings.exit_z).toFixed(2)}`],
          ["EmergencyStop", "exit_emergency_stop", null, `|Z| ${Number(evaluation?.z).toFixed(3)} ≥ ${Number(settings.ou_stop_z).toFixed(2)}`],
        ];
        rows.forEach(([id, key, toggle, detail]) => {
          const badge = $(`crypto_ouStatus${id}`);
          if (!badge) return;
          const enabled = toggle == null || settings[toggle] !== false;
          const available = evaluation && Object.hasOwn(ouChecks, key)
            && (key !== "entry_macro_trend" || evaluation.macro_ema_slope != null);
          const state = !enabled ? "OFF" : !available ? "UNAVAILABLE" : ouChecks[key] ? "PASS" : "WAITING";
          badge.textContent = state;
          badge.className = `condBadge ${state === "PASS" ? "pass" : state === "WAITING" ? "wait" : "neutral"}`;
          badge.title = available ? `PAPER · ${detail}` : "Awaiting completed-candle replay";
        });
        const source = $("crypto_ouStatusSource");
        if (source) source.textContent = evaluation?.time
          ? `PAPER · Completed candle ${new Date(Number(evaluation.time) * 1000).toLocaleString()} · Tab 4 live bot executes deployed strategy`
          : "PAPER · Awaiting completed-candle replay";
        return;
      }
      if (["macd_zero_cross", "macd_hist_turn"].includes(this.currentParadigm)) {
        const evaluation = result?.latest_evaluation;
        const enabled = evaluation?.condition_enabled || {};
        const rows = [
          ...(this.currentParadigm === "macd_hist_turn" ? [
            ["DeltaTurn", "entry_histogram_delta_turn", "Long: previous ΔH ≤ 0 and current ΔH > 0; short: previous ΔH ≥ 0 and current ΔH < 0"],
            ["HistogramZone", "entry_histogram_zone", "H < 0 for long; H > 0 for short"],
            ["SignalSlope5m", "entry_signal_slope_5m", "Completed 5m MACD signal rises for long and falls for short"],
          ] : [
          ["ZeroCross", "entry_histogram_zero_cross", "Completed histogram crossed zero in the candidate direction"],
          ]),
          ["SignalZone", "entry_signal_zone", "Signal line remains on the origin side of zero"],
          ...(this.currentParadigm === "macd_hist_turn" ? [
            ["ExitCross", "exit_histogram_delta_turn", "Exit long on ΔH turning negative; exit short on ΔH turning positive"],
            ["ExitZone", "exit_histogram_zone", "Exit long requires H > 0; exit short requires H < 0"],
          ] : [["ExitCross", "exit_histogram_zero_cross", "Exit long on +→−; exit short on −→+; signal zone and hourly filter do not gate exits"]]),
        ];
        rows.forEach(([id, key, detail]) => {
          const badge = $(`crypto_macdStatus${id}`);
          if (!badge) return;
          const value = checks[key];
          const state = enabled[key] === false ? "OFF" : value == null ? "N/A" : value ? "PASS" : "WAITING";
          badge.textContent = state;
          badge.className = `condBadge ${state === "PASS" ? "pass" : state === "WAITING" ? "wait" : "neutral"}`;
          badge.title = `PAPER · ${detail}`;
        });
        const source = $("crypto_macdStatusSource");
        const candidate = Number(evaluation?.candidate_side) > 0 ? "LONG" : "SHORT";
        const five = result?.five_minute_macd_signal;
        const fiveDetail = this.currentParadigm === "macd_hist_turn" && five?.source_time
          ? ` · completed 5m S ${Number(five.previous_signal).toFixed(6)} → ${Number(five.signal).toFixed(6)} · ${formatKstDateTime(Number(five.source_time) * 1000)}` : "";
        if (source) source.textContent = result?.latest_condition_time
          ? `PAPER · ${candidate} candidate · H ${Number(evaluation?.histogram).toFixed(6)} · ${this.currentParadigm === "macd_hist_turn" ? `ΔH ${Number(evaluation?.previous_histogram_delta).toFixed(6)} → ${Number(evaluation?.histogram_delta).toFixed(6)}` : `signal ${Number(evaluation?.signal).toFixed(6)}`}${fiveDetail} · completed candle ${formatKstDateTime(Number(result.latest_condition_time) * 1000)} · same completed-bar rules deploy live`
          : "PAPER · Awaiting completed-candle replay";
        window.TerminalCommon?.renderMacdSignalStreakStatus?.("crypto_", "Paper", result?.latest_evaluation, settings, result?.latest_condition_time, this.interval);
        return;
      }
      if (["macd_reversal", "macd_strength_scaleout"].includes(this.currentParadigm)) {
        const enabled = result?.latest_evaluation?.condition_enabled || {};
        const regimeMode = result?.latest_evaluation?.macro_regime_mode || settings.macro_regime_mode || "ma_slope";
        const regimeHistogram = Number(result?.latest_evaluation?.macro_histogram);
        const regimeZone = result?.latest_evaluation?.macro_histogram_zone || "UNAVAILABLE";
        const regimeSlope = Number(result?.latest_evaluation?.macro_histogram_slope);
        const regimeName = result?.latest_evaluation?.macro_acceleration_regime || "UNAVAILABLE";
        const macroConditionLabel = $("crypto_macdMacroConditionLabel");
        if (macroConditionLabel) macroConditionLabel.textContent = regimeMode === "macd_hist_accel"
          ? `Entry direction agrees with completed ${this.interval} MACD-H regime`
          : regimeMode === "hybrid"
            ? `Entry direction agrees with both ${this.interval} MA slope and MACD-H regime`
            : `Entry direction agrees with completed ${this.interval} MA slope`;
        const regimeReadout = $("crypto_macroRegimeReadout");
        if (regimeReadout) regimeReadout.textContent = regimeMode === "ma_slope"
          ? `Completed ${this.interval} MA${settings.macro_ma_period} slope`
          : `MACD-H(${settings.macro_macd_fast_period}, ${settings.macro_macd_slow_period}, ${settings.macro_macd_signal_period}) · ${regimeName} · H ${Number.isFinite(regimeHistogram) ? `${regimeHistogram >= 0 ? "+" : ""}${regimeHistogram.toFixed(4)}` : "—"} (${regimeZone.toLowerCase()}) · slope ${Number.isFinite(regimeSlope) ? `${regimeSlope >= 0 ? "+" : ""}${regimeSlope.toFixed(4)}` : "—"} · completed ${this.interval}`;
        const rows = [
          ["EntrySignal", "entry_signal_zone", null, "Directional MACD signal zone"],
          ["EntryHistogram", "entry_histogram_zone", null, "Directional histogram zone"],
          ["EntryReversal", "entry_histogram_reversal", null, "Directional trough/peak reversal"],
          ["Macro", "entry_ma_stack_1h", null, "Configured completed-candle regime aligns with candidate direction"],
          ...(this.currentParadigm === "macd_strength_scaleout" ? [["EntryStrength", "entry_strength", "use_macd_strength", "Configured rebound strength reached"]] : []),
          ["ExitSignal", "exit_signal_zone", null, "Opposite directional MACD signal zone"],
          ["ExitHistogram", "exit_histogram_zone", null, "Opposite directional histogram zone"],
          ["ExitReversal", "exit_histogram_reversal", null, "Opposite directional reversal"],
        ];
        rows.forEach(([id, key, toggle, detail]) => {
          const badge = $(`crypto_macdStatus${id}`);
          if (!badge) return;
          const value = checks[key];
          const state = enabled[key] === false || (toggle && settings[toggle] === false)
            ? "OFF" : value == null ? "N/A" : value ? "PASS" : "WAITING";
          badge.textContent = state;
          badge.className = `condBadge ${state === "PASS" ? "pass" : state === "WAITING" ? "wait" : "neutral"}`;
          badge.title = `PAPER · ${detail}`;
        });
        const source = $("crypto_macdStatusSource");
        const candidate = Number(result?.latest_evaluation?.candidate_side) > 0 ? "LONG" : "SHORT";
        if (source) source.textContent = result?.latest_condition_time
          ? `PAPER · ${candidate} candidate · ${regimeMode === "ma_slope" ? `${this.interval} MA slope` : `${this.interval} MACD-H direction ${regimeName}`} · completed candle ${new Date(Number(result.latest_condition_time) * 1000).toLocaleString()} · same completed-bar rules deploy live`
          : "PAPER · Awaiting completed-candle replay";
        return;
      }
      const panel = $("crypto_replayConditions");
      if (!panel) return;
      const labels = {
        ma_stack: {entry_ma_stack:"Entry · MA7/24/60 stack", entry_stretch:"Entry · MA60 stretch",
          entry_ma_diff_hook:"Entry · MA diff turnaround (hook)",
          entry_ma_stack_1h:"Entry · 1h macro trend alignment",
          exit_ma_cross:"Exit · MA cross", exit_trailing_stop:"Exit · trailing stop", exit_max_dwell:"Exit · 16-bar limit",
          exit_ma_diff_hook:"Exit · MA diff turnaround (hook)"},
        multi_factor: {entry_factor_z:"Entry · Z factor", entry_factor_velocity:"Entry · velocity factor",
          entry_factor_ma:"Entry · MA distance factor", entry_factor_extremum:"Entry · local extremum factor",
          entry_quorum:"Entry · vote quorum", entry_min_z:"Entry · minimum |Z| 0.8",
          entry_ma_stack_1h:"Entry · 1h macro trend alignment",
          exit_consensus:"Exit · consensus drop + 3 bars", exit_convergence:"Exit · Z convergence",
          exit_max_dwell:"Exit · 20-bar limit"},
        trend_pullback: {entry_macro_trend:"Entry · macro trend", entry_ma_stack_1h:"Entry · 1h macro trend alignment",
          entry_pullback:"Entry · pullback distance",
          entry_micro_reversal:"Entry · micro reversal", exit_target:"Exit · target reached",
          exit_opposite_reversal:"Exit · profitable opposite reversal",
          exit_trend_invalidation:"Exit · trend invalidation", exit_stop_or_dwell:"Exit · stop loss / 32-bar limit"},
        ma_proximity: {
          entry_ma_direction_accel: "Entry · Direction SMA acceleration",
          entry_ma_pullback: "Entry · Price below SMA long / above SMA short",
          exit_ma_cross: "Exit · Adverse MA cross",
        },
        ma_acceleration: {
          entry_ma_slope: "Entry · 5m MA Direction (Slope)",
          entry_ma_accel: "Entry · 5m MA Acceleration (Curvature)",
          entry_ma_pullback: "Entry · Price vs MA Pullback",
          entry_ma_stack_1h: "Entry · 1h Macro Trend Alignment",
          exit_ma_cross: "Exit · MA Cross (Mean Reversion)",
        },
        golden_death_cross: {
          entry_golden_cross: "Entry · Golden Cross (Fast > Slow)",
          entry_death_cross: "Entry · Death Cross (Fast < Slow)",
          entry_cross_spread: "Entry · Minimum Cross Spread Gap",
          entry_ma_stack_1h: "Entry · 1h Macro Trend Alignment",
          exit_cross: "Exit · Opposite MA Cross",
          exit_dwell: "Exit · Minimum Dwell Bars",
        },
      }[this.currentParadigm];
      if (!labels) return;
      const heading = document.createElement("strong");
      heading.textContent = result?.latest_condition_time
        ? `PAPER · Conditions at completed candle ${new Date(Number(result.latest_condition_time) * 1000).toLocaleString()}`
        : "PAPER · Awaiting completed-candle replay";
      panel.replaceChildren(heading);
      const groupedPaper = {};
      for (const key of ["entry", "exit"]) {
        const bucket = $("crypto_" + key + "ConditionGroup");
        if (!bucket) continue;
        let list = $("crypto_" + key + "PaperConditions");
        if (!list) { list = document.createElement("div"); list.id = "crypto_" + key + "PaperConditions"; bucket.append(list); }
        list.replaceChildren();
        groupedPaper[key] = list;
      }
      const inlineChecks = new Set(window.TerminalCommon.inheritedStrategyConditions(this.currentParadigm, "crypto_")
        .map(rule => rule.condition));
      Object.entries(labels).forEach(([key, label]) => {
        if (inlineChecks.has(key)) return;
        const row = document.createElement("div");
        row.className = "condRow";
        const name = document.createElement("span");
        name.className = "condLabel";
        name.textContent = label;
        const badge = document.createElement("span");
        const value = checks[key];
        const diffToggle = {entry_ma_diff_hook: "use_ma_diff_hook", exit_ma_diff_hook: "use_ma_diff_exit"}[key];
        const state = diffToggle && !settings[diffToggle] ? "OFF" : value == null ? "N/A" : value ? "PASS" : "WAITING";
        badge.className = `condBadge ${state === "PASS" ? "pass" : state === "WAITING" ? "wait" : "neutral"}`;
        badge.textContent = state;
        badge.title = value == null ? "No open paper position or completed replay evaluation" : "Evaluated by paper replay";
        row.append(name, badge);
        (groupedPaper[key.startsWith("exit_") ? "exit" : "entry"] || panel).append(row);
      });
    },

    renderLiveConditionStatus(bot = this.botState) {
      const panel = $("cryptoLiveConditions");
      if (!panel) return;
      const evaluation = bot?.last_evaluation;
      const time = Number(evaluation?.time);
      const seconds = {"1m":60,"5m":300,"15m":900,"1h":3600,"4h":14400,"1d":86400}[bot?.strategy_interval] || 300;
      const fresh = evaluation?.strategy === bot?.strategy_mode
        && Number.isFinite(time) && time > 0 && Date.now() / 1000 - time <= seconds * 2 + 60;
      const checks = evaluation?.condition_pass || {};
      const heading = document.createElement("strong");
      const candidate = ["macd_reversal", "macd_zero_cross", "macd_strength_scaleout", "macd_hist_turn"].includes(bot?.strategy_mode)
        ? ` · ${Number(evaluation?.candidate_side) > 0 ? "LONG" : "SHORT"} candidate` : "";
      heading.textContent = fresh
        ? `LIVE${bot?.enabled ? "" : " · READ-ONLY (BOT PAUSED)"} · ${bot.strategy_mode}${candidate} conditions at completed candle ${formatKstDateTime(time * 1000)}`
        : `LIVE · ${bot?.strategy_mode || "strategy"} conditions unavailable (paused, stale, or awaiting a completed candle)`;
      panel.replaceChildren(heading);
      window.TerminalCommon?.resetGroupedLiveConditions?.("crypto_", heading.textContent, bot?.strategy_mode === this.currentParadigm);
      if (this.currentParadigm === "ma_proximity" && bot?.strategy_mode === "ma_proximity") TerminalCommon.renderMaPivotStatus("crypto_", "Live", evaluation, {use_ma_pivot_direction:false,use_ma_pivot_7:false,use_ma_pivot_24:false,use_ma_pivot_60:false,use_ma_pivot_slope_fallback:true,...bot,...bot?.strategy_params}, time, fresh && bot?.strategy_mode === "ma_proximity");
      if (["ma_proximity", "macd_reversal", "macd_strength_scaleout", "macd_zero_cross", "macd_hist_turn"].includes(this.currentParadigm)) window.TerminalCommon?.renderMacdSignalStreakStatus?.("crypto_", "Live", fresh && bot?.strategy_mode === this.currentParadigm ? evaluation : null, {...bot,...bot?.strategy_params}, time, bot?.strategy_interval);
      const liveGroups = {};
      if (bot?.strategy_mode === this.currentParadigm) {
        for (const key of ["entry", "exit"]) {
          const group = $("crypto_" + key + "LiveConditions");
          if (group) {
            liveGroups[key] = group;
          }
        }
      }
      const toggleByKey = bot?.strategy_mode === "ou_quant" ? {
        entry_z:"ou_use_entry_z", entry_halflife:"ou_use_halflife",
        entry_min_deviation:"ou_use_min_abs_deviation", entry_macro_trend:"ou_use_macro_trend",
        entry_stop_zone:"ou_use_stop_zone", exit_z:"ou_use_exit_z",
      } : ["ma_acceleration", "ma_proximity"].includes(bot?.strategy_mode) ? {
        entry_ma_direction_accel: "use_ma_slope",
        entry_ma_slope: "use_ma_slope",
        entry_ma_accel: "use_ma_accel",
        entry_ma_pullback: "use_ma_pullback",
        entry_ma_stack_1h: "use_ma_stack_1h",
        exit_ma_cross: "use_ma_cross_exit",
      } : bot?.strategy_mode === "golden_death_cross" ? {
        entry_golden_cross: "use_golden_cross",
        entry_death_cross: "use_death_cross",
        entry_cross_spread: "use_cross_spread",
        entry_ma_stack_1h: "use_ma_stack_1h",
        exit_cross: "use_cross_exit",
        exit_dwell: "use_dwell",
      } : bot?.strategy_mode === "macd_hist_turn" ? {
        entry_histogram_delta_turn: "use_macd_hist_turn",
        entry_histogram_zone: "use_macd_hist_zone",
        entry_signal_slope_5m: "use_macd_signal_slope_5m",
        entry_signal_streak_exhaustion: "use_macd_signal_streak",
        entry_signal_zone: "use_macd_signal_zone",
        exit_histogram_delta_turn: "use_macd_hist_exit",
        exit_histogram_zone: "use_macd_hist_exit_zone",
      } : bot?.strategy_mode === "macd_zero_cross" ? {
        entry_histogram_zero_cross: "use_macd_zero_cross",
        entry_signal_streak_exhaustion: "use_macd_signal_streak",
        entry_signal_zone: "use_macd_signal_zone",
        exit_histogram_zero_cross: "use_macd_hist_exit",
      } : ["macd_reversal", "macd_strength_scaleout"].includes(bot?.strategy_mode) ? {
        entry_signal_zone: null,
        entry_signal_streak_exhaustion: "use_macd_signal_streak",
        entry_histogram_zone: null,
        entry_histogram_reversal: null,
        entry_ma_stack_1h: "use_ma_stack_1h",
        entry_strength: "use_macd_strength",
        exit_signal_zone: null,
        exit_histogram_zone: null,
        exit_histogram_reversal: null,
      } : bot?.strategy_mode === "ma_stack" ? {
        entry_ma_stack: "use_ma_stack",
        entry_ma_diff_hook: "use_ma_diff_hook",
        entry_ma_stack_1h: "use_ma_stack_1h",
        exit_ma_cross: "use_ma_cross_exit",
        exit_ma_diff_hook: "use_ma_diff_exit",
      } : ["grid", "custom"].includes(bot?.strategy_mode) ? {
        entry_z:"use_ma_stretch", entry_spacing:"use_base_spacing", entry_rollover:"use_peak",
        entry_ma_stack:"use_ma_stack", entry_ma_stack_1h:"use_ma_stack_1h", exit_convergence:"use_convergence",
        exit_dwell:"use_dwell", exit_bottoming:"use_bottoming",
      } : {
        entry_ma_stack_1h:"use_ma_stack_1h",
      };
      const keysByMode = {
        grid:["entry_z","entry_spacing","entry_rollover","entry_ma_stack","entry_ma_stack_1h","exit_convergence","exit_dwell","exit_bottoming"],
        custom:["entry_z","entry_spacing","entry_rollover","entry_ma_stack","entry_ma_stack_1h","exit_convergence","exit_dwell","exit_bottoming"],
        ou_quant:["entry_z","entry_halflife","entry_min_deviation","entry_macro_trend","entry_stop_zone","exit_z","exit_emergency_stop"],
        ma_stack:["entry_ma_stack","entry_stretch","entry_ma_diff_hook","entry_ma_stack_1h","exit_ma_cross","exit_trailing_stop","exit_max_dwell","exit_ma_diff_hook"],
        multi_factor:["entry_factor_z","entry_factor_velocity","entry_factor_ma","entry_factor_extremum","entry_quorum","entry_min_z","entry_ma_stack_1h","exit_consensus","exit_convergence","exit_max_dwell"],
        trend_pullback:["entry_macro_trend","entry_ma_stack_1h","entry_pullback","entry_micro_reversal","exit_target","exit_opposite_reversal","exit_trend_invalidation","exit_stop_or_dwell"],
        ma_proximity:["entry_ma_direction_accel","entry_ma_pullback","exit_ma_cross"],
        ma_acceleration:["entry_ma_slope","entry_ma_accel","entry_ma_pullback","entry_ma_stack_1h","exit_ma_cross"],
        golden_death_cross:["entry_golden_cross","entry_death_cross","entry_cross_spread","entry_ma_stack_1h","exit_cross","exit_dwell"],
        macd_hist_turn:["entry_histogram_delta_turn","entry_histogram_zone","entry_signal_slope_5m","entry_signal_zone","entry_signal_streak_exhaustion","exit_histogram_delta_turn","exit_histogram_zone"],
        macd_zero_cross:["entry_histogram_zero_cross","entry_signal_zone","entry_signal_streak_exhaustion","exit_histogram_zero_cross"],
        macd_reversal:["entry_signal_zone","entry_histogram_zone","entry_histogram_reversal","entry_ma_stack_1h","entry_signal_streak_exhaustion","exit_signal_zone","exit_histogram_zone","exit_histogram_reversal"],
        macd_strength_scaleout:["entry_signal_zone","entry_histogram_zone","entry_histogram_reversal","entry_ma_stack_1h","entry_strength","entry_signal_streak_exhaustion","exit_signal_zone","exit_histogram_zone","exit_histogram_reversal"],
      };
      (keysByMode[bot?.strategy_mode] || Object.keys(checks)).forEach((key) => {
        const value = checks[key];
        const conditionEnabled = evaluation?.condition_enabled || {};
        const row = document.createElement("div");
        row.className = "condRow";
        const label = document.createElement("span");
        label.className = "condLabel";
        label.textContent = key === "entry_ma_stack_1h" && ["macd_reversal", "macd_strength_scaleout"].includes(bot?.strategy_mode)
          ? "Entry · wider trend chart regime"
          : key.replace(/^entry_/, "Entry · ").replace(/^exit_/, "Exit · ").replaceAll("_", " ");
        const badge = document.createElement("span");
        const toggle = toggleByKey[key] || window.TerminalCommon?.inheritedStrategyConditions?.(bot?.strategy_mode, "crypto_").find(rule => rule.condition === key)?.toggle;
        const hasPosition = Array.isArray(bot?.tranches) && bot.tranches.length > 0;
        const state = !fresh ? "UNAVAILABLE" : (conditionEnabled[key] === false || (toggle && bot[toggle] === false)) ? "OFF"
          : key.startsWith("exit_") && !hasPosition ? "N/A"
            : value == null ? "UNAVAILABLE" : value ? "PASS" : "WAITING";
        badge.className = `condBadge ${state === "PASS" ? "pass" : state === "WAITING" ? "wait" : "neutral"}`;
        badge.textContent = state;
        const five = evaluation?.five_minute_macd_signal;
        const fiveDetail = key === "entry_signal_slope_5m" && five?.source_time
          ? ` · completed 5m S ${Number(five.previous_signal).toFixed(6)} → ${Number(five.signal).toFixed(6)} · ${formatKstDateTime(Number(five.source_time) * 1000)}` : "";
        badge.title = fresh ? `LIVE · ${new Date(time * 1000).toLocaleString()} · saved bot rules${fiveDetail}`
          : "No current live evaluation";
        row.append(label, badge);
        if (!window.TerminalCommon?.groupedLiveCondition?.("crypto_", key, badge, bot?.strategy_mode, this.currentParadigm))
          (liveGroups[key.startsWith("exit_") ? "exit" : "entry"] || panel).append(row);
      });
    },

    alignReplayToLive() {
      if (!this.botState) return;
      const liveMode = this.botState.strategy_mode || "ou_quant";
      const liveInterval = this.botState.strategy_interval || "5m";
      this._userSelectedParadigm = false;
      if (!this._userSelectedInterval) this.interval = liveInterval;
      ["1m", "5m", "15m", "1h", "4h", "1d"].forEach((v) => {
        const btn = lid(`btnShortInterval${v}`);
        if (btn) btn.classList.toggle("active", v === this.interval);
      });
      if (this.paradigms[liveMode]) {
        this.setParadigm(liveMode);
      }
      const params = { ...this.botState, ...(this.botState.strategy_params || {}) };
      window.TerminalCommon?.alignHourlyHistogram?.("crypto_", this.botState);
      window.TerminalCommon?.alignNetExitControls?.("crypto_", params);

      const macroPeriod = lid("macroMaPeriod");
      if (macroPeriod) { macroPeriod.value = String(params.macro_ma_period ?? 60); delete macroPeriod.dataset.userEdited; }
      if (liveMode === "grid") {
        this.gridReplayEntryZ = Number(params.entry_z);
        this.gridReplayExitZ = Number(params.exit_z);
        if ($("crypto_gridReplayEntryZ")) $("crypto_gridReplayEntryZ").value = String(this.gridReplayEntryZ);
        if ($("crypto_gridReplayExitZ")) $("crypto_gridReplayExitZ").value = String(this.gridReplayExitZ);
      }
      if (liveMode === "custom") {
        [["crypto_inpCustomEntryZ", "entry_z"], ["crypto_inpCustomExitZ", "exit_z"]].forEach(([id, key]) => {
          const input = $(id);
          if (input && params[key] != null) {
            input.value = String(params[key]);
            input._userModified = false;
          }
        });
      }
      const defaultConditionToggles = {
        use_ma_stretch: true, use_base_spacing: false, use_peak: false,
        use_ma_stack: false, use_ma_stack_1h: true, use_convergence: true, use_dwell: false, use_bottoming: false,
        use_ma_slope: true, use_ma_accel: true, use_ma_pullback: true, use_ma_cross_exit: true,
      };
      const filterKeys = liveMode === "golden_death_cross" ? {
        chkCondEntryMaStretch: "use_golden_cross",
        chkCondEntryBase: "use_death_cross",
        chkCondEntryPeak: "use_cross_spread",
        chkCondEntryMaStack5m: "use_ma_stack",
        chkCondEntryMaStack1h: "use_ma_stack_1h",
        chkCondExitConvergence: "use_cross_exit",
        chkCondExitDwell: "use_dwell",
        chkCondExitBottoming: "use_bottoming",
      } : ["ma_acceleration", "ma_proximity"].includes(liveMode) ? {
        chkCondEntryMaStretch: "use_ma_slope",
        chkCondEntryBase: "use_ma_accel",
        chkCondEntryPeak: "use_ma_pullback",
        chkCondEntryMaStack5m: "use_ma_stack",
        chkCondEntryMaStack1h: "use_ma_stack_1h",
        chkCondExitConvergence: "use_ma_cross_exit",
        chkCondExitDwell: "use_dwell",
        chkCondExitBottoming: "use_bottoming",
      } : {
        chkCondEntryMaStretch: "use_ma_stretch",
        chkCondEntryBase: "use_base_spacing",
        chkCondEntryPeak: "use_peak",
        chkCondEntryMaStack5m: "use_ma_stack",
        chkCondEntryMaStack1h: "use_ma_stack_1h",
        chkCondExitConvergence: "use_convergence",
        chkCondExitDwell: "use_dwell",
        chkCondExitBottoming: "use_bottoming",
      };
      Object.entries(filterKeys).forEach(([id, key]) => {
        const input = lid(id);
        const liveVal = params[key] != null ? Boolean(params[key]) : Boolean(defaultConditionToggles[key]);
        if (input) {
          input.checked = liveVal;
          delete input.dataset.unsaved;
        }
      });
      if (liveMode === "ou_quant") {
        const ouControls = {
          ou_halflife_max: "crypto_ouHalflifeMax",
          ou_stop_z: "crypto_ouStopZ",
          ou_min_abs_deviation_pp: "crypto_ouMinDeviation",
          ou_macro_ema_span: "crypto_ouMacroSpan",
          ou_macro_slope_bars: "crypto_ouMacroSlopeBars",
          ou_use_entry_z: "crypto_ouUseEntryZ",
          ou_use_halflife: "crypto_ouUseHalflife",
          ou_use_min_abs_deviation: "crypto_ouUseMinDeviation",
          ou_use_macro_trend: "crypto_ouUseMacroTrend",
          ou_use_stop_zone: "crypto_ouUseStopZone",
          ou_use_exit_z: "crypto_ouUseExitZ",
        };
        Object.entries(ouControls).forEach(([key, id]) => {
          const input = $(id);
          if (!input || params[key] == null) return;
          if (input.type === "checkbox") input.checked = Boolean(params[key]);
          else input.value = String(params[key]);
          delete input.dataset.unsaved;
        });
        const inpEntry = $("crypto_inpOuEntryZ");
        const rangeEntry = $("crypto_rangeOuEntryZ");
        const badgeEntry = $("crypto_valOuEntryZBadge");
        if (params.entry_z != null) {
          const val = Number(params.entry_z).toFixed(2);
          if (inpEntry) { inpEntry.value = val; inpEntry._userModified = false; }
          if (rangeEntry) rangeEntry.value = val;
          if (badgeEntry) badgeEntry.textContent = `≥ ${val}σ`;
        }
        const inpExit = $("crypto_inpOuExitZ");
        const rangeExit = $("crypto_rangeOuExitZ");
        const badgeExit = $("crypto_valOuExitZBadge");
        if (params.exit_z != null) {
          const val = Number(params.exit_z).toFixed(2);
          if (inpExit) { inpExit.value = val; inpExit._userModified = false; }
          if (rangeExit) rangeExit.value = val;
          if (badgeExit) badgeExit.textContent = `≤ ${val}σ`;
        }
      }
      if (liveMode === "ma_stack") {
        for (const [id, key] of [["crypto_maUseDiffHook", "use_ma_diff_hook"], ["crypto_maUseDiffExit", "use_ma_diff_exit"]]) {
          if ($(id)) {
            $(id).checked = params[key] !== false;
            delete $(id).dataset.unsaved;
          }
        }
        if (params.ma_stretch_min != null && $("crypto_inpMaStretchMin")) {
          $("crypto_inpMaStretchMin").value = String(params.ma_stretch_min);
          $("crypto_inpMaStretchMin")._userModified = false;
        }
        if (params.ma_trailing_stop != null && $("crypto_inpMaTrailingStop")) {
          $("crypto_inpMaTrailingStop").value = String(params.ma_trailing_stop);
          $("crypto_inpMaTrailingStop")._userModified = false;
        }
        if (params.min_diff_bars != null && $("crypto_inpMaMinDiffBars")) {
          $("crypto_inpMaMinDiffBars").value = String(params.min_diff_bars);
          $("crypto_inpMaMinDiffBars")._userModified = false;
        }
      }
      if (liveMode === "multi_factor") {
        if (params.min_consensus_votes != null && $("crypto_selFactorQuorum")) {
          $("crypto_selFactorQuorum").value = String(params.min_consensus_votes);
          $("crypto_selFactorQuorum")._userModified = false;
        }
      }
      if (liveMode === "trend_pullback") {
        [["crypto_inpTrendPullbackDist", "trend_pullback_dist"],
         ["crypto_inpTrendTpDist", "trend_tp_dist"],
         ["crypto_inpTrendMacroWindow", "trend_macro_window"]].forEach(([id, key]) => {
          const input = $(id);
          if (input && params[key] != null) {
            input.value = String(params[key]);
            input._userModified = false;
          }
        });
      }
      if (liveMode === "ma_proximity") TerminalCommon.syncMaPivotControls("crypto_", this.botState, true);
      if (["ma_acceleration", "ma_proximity"].includes(liveMode)) {
        [["crypto_inpMaAccelPeriod", "ma_accel_period"],
         ["crypto_inpMaAccelMinSlope", "ma_accel_min_slope"],
         ["crypto_inpMaMaxDistance", "ma_max_distance_pct"],
         ["crypto_inpMaDirectionPeriod", "ma_direction_period"],
         ["crypto_inpMaAccelMinAccel", "ma_accel_min_accel"]].forEach(([id, key]) => {
          const input = $(id);
          if (input && params[key] != null) {
            input.value = String(params[key]);
            input._userModified = false;
          }
        });
      }
      if (liveMode === "ma_proximity") {
        const controls = {
          macd_fast_period: "crypto_macdFastPeriod", macd_slow_period: "crypto_macdSlowPeriod", macd_signal_period: "crypto_macdSignalPeriod",
          use_macd_signal_streak: "crypto_macdUseSignalStreak", macd_streak_use_timing: "crypto_macdStreakUseTiming", macd_streak_lookback: "crypto_macdStreakLookback",
          macd_streak_min_samples: "crypto_macdStreakMinSamples", macd_streak_min_percentile: "crypto_macdStreakMinPercentile",
          macd_streak_min_reversal_prob_pct: "crypto_macdStreakMinReversalProb", macd_streak_require_turn: "crypto_macdStreakRequireTurn",
        };
        Object.entries(controls).forEach(([key, id]) => {
          const input = $(id);
          if (!input || params[key] == null) return;
          if (typeof params[key] === "boolean") input.checked = params[key];
          else input.value = String(params[key]);
          input._userModified = false;
        });
      }
      if (liveMode === "golden_death_cross") {
        [["crypto_inpCrossFastPeriod", "fast_ma_period"],
         ["crypto_inpCrossSlowPeriod", "slow_ma_period"],
         ["crypto_inpCrossMinSpreadBps", "min_cross_spread_bps"]].forEach(([id, key]) => {
          const input = $(id);
          if (input && params[key] != null) {
            input.value = String(params[key]);
            input._userModified = false;
          }
        });
      }
      if (["macd_zero_cross", "macd_hist_turn"].includes(liveMode)) {
        const controls = {
          macd_fast_period: "crypto_macdFastPeriod",
          macd_slow_period: "crypto_macdSlowPeriod",
          macd_signal_period: "crypto_macdSignalPeriod",
          use_macd_hist_turn: "crypto_macdTurnUseTurn",
          use_macd_hist_zone: "crypto_macdTurnUseZone",
          use_macd_signal_slope_5m: "crypto_macdTurnUseSignalSlope5m",
          use_macd_zero_cross: "crypto_macdZeroUseCross",
          use_macd_signal_zone: "crypto_macdZeroUseSignalZone",
          use_macd_hist_exit: "crypto_macdZeroUseExitCross",
          use_macd_hist_exit_zone: "crypto_macdTurnUseExitZone",
          use_macd_signal_streak: "crypto_macdUseSignalStreak",
          macd_streak_use_timing: "crypto_macdStreakUseTiming",
          macd_streak_lookback: "crypto_macdStreakLookback",
          macd_streak_min_samples: "crypto_macdStreakMinSamples",
          macd_streak_min_percentile: "crypto_macdStreakMinPercentile",
          macd_streak_min_reversal_prob_pct: "crypto_macdStreakMinReversalProb",
          macd_streak_require_turn: "crypto_macdStreakRequireTurn",
        };
        Object.entries(controls).forEach(([key, id]) => {
          const input = $(id);
          if (!input || params[key] == null) return;
          if (typeof params[key] === "boolean") input.checked = params[key];
          else input.value = String(params[key]);
          input._userModified = false;
        });
      }
      if (["macd_reversal", "macd_strength_scaleout"].includes(liveMode)) {
        const controls = {
          macd_fast_period: "crypto_macdFastPeriod",
          macd_slow_period: "crypto_macdSlowPeriod",
          macd_signal_period: "crypto_macdSignalPeriod",
          use_macd_signal_negative: "crypto_macdUseEntrySignalNegative",
          use_macd_hist_negative: "crypto_macdUseEntryHistogramNegative",
          use_macd_hist_reversal: "crypto_macdUseEntryReversal",
          use_macd_signal_positive: "crypto_macdUseExitSignalPositive",
          use_macd_hist_positive: "crypto_macdUseExitHistogramPositive",
          use_macd_hist_reversal_exit: "crypto_macdUseExitReversal",
          use_macd_strength: "crypto_macdUseStrength",
          macd_strength_min_pct: "crypto_macdStrengthPct",
          use_macd_two_stage_exit: "crypto_macdUseTwoStageExit",
          macd_first_exit_pct: "crypto_macdFirstExitPct",
          use_macd_signal_streak: "crypto_macdUseSignalStreak",
          macd_streak_use_timing: "crypto_macdStreakUseTiming",
          macd_streak_lookback: "crypto_macdStreakLookback",
          macd_streak_min_samples: "crypto_macdStreakMinSamples",
          macd_streak_min_percentile: "crypto_macdStreakMinPercentile",
          macd_streak_min_reversal_prob_pct: "crypto_macdStreakMinReversalProb",
          macd_streak_require_turn: "crypto_macdStreakRequireTurn",
          macro_regime_mode: "crypto_macroRegimeMode",
          macro_macd_fast_period: "crypto_macroMacdFastPeriod",
          macro_macd_slow_period: "crypto_macroMacdSlowPeriod",
          macro_macd_signal_period: "crypto_macroMacdSignalPeriod",
          macro_macd_confirm_bars: "crypto_macroMacdConfirmBars",
        };
        Object.entries(controls).forEach(([key, id]) => {
          const input = $(id);
          if (!input || params[key] == null) return;
          if (typeof params[key] === "boolean") input.checked = params[key];
          else input.value = String(params[key]);
          input._userModified = false;
        });
        const macroMode = String(params.macro_regime_mode || "ma_slope");
        if ($("crypto_macroUseMa")) $("crypto_macroUseMa").checked = macroMode !== "macd_hist_accel";
        if ($("crypto_macroUseMacd")) $("crypto_macroUseMacd").checked = macroMode !== "ma_slope";
      }
      if (["macd_zero_cross", "macd_reversal", "macd_strength_scaleout", "macd_hist_turn"].includes(liveMode)) {
        this.updateMaAndDiffs(this.bars);
      }
      this.updateRulesMatchStatus();
      if (this.bars && this.bars.length) {
        this.runBacktestIfChanged();
      }
    },

    clearEntryTrend() {
      this.entryTrendResult = null;
      this.trendRanges = [];
      const layer = $("cryptoTrendBandLayer");
      if (layer) layer.style.opacity = "1";
      this.renderTrendRanges();
    },

    setEntryTrendLoading() {
      const layer = $("cryptoTrendBandLayer");
      if (layer) layer.style.opacity = "1";
      this.renderTrendRanges();
    },

    calculateTrendRanges(bars) {
      const points = new Map((this.entryTrendResult?.points || []).map(point => [Number(point.time), point]));
      return bars.flatMap((bar, index) => {
        const point = points.get(Number(bar.time));
        return point ? [{ ...point, index }] : [];
      });
    },

    hourlyEntryRegimeActive() {
      return this.entryTrendResult?.enabled === true
        && String(this.entryTrendResult?.basis || "").includes("completed 5m MACD signal Δ²S");
    },

    activeEntryRegimePoints() {
      if (!this.hourlyEntryRegimeActive()) return this._currentMacd?.signal || [];
      return (this.entryTrendResult?.points || []).map((point) => ({
        time: point.time,
        value: point.signal_second_difference != null && Number.isFinite(Number(point.signal_second_difference))
          ? Number(point.signal_second_difference) : NaN,
      }));
    },

    applyEntryTrend(result) {
      this.entryTrendResult = result || null;
      const macroPeriod = lid("macroMaPeriod");
      if (macroPeriod) macroPeriod.disabled = ["ou_quant", "ma_stack"].includes(this.currentParadigm);
      this.trendRanges = this.calculateTrendRanges(this.bars || []);
      const legend = $("cryptoEntryTrendLegend");
      const layer = $("cryptoTrendBandLayer");
      if (layer) layer.style.opacity = "1";
      const latest = result?.points?.at(-1);
      if (legend) legend.textContent = result
        ? `PAPER ENTRY FILTER ${result.enabled ? "ON" : "OFF"} · ${result.source} · ${result.basis} · ${latest?.direction || "UNAVAILABLE"}`
        : "PAPER ENTRY TREND · unavailable";
      this.renderTrendRanges();
    },

    alignChartOverlay(layer) {
      // Chart coordinates start at the plot, after the left price scale if present.
      let left = 0;
      try {
        const scale = this.chart?.priceScale?.("left");
        if (scale && typeof scale.width === "function") {
          left = Number(scale.width()) || 0;
        }
      } catch (_) {
        left = 0;
      }
      const width = Number(this.chart?.timeScale?.().width()) || 0;
      layer.style.left = `${left}px`;
      layer.style.right = "auto";
      layer.style.width = `${width}px`;
      return width;
    },

    renderTrendRanges() {
      const layer = $("cryptoTrendBandLayer");
      const host = lid("shortTermSpreadChartHost");
      if (!layer || !host || !this.chart) return;
      layer.innerHTML = "";
      const hourlyGate = this.hourlyEntryRegimeActive();
      const entryRuleEnabled = $("crypto_macdUseSignalStreak")?.checked === true;
      const regimePoints = this.activeEntryRegimePoints();
      const ariaLabel = hourlyGate
        ? "Completed 5-minute MACD signal second-difference entry spectrum. Green permits long, red permits short, and deeper color means stronger acceleration."
        : "MACD signal sign regimes. Green above zero, red below zero.";
      TerminalCommon.renderMacdSignalRegimes("crypto_", host, this.chart, regimePoints, {
        layer,
        summary: false,
        ariaLabel,
        spectrum: hourlyGate,
      });
      TerminalCommon.renderMacdSignalRegimes("crypto_", lid("shortTermAssetHost"), this.assetChart, regimePoints, {
        summary: hourlyGate ? false : undefined,
        ariaLabel,
        spectrum: hourlyGate,
      });
      if (hourlyGate) {
        const summary = $("crypto_macdSignalRegimeSummary");
        const current = [...regimePoints].reverse().find((point) => Number.isFinite(Number(point?.value)));
        if (summary) {
          const formatted = Number.isFinite(Number(current?.value))
            ? `${Number(current.value) >= 0 ? "+" : ""}${Number(current.value).toFixed(5)}` : "—";
          summary.textContent = Number(current?.value) > 0
            ? `5m MACD Δ²S ${formatted} · LONG only`
            : Number(current?.value) < 0 ? `5m MACD Δ²S ${formatted} · SHORT only` : "5m MACD Δ²S —";
          summary.style.color = Number(current?.value) > 0 ? "#15803d" : Number(current?.value) < 0 ? "#b91c1c" : "#64748b";
          summary.title = "Completed 5-minute MACD signal second difference currently governing entry direction";
        }
      }
      const legend = $("cryptoEntryTrendLegend");
      if (legend) legend.textContent = hourlyGate
        ? "5M MACD Δ²S SPECTRUM · pale weak · red short · green long"
        : entryRuleEnabled
        ? "MACD REGIME · ENTRY ON · red short · green long"
        : "MACD REGIME · DISPLAY ONLY · entry rule off";
    },

    syncMacroRegimeControlsFromBot(bot) {
      if (!bot || !["macd_reversal", "macd_strength_scaleout"].includes(bot.strategy_mode)
          || !["macd_reversal", "macd_strength_scaleout"].includes(this.currentParadigm)) return false;
      const live = { ...bot, ...(bot.strategy_params || {}) };
      const mode = ["ma_slope", "macd_hist_accel", "hybrid"].includes(live.macro_regime_mode)
        ? live.macro_regime_mode : "ma_slope";
      const maPeriod = Number(live.macro_ma_period ?? 60);
      const fastPeriod = Number(live.macro_macd_fast_period ?? 12);
      const desired = [
        ["crypto_macroRegimeMode", mode],
        ["crypto_macroMaPeriodSlider", String(maPeriod)],
        ["crypto_macroMacdFastPeriod", String(fastPeriod)],
        ["crypto_macroMacdSlowPeriod", String(Number(live.macro_macd_slow_period ?? 26))],
        ["crypto_macroMacdSignalPeriod", String(Number(live.macro_macd_signal_period ?? 9))],
        ["crypto_macroMacdConfirmBars", String(Number(live.macro_macd_confirm_bars ?? 1))],
      ];
      const controls = desired.map(([id]) => $(id)).filter(Boolean);
      if (controls.some((control) => control.dataset?.unsaved === "true")) return false;
      let changed = false;
      desired.forEach(([id, value]) => {
        const control = $(id);
        if (control && String(control.value) !== value) {
          control.value = value;
          changed = true;
        }
      });
      if ($("crypto_macroUseMa")) $("crypto_macroUseMa").checked = mode !== "macd_hist_accel";
      if ($("crypto_macroUseMacd")) $("crypto_macroUseMacd").checked = mode !== "ma_slope";
      setMaPeriodSelectValue($("crypto_macroMaPeriod"), maPeriod);
      if (!changed) return false;
      const liveInterval = bot.strategy_interval || "5m";
      const macroLabel = mode === "macd_hist_accel"
        ? `Wider trend filter · completed ${liveInterval} MACD-H(${fastPeriod}, ${Number(live.macro_macd_slow_period ?? 26)}, ${Number(live.macro_macd_signal_period ?? 9)}) zone + slope`
        : mode === "hybrid"
          ? `Wider trend filter · completed ${liveInterval} MA${maPeriod} slope + MACD-H agree`
          : `Wider trend filter · completed ${liveInterval} MA${maPeriod} slope`;
      this.setText("valCondEntryMaStack1h", macroLabel);
      this.setText("macdMacroConditionLabel", mode === "macd_hist_accel"
        ? `Entry direction agrees with completed ${liveInterval} MACD-H regime`
        : mode === "hybrid"
          ? `Entry direction agrees with both ${liveInterval} MA slope and MACD-H regime`
          : `Entry direction agrees with completed ${liveInterval} MA slope`);
      this.setText("macroRegimeReadout", mode === "ma_slope"
        ? `Saved live · completed ${liveInterval} MA${maPeriod} slope · updating replay…`
        : `Saved live · completed ${liveInterval} MACD-H(${fastPeriod}, ${Number(live.macro_macd_slow_period ?? 26)}, ${Number(live.macro_macd_signal_period ?? 9)}) · updating replay…`);
      if (this.initialized) this.requestBacktest();
      return true;
    },

    updateBotStatus(bot, venue) {
      if (!bot) return;
      const macroPeriod = lid("macroMaPeriod");
      if (macroPeriod && !macroPeriod.dataset.userEdited) macroPeriod.value = String(bot.strategy_params?.macro_ma_period ?? bot.macro_ma_period ?? 60);
      this.syncMacroRegimeControlsFromBot(bot);
      bot = this.retainVerifiedRealizedSnapshot(bot);
      this.botState = bot;
      window.TerminalCommon?.syncHourlyHistogram?.("crypto_", bot);
      window.TerminalCommon?.renderHourlyHistogram?.("crypto_", "Live", bot.five_minute_signal_second_diff || bot.hourly_histogram, bot.use_hourly_hist);
      this.syncMacdDraftControls(bot);
      window.TerminalCommon?.renderTakeProfitStatus?.("crypto_", "Live", bot.take_profit_evaluation, bot.use_take_profit);
      window.TerminalCommon?.renderTakeProfitStatus?.("crypto_", "Live", bot.stop_loss_evaluation, bot.use_stop_loss === true, "stop_loss");
      window.TerminalCommon?.syncSingleLegDirectionControl("crypto_", bot?.entry_direction_mode);
      const isEnabled = Boolean(bot?.enabled);
      const symbol = bot?.selected_symbol || this.selectedSymbol || "BTCUSDT";
      const venuePositions = Array.isArray(venue?.positions) ? venue.positions : (Array.isArray(this.venuePositions) ? this.venuePositions : []);
      const venuePos = venuePositions.find(p => p.symbol === symbol);
      const venueAmt = Math.abs(Number(venuePos?.positionAmt || venuePos?.position_amt || venuePos?.size || 0));
      const tranches = Array.isArray(bot?.tranches) ? bot.tranches : [];
      const expectedAmt = Math.abs(tranches.reduce((sum, t) => sum + (Number(t.qty) || 0) * (Number(t.side) || 1), 0));
      const hasMismatch = Math.abs(venueAmt - expectedAmt) > 1e-6;
      const isRecovery = Boolean(bot?.recovery_required || (hasMismatch && !isEnabled) || (bot?.blocked_reason && bot.blocked_reason.toLowerCase().includes("reconcil")));
      const reconcileButton = $("crypto_btnReconcileBot");
      if (reconcileButton) reconcileButton.style.display = isRecovery ? "inline-flex" : "none";
      // The EC2 bot is shared across browsers; per-browser localStorage is not
      // authoritative. Reconcile the visible execution mode to persisted server
      // state so a fresh profile/session cannot look like paper mode while the
      // real background bot is enabled (or vice versa).
      const authoritativeMode = isEnabled ? "live" : (this.mode === "live" ? "paper" : this.mode);
      if (authoritativeMode !== this.mode) {
        this.mode = authoritativeMode;
        safeStorage.setItem("skhynix_crypto_mode", authoritativeMode);
        this.applyMode(authoritativeMode, false);
      }
      const isBlocked = Boolean(bot?.execution_blocked);
      const blockedReason = bot?.blocked_reason || bot?.last_error || "";
      const toggle = lid("chkAutoPeriodic48h");
      if (toggle) {
        toggle.checked = isEnabled;
      }
      const liveStartAccess = window.TerminalCommon?.syncLiveToggleAvailability?.("crypto_", venue, bot, {
        halted: isRecovery,
      });
      const banner = lid("autoTradeMasterBanner");
      const pulseEl = lid("autoTradePulseIndicator");
      const titleEl = lid("lblAutoTradeStateTitle");
      const badge = lid("badgeAutoPeriodicStatus");
      const headingEl = lid("lblAutoTradeStatusHeading");
      const detailEl = lid("lblAutoTradeStatusDetail");
      const isKo = window.currentLang === "ko";

      if (banner) banner.classList.remove("active", "recovery", "blocked");
      if (pulseEl) pulseEl.className = "autoTradePulseIndicator";
      if (badge) badge.classList.remove("active", "recovery", "blocked");

      if (isRecovery) {
        if (banner) banner.classList.add("recovery");
        if (pulseEl) pulseEl.className = "autoTradePulseIndicator recovery";
        if (titleEl) titleEl.textContent = isKo ? "⚠️ 그리드 봇: 복구 필요" : "⚠️ INSTITUTIONAL GRID BOT: ARMED";
        if (badge) {
          badge.style.display = "inline-flex";
          badge.className = "badgeAutoPeriodicStatus recovery";
          badge.textContent = isKo ? "⚠ 복구 대기" : "⚠ RECOVERY REQUIRED";
          badge.style.background = "#fee2e2";
          badge.style.color = "#991b1b";
        }
        if (headingEl) headingEl.textContent = isKo ? "그리드 봇: 복구/동기화 대기" : "BOT: RECONCILIATION REQUIRED";
        if (detailEl) detailEl.textContent = blockedReason || (hasMismatch ? (isKo ? `거래소 포지션(${venueAmt} ${symbol})과 봇 포지션(${expectedAmt} ${symbol})이 일치하지 않습니다. 복구 동기화 또는 청산 후 시작하세요.` : `Exchange position (${venueAmt} ${symbol}) differs from bot's inventory (${expectedAmt} ${symbol}); reconcile or flatten required.`) : "Check pending orders & exchange position before execution resumes");
      } else if (isEnabled && isBlocked) {
        if (banner) banner.classList.add("recovery");
        if (pulseEl) pulseEl.className = "autoTradePulseIndicator blocked";
        if (titleEl) titleEl.textContent = isKo ? "⚡ 그리드 봇: 가동 대기" : "⚡ INSTITUTIONAL GRID BOT: ARMED";
        if (badge) {
          badge.style.display = "inline-flex";
          badge.className = "badgeAutoPeriodicStatus blocked";
          badge.textContent = isKo ? "● 차단됨" : "● BLOCKED";
          badge.style.background = "#fef3c7";
          badge.style.color = "#92400e";
        }
        if (headingEl) headingEl.textContent = "EC2 DAEMON: ARMED (BLOCKED)";
        if (detailEl) detailEl.textContent = blockedReason || "Order execution temporarily blocked by safeguards";
      } else if (isEnabled) {
        if (banner) banner.classList.add("active");
        if (pulseEl) pulseEl.className = "autoTradePulseIndicator active";
        if (titleEl) titleEl.textContent = isKo ? "⚡ 그리드 봇: 실시간 가동 중" : "⚡ INSTITUTIONAL GRID BOT: ACTIVE";
        if (badge) {
          badge.style.display = "inline-flex";
          badge.className = "badgeAutoPeriodicStatus active";
          badge.textContent = isKo ? "● 실시간 봇 가동 중" : "● EC2 LIVE BOT ACTIVE";
          badge.style.background = "#dcfce7";
          badge.style.color = "#166534";
        }
        if (headingEl) headingEl.textContent = "EC2 DAEMON: ACTIVE";
        if (detailEl) detailEl.textContent = isKo ? "바이낸스 선물 단일 종목 자동매매 가동 중" : "Single-leg Binance Futures bot running on EC2";
      } else {
        if (pulseEl) pulseEl.className = "autoTradePulseIndicator paused";
        if (titleEl) titleEl.textContent = isKo ? "○ 그리드 봇: 대기 (일시정지)" : "○ INSTITUTIONAL GRID BOT: PAUSED";
        if (badge) {
          badge.style.display = "inline-flex";
          badge.className = "badgeAutoPeriodicStatus";
          badge.textContent = "○ EC2 BOT PAUSED";
          badge.style.background = "#f1f5f9";
          badge.style.color = "#475569";
        }
        if (headingEl) headingEl.textContent = "EC2 DAEMON: STANDBY";
        if (detailEl) detailEl.textContent = isKo
          ? "실계좌를 확인한 뒤 자동매매를 요청하세요. EC2가 시작 전에 최신 안전 검사를 수행합니다."
          : (liveStartAccess?.detail || "Review the real account, then enable automatic trading. EC2 revalidates safety before arming.");
      }

      let bannerActions = lid("autoTradeBannerRecoveryActions");
      if (!bannerActions && banner) {
        bannerActions = document.createElement("div");
        bannerActions.id = "crypto_autoTradeBannerRecoveryActions";
        bannerActions.style.cssText = "display:none;align-items:center;gap:8px;margin-top:8px;flex-wrap:wrap;";
        bannerActions.innerHTML = `
          <button id="crypto_btnBannerReconcile" type="button" class="terminal-action-control" style="height:28px;padding:0 12px;background:#b45309;color:#fff;border:none;border-radius:6px;font-size:11px;font-weight:800;cursor:pointer;display:inline-flex;align-items:center;gap:4px;">
            <span>⚡</span> <span>${isKo ? "거래소 상태 동기화 (복구)" : "Reconcile Bot State"}</span>
          </button>
          <button id="crypto_btnBannerFlatten" type="button" class="terminal-action-control" style="height:28px;padding:0 12px;background:#dc2626;color:#fff;border:none;border-radius:6px;font-size:11px;font-weight:800;cursor:pointer;display:inline-flex;align-items:center;gap:4px;">
            <span>🚨</span> <span>${isKo ? "거래소 포지션 긴급 청산" : "Emergency Flatten Live Position"}</span>
          </button>
        `;
        const bannerInfo = banner.querySelector(".autoTradeBannerInfo");
        if (bannerInfo) bannerInfo.appendChild(bannerActions);
        else banner.appendChild(bannerActions);

        bannerActions.querySelector("#crypto_btnBannerReconcile")?.addEventListener("click", () => this.reconcileLiveBot());
        bannerActions.querySelector("#crypto_btnBannerFlatten")?.addEventListener("click", () => this.emergencyFlatten());
      }
      if (bannerActions) {
        bannerActions.style.display = isRecovery ? "flex" : "none";
      }

      const stratMode = bot?.strategy_mode || "grid";
      const stratName = bot?.strategy_name || this.paradigms[stratMode]?.name || "Dynamic Grid";
      const stratInterval = bot?.strategy_interval || "5m";
      const stratShort = stratMode === "grid" ? "GRID" : (stratMode === "ou_quant" ? "OU" : stratName.toUpperCase().slice(0, 8));

      // Sync Tab 3 Top Nav Pill
      const navLighterPill = $("navCryptoLivePill");
      if (navLighterPill) {
        navLighterPill.className = "navLivePill";
        if (isRecovery) {
          navLighterPill.classList.add("recovery");
          navLighterPill.textContent = "⚠ RECOVERY";
        } else if (isEnabled && isBlocked) {
          navLighterPill.classList.add("blocked");
          navLighterPill.textContent = `● ${stratShort} BLOCKED`;
        } else if (isEnabled) {
          navLighterPill.classList.add("active");
          navLighterPill.textContent = `● ${stratShort} AUTO ON`;
        } else {
          navLighterPill.classList.add("paused");
          navLighterPill.textContent = `○ ${stratShort} PAUSED`;
        }
      }

      const liveBtn = lid("modeLive");
      if (liveBtn) liveBtn.classList.toggle("botActiveLive", isEnabled);

      this.setText("lblDaemonLatency", isEnabled ? "Binance Crypto Bot: Running on EC2" : "Binance Crypto Bot: Paused");
      this.setText("lblDaemonStats", bot?.last_evaluation ? `Z ${Number(bot.last_evaluation.z || 0).toFixed(2)} · ${tranches.length}/${this.entryCountLabel(bot?.max_tranches)} safe tranches` : "Awaiting first closed-bar evaluation");
      const rulesPanel = $("cryptoLiveRulesPanel");
      if (rulesPanel) {
        rulesPanel.style.borderColor = isEnabled ? "#059669" : "#94a3b8";
        rulesPanel.style.background = isEnabled ? "#ecfdf5" : "#f8fafc";
      }
      const rulesState = $("cryptoLiveRulesState");
      if (rulesState) {
        rulesState.textContent = isEnabled ? "● REAL BOT ACTIVE" : "○ REAL BOT PAUSED";
        rulesState.style.background = isEnabled ? "#dcfce7" : "#e2e8f0";
        rulesState.style.color = isEnabled ? "#166534" : "#475569";
      }
      const writeRule = (id, value) => { const element = $(id); if (element) element.textContent = value; };
      writeRule("cryptoLiveEngine", `${stratName} (${stratInterval})`);
      const enginePill = $("crypto_liveBotEnginePill");
      if (enginePill) enginePill.textContent = `${isEnabled ? "ACTIVE" : "SAVED / PAUSED"}: ${stratName.toUpperCase()}`;
      const navLiveBadge = $("crypto_liveBotStrategyBadge");
      if (navLiveBadge) {
        navLiveBadge.style.display = "inline-block";
        navLiveBadge.textContent = `${isEnabled ? "● ACTIVE" : "○ PAUSED"} BOT: ${stratName.toUpperCase()} (${stratInterval})`;
      }
      this.updateDeployButtonState();
      this.applyExecutionLock();
      if (!this._userSelectedParadigm && stratMode && this.currentParadigm !== stratMode && this.paradigms[stratMode]) {
        this.setParadigm(stratMode);
      }
      this.setText("valDeployedEngine", `Live ${stratName} signal on completed candles`);
      const guard = lid("hedgedControllerCard")?.querySelector(".zeroLossInvariantBanner");
      if (guard) {
        guard.querySelector("strong").textContent = `Live ${stratName} execution rules`;
        const guardBadge = guard.querySelector("span[style*='background: #16a34a']");
        if (guardBadge) guardBadge.textContent = stratMode.toUpperCase();
        guard.querySelector("p").textContent = `The live bot executes ${stratName} signals on completed candles and verifies the executable quote before order entry. Exchange validity, available margin, a selected-contract 1x equity cap, and order reconciliation are execution safeguards.`;
      }
      this.setText("valDeployedInterval", `${stratInterval} completed candles`);
      this.setText("valDeployedEdge", `Entry |Z| ≥ ${Number(bot?.entry_z ?? 1.4).toFixed(2)}`);
      this.setText("valDeployedMinProfit", `Exit |Z| ≤ ${Number(bot?.exit_z ?? 0.2).toFixed(2)}`);

      writeRule("cryptoLiveEntryZ", Number(bot?.entry_z ?? 1.4).toFixed(2));
      writeRule("cryptoLiveExitZ", Number(bot?.exit_z ?? 0.2).toFixed(2));
      [["crypto_inputLiveGridEntryZ", bot?.entry_z], ["crypto_inputLiveGridExitZ", bot?.exit_z],
        ["crypto_inputLiveMaxSpread", bot?.max_book_spread_bps]].forEach(([id, value]) => {
        const input = $(id);
        if (input && value != null && document.activeElement !== input && input.dataset.unsaved !== "true") input.value = String(value);
      });
      const countControl = lid("inputLiveMaxTranches");
      if (countControl && bot?.max_tranches !== undefined && document.activeElement !== countControl && countControl.dataset.unsaved !== "true") {
        countControl.value = bot.max_tranches === null ? "unlimited" : String(bot.max_tranches);
      }

      if (bot?.strategy_mode === this.currentParadigm) {
        window.TerminalCommon.syncInheritedConditionControls("crypto_", this.currentParadigm, bot);
        if (this.currentParadigm === "ma_proximity") TerminalCommon.syncMaPivotControls("crypto_", bot);
      }
      const liveEntryZ = Number(bot?.entry_z ?? 1.4);
      const liveExitZ = Number(bot?.exit_z ?? 0.2);
      const ouEntryInp = $("crypto_inpOuEntryZ");
      const ouExitInp = $("crypto_inpOuExitZ");
      const ouEntryRange = $("crypto_rangeOuEntryZ");
      const ouExitRange = $("crypto_rangeOuExitZ");
      const ouEntryBadge = $("crypto_valOuEntryZBadge");
      const ouExitBadge = $("crypto_valOuExitZBadge");
      if (ouEntryInp && !ouEntryInp._userModified) {
        ouEntryInp.value = liveEntryZ.toFixed(2);
        if (ouEntryRange) ouEntryRange.value = liveEntryZ.toFixed(2);
        if (ouEntryBadge) ouEntryBadge.textContent = `≥ ${liveEntryZ.toFixed(2)}σ`;
      }
      if (ouExitInp && !ouExitInp._userModified) {
        ouExitInp.value = liveExitZ.toFixed(2);
        if (ouExitRange) ouExitRange.value = liveExitZ.toFixed(2);
        if (ouExitBadge) ouExitBadge.textContent = `≤ ${liveExitZ.toFixed(2)}σ`;
      }
      const configuredAdrNotional = Number(bot?.notional_usd ?? 50);
      const liveRatio = Number(bot?.last_evaluation?.ratio || this.currentRatio || 0);
      const estimatedPairGross = configuredAdrNotional;
      writeRule("cryptoLiveNotional", configuredAdrNotional.toFixed(0));
      writeRule("cryptoLivePairGross", estimatedPairGross.toFixed(2));
      const capacity = bot?.risk_capacity || {};
      writeRule("cryptoLiveMaxTranches", `${capacity.active_tranches ?? tranches.length}/${this.entryCountLabel(capacity.max_tranches !== undefined ? capacity.max_tranches : bot?.max_tranches)} campaign slots`);
      writeRule("cryptoLiveMaxSpread", Number(bot?.max_book_spread_bps ?? 45).toFixed(0));
      const cooldownSeconds = Math.max(6, Number(bot?.min_seconds_between_orders ?? 300));
      const tradeRate = Math.max(0.2, Math.min(10, 60 / cooldownSeconds));
      const tradeRateText = this.formatTradeRate(tradeRate);
      writeRule("cryptoLiveCooldown", `Current: ${tradeRateText} single-leg orders/min · ${Math.round(cooldownSeconds)}s minimum · unlock required`);
      writeRule("cryptoLiveEvaluation", bot?.last_evaluation
        ? `Z ${Number(bot.last_evaluation.z || 0).toFixed(3)} · price ${this.formatCryptoPrice(Number(bot.last_evaluation.ratio || 0))} · mean ${this.formatCryptoPrice(Number(bot.last_evaluation.mean || 0))}`
        : "Awaiting completed bar");
      const liveEval = bot?.last_evaluation;
      const evaluatedAt = Number(liveEval?.time);
      const intervalSeconds = {"1m":60,"5m":300,"15m":900,"1h":3600,"4h":14400,"1d":86400}[bot?.strategy_interval] || 300;
      const fresh = isEnabled && liveEval?.strategy === "grid" && Number.isFinite(evaluatedAt)
        && evaluatedAt > 0 && Date.now() / 1000 - evaluatedAt <= intervalSeconds * 2 + 60;
      [["crypto_liveEntryVerdict", Number(bot?.entry_z), true],
        ["crypto_liveExitVerdict", Number(bot?.exit_z), false]].forEach(([id, threshold, isEntry]) => {
        const badge = $(id);
        if (!badge) return;
        const z = Number(liveEval?.signal_z ?? liveEval?.z);
        const hasPosition = tranches.length > 0;
        const state = !fresh ? "UNAVAILABLE" : !isEntry && !hasPosition ? "N/A"
          : !Number.isFinite(z) || !Number.isFinite(threshold) ? "UNAVAILABLE"
            : (isEntry ? Math.abs(z) >= threshold : Math.abs(z) <= threshold) ? "PASS" : "WAITING";
        badge.textContent = state;
        badge.className = `condBadge ${state === "PASS" ? "pass" : state === "WAITING" ? "wait" : "neutral"}`;
        badge.title = fresh ? `LIVE · completed candle ${new Date(evaluatedAt * 1000).toLocaleString()} · |Z| ${Math.abs(z).toFixed(3)} ${isEntry ? "≥" : "≤"} ${threshold.toFixed(2)}`
          : "LIVE · Paused, stale, or missing completed-candle evaluation";
      });
      ["cryptoLiveGridEntryRule", "cryptoLiveGridExitRule"].forEach((id) => {
        const row = $(id);
        if (row) row.style.display = bot?.strategy_mode === "grid" ? "" : "none";
      });
      this.renderLiveConditionStatus(bot);
      const notionalInput = lid("inputOrderNotional");
      if (notionalInput && document.activeElement !== notionalInput) {
        notionalInput.value = String(bot?.notional_usd || 25);
        notionalInput.min = "10"; notionalInput.max = "500"; notionalInput.step = "5";
      }
      const isInteractingMult = (Date.now() - (this.lastUserMultiplierUpdate || 0) < 5000);
      if (!isInteractingMult && bot?.long_multiplier != null) {
        const lm = parseFloat(bot.long_multiplier);
        if (Number.isFinite(lm) && lm >= 0.1) {
          const inp = lid("inputCryptoLongMultiplier");
          const rng = lid("rangeCryptoLongMultiplier");
          if (inp && document.activeElement !== inp && document.activeElement !== rng) inp.value = lm.toFixed(2);
          if (rng && document.activeElement !== rng && document.activeElement !== inp) rng.value = Math.min(5.0, Math.max(1.0, lm)).toFixed(2);
          const badge = lid("badgeCryptoLongMultiplier");
          if (badge) badge.textContent = `${lm.toFixed(2)}×`;
        }
      }
      if (!isInteractingMult && bot?.short_multiplier != null) {
        const sm = parseFloat(bot.short_multiplier);
        if (Number.isFinite(sm) && sm >= 0.1) {
          const inp = lid("inputCryptoShortMultiplier");
          const rng = lid("rangeCryptoShortMultiplier");
          if (inp && document.activeElement !== inp && document.activeElement !== rng) inp.value = sm.toFixed(2);
          if (rng && document.activeElement !== rng && document.activeElement !== inp) rng.value = Math.min(5.0, Math.max(1.0, sm)).toFixed(2);
          const badge = lid("badgeCryptoShortMultiplier");
          if (badge) badge.textContent = `${sm.toFixed(2)}×`;
        }
      }
      this.renderCryptoNotionals();
      const tradeRateInput = lid("inputLiveTradeRate");
      if (tradeRateInput && document.activeElement !== tradeRateInput) {
        tradeRateInput.value = String(Math.round(tradeRate * 5) / 5);
      }
      this.renderTradeRatePreview();
      this.setText("valDeployedSpeed", `${tradeRateText} single-leg orders/min (${Math.round(cooldownSeconds)}s minimum)`);
      const engineCondition = lid("rowCondEntryEngine")?.querySelector(".condLabel");
      if (engineCondition) engineCondition.textContent = `9. ${stratName} State & ${tradeRateText}/min Rate Limit`;
      this.setText("valCritRetainedCore", `${tranches.length} bot-owned single-leg tranche${tranches.length === 1 ? "" : "s"}`);
      if (bot?.last_error) {
        this.setText("lblHedgedSyncBadge", isEnabled
          ? `BOT ACTIVE · AUTO-RETRYING: ${bot.last_error}`
          : `BOT PAUSED: ${bot.last_error}`);
      }
      this.updateRulesMatchStatus();
      this.updateLeverageMetrics();
    },

    updateLeverageMetrics() {
      const riskCapacity = this.botState?.risk_capacity || {};
      const levCap = Number(riskCapacity.gross_leverage_cap || 1.0);
      let grossNotional = 0;
      let collateral = 0;
      let adrQty = 0;
      let domesticQty = 0;
      let adrNotional = 0;
      let domesticNotional = 0;
      let tranchesCount = 0;
      let maxTranches = 5;

      const hasLiveExposure = (this.livePositions || []).some((pos) => Math.abs(Number(pos.position_amt ?? pos.size ?? 0)) > 1e-6);
      if (this.mode === "live" || Boolean(this.botState?.enabled) || hasLiveExposure) {
        collateral = this.liveVenue?.collateral != null ? Number(this.liveVenue.collateral) : 0;
        const positions = Array.isArray(this.livePositions) ? this.livePositions : [];
        positions.forEach((pos) => {
          const rawSize = Number(pos.position_amt ?? pos.size ?? 0);
          const size = Math.abs(rawSize);
          const price = Number(pos.avg_entry_price || pos.entry_price || pos.price || 0);
          const positionValue = Math.abs(Number(pos.notional || 0));
          const notional = positionValue > 0 ? positionValue : (size * price);
          grossNotional += notional;

          adrQty += size;
          adrNotional += notional;
        });

        const validTranches = (this.botState?.tranches || []).filter((t) => Number(t.qty) > 0);
        tranchesCount = validTranches.length;
        maxTranches = (this.botState?.max_tranches === null ? Infinity : Number(this.botState?.max_tranches ?? 5));

        // Fallback to tranche notional if livePositions hasn't returned yet or is zero
        if (grossNotional === 0 && tranchesCount > 0) {
          const singleLeg = Number(this.botState?.notional_usd || 25);
          const ratio = Number(this.botState?.last_evaluation?.ratio || this.currentRatio || 0);
          grossNotional = tranchesCount * singleLeg;
        }
      } else {
        collateral = 10000.0;
        tranchesCount = this.entries.length;
        maxTranches = 8;
        grossNotional = this.entries.reduce((sum, entry) => sum + (Number(entry.notional) || 0), 0);
      }

      const grossLev = collateral > 0 ? (grossNotional / collateral) : 0;
      const isLiveAccount = this.mode === "live" || Boolean(this.botState?.enabled) || hasLiveExposure;
      const venueGross = this.liveVenue?.selected_gross_notional ?? this.liveVenue?.account_gross_notional;
      const accountGross = isLiveAccount && Number.isFinite(Number(venueGross))
        ? Number(venueGross) : grossNotional;
      const dynamicCapUsd = collateral * levCap;
      const headroomUsd = Math.max(0, dynamicCapUsd - accountGross);
      const freeMarginUsd = isLiveAccount
        ? Number(this.liveVenue?.available_margin ?? 0)
        : Math.max(0, collateral - (grossNotional / levCap));
      const nextOrderUsd = Number(this.orderNotional() || 25);
      const projectedGross = accountGross + nextOrderUsd;
      const projectedLeverage = collateral > 0 ? projectedGross / collateral : Infinity;
      const hasLeverage = projectedLeverage <= levCap;
      const netDeltaUsd = grossNotional;
      const netShares = adrQty;
      const loss10 = grossNotional * 0.10;
      const maxDiv = grossNotional > 0 ? ((collateral / grossNotional) * 100) : 999;
      const utilPct = Math.min(100, Math.max(0, (grossLev / levCap) * 100));

      // 1. Gross Leverage Card
      this.setText("valHedgedLeverage", `${grossLev.toFixed(2)}x`);
      const levEl = lid("valHedgedLeverage");
      if (levEl) {
        levEl.style.color = grossLev > levCap ? "#dc2626" : (grossLev > levCap * 0.75 ? "#d97706" : "#0284c7");
      }
      this.setText("valHedgedNotional", `Selected contract size: $${grossNotional.toFixed(2)} USDT`);
      this.setText("valDeployedMaxLeverage", `Selected contract ≤ ${levCap.toFixed(1)}x Futures equity`);
      this.setText("valMarginRisk", `${grossLev.toFixed(2)}x / ${levCap.toFixed(1)}x cap`);

      // 2. Telemetry Cards
      this.setText("valHedgedDelta", `$${Math.abs(netDeltaUsd).toFixed(2)}`);
      this.setText("valHedgedNetDeltaSubtitle", tranchesCount > 0
        ? `${netShares.toFixed(4)} selected-contract units · no hedge leg`
        : "Single-leg exposure · no hedge leg");
      this.setText("valHedgedLoss10", `-$${loss10.toFixed(2)} USDT`);
      this.setText("valHedgedMaxDiv", maxDiv >= 900 ? "+∞ % pts" : `+${maxDiv.toFixed(1)}% pts`);

      // 3. BTCUSDT Shares Exposure Bar
      this.setText("pillAdrShares", `Selected contract: ${adrQty.toFixed(4)} units`);
      this.setText("pillStockShares", "Hedge leg: none");
      this.setText("pillNetShares", `Open units: ${netShares.toFixed(4)}`);

      // 4. Sizing Progress Bar & Utilization
      const capacityBlock = riskCapacity.blocked_reason === "CAMPAIGN_CAPACITY"
        ? ` · ENTRY BLOCKED: ${tranchesCount}/${Number.isFinite(maxTranches) ? maxTranches : "Unlimited"} slot hard cap`
        : "";
      this.setText("lblTranchePct", `${utilPct.toFixed(1)}% (${grossLev.toFixed(2)}x / ${levCap.toFixed(1)}x)${capacityBlock}`);
      const progressBar = lid("barTrancheProgress");
      if (progressBar) {
        progressBar.style.width = `${utilPct.toFixed(1)}%`;
      }

      // 5. Conditions & Criteria Checklist
      this.setText("valCondEntryLeverage", `${Number.isFinite(projectedLeverage) ? projectedLeverage.toFixed(2) : "—"}x projected ≤ ${levCap.toFixed(1)}x`);
      const chkLev = lid("chkCondEntryLeverage");
      if (chkLev) chkLev.checked = hasLeverage;
      const badgeLev = lid("badgeCondEntryLeverage");
      if (badgeLev) {
        badgeLev.textContent = hasLeverage ? "PASS" : "LEV CAP";
        badgeLev.className = hasLeverage ? "condBadge pass" : "condBadge fail";
        badgeLev.style.background = hasLeverage ? "#dcfce7" : "#fee2e2";
        badgeLev.style.color = hasLeverage ? "#166534" : "#dc2626";
      }

      const remCapacity = Math.max(0, maxTranches - tranchesCount);
      const hasCapacity = tranchesCount < maxTranches;
      this.setText("valCritRemainingTranches", Number.isFinite(maxTranches)
        ? `${remCapacity} / ${maxTranches} ${isLiveAccount ? "COUNT" : "PAPER"} SLOTS LEFT`
        : "UNLIMITED COUNT · RISK LIMITS APPLY");
      this.setText("valCondEntryCapacity", `${tranchesCount} / ${Number.isFinite(maxTranches) ? maxTranches : "Unlimited"} (${Number.isFinite(remCapacity) ? `${remCapacity} Left` : "leverage/margin limits apply"})`);
      const chkCap = lid("chkCondEntryCapacity");
      if (chkCap) chkCap.checked = hasCapacity;
      const badgeCap = lid("badgeCondEntryCapacity");
      if (badgeCap) {
        badgeCap.textContent = hasCapacity ? "PASS" : "MAX CAP";
        badgeCap.className = hasCapacity ? "condBadge pass" : "condBadge fail";
        badgeCap.style.background = hasCapacity ? "#dcfce7" : "#fee2e2";
        badgeCap.style.color = hasCapacity ? "#166534" : "#dc2626";
      }

      const riskMarginLeverage = Number(riskCapacity.margin_leverage_assumption || 10);
      const riskMarginMultiplier = Number(riskCapacity.margin_buffer_multiplier || 1.25);
      const minimumMargin = Number(riskCapacity.min_margin_buffer_usd || 2.50);
      const reqMarginPerTranche = Math.max(minimumMargin, nextOrderUsd / riskMarginLeverage * riskMarginMultiplier);
      const hasMargin = freeMarginUsd >= reqMarginPerTranche;
      const stressMovePct = Number(riskCapacity.stress_move_pct || 10);
      const stressBudgetPct = Number(riskCapacity.stress_loss_budget_pct_equity || 10);
      const projectedLossUsd = projectedGross * stressMovePct / 100;
      const projectedLossEquityPct = collateral > 0 ? projectedLossUsd / collateral * 100 : 0;
      this.setText("LiveRiskBudget", collateral > 0
        ? `Next $${nextOrderUsd.toFixed(2)} → ${projectedLeverage.toFixed(2)}x account gross; ${stressMovePct.toFixed(0)}% adverse move ≈ −$${projectedLossUsd.toFixed(2)} (${projectedLossEquityPct.toFixed(1)}% of equity, limit ${stressBudgetPct.toFixed(0)}%). Buffered 10× margin estimate: $${reqMarginPerTranche.toFixed(2)}. Pre-rounding estimate.`
        : "Account equity unavailable");
      this.setText("valCondEntryMargin", `$${freeMarginUsd.toFixed(2)} ≥ $${reqMarginPerTranche.toFixed(2)}`);
      const chkMargin = lid("chkCondEntryMargin");
      if (chkMargin) chkMargin.checked = hasMargin;
      const badgeMargin = lid("badgeCondEntryMargin");
      if (badgeMargin) {
        badgeMargin.textContent = hasMargin ? "PASS" : "LOW MARGIN";
        badgeMargin.className = hasMargin ? "condBadge pass" : "condBadge fail";
        badgeMargin.style.background = hasMargin ? "#dcfce7" : "#fee2e2";
        badgeMargin.style.color = hasMargin ? "#166534" : "#dc2626";
      }

      // 6. Leverage & Capacity Breakdown Section
      this.setText("valCritGrossLev", `${grossLev.toFixed(2)}x / ${levCap.toFixed(1)}x`);
      const capLabel = lid("valCritGrossCap")?.parentElement;
      if (capLabel) capLabel.firstChild.textContent = (this.mode === "paper" && !this.botState?.enabled)
        ? "Paper cap: " : "Selected-contract cap: ";
      this.setText("valCritGrossCap", `$${dynamicCapUsd.toFixed(2)} (${levCap.toFixed(1)}x)`);
      this.setText("valCritGrossHeadroom", `$${headroomUsd.toFixed(2)} free`);
      this.setText("valAvailMargin", this.liveVenue?.available_margin != null
        ? `$${Number(this.liveVenue.available_margin).toFixed(2)}` : "—");
    },

    async toggleLiveBot(enabled) {
      const toggle = lid("chkAutoPeriodic48h");
      if (window.terminalLockManager?.isLocked) {
        if (toggle) toggle.checked = !enabled;
        const isKo = window.currentLang === "ko";
        window.showToast?.(
          isKo ? "🔒 읽기 전용 모드에서는 자동 매매 설정을 변경할 수 없습니다." : "🔒 Cannot toggle auto-trading in read-only mode.",
          "warn"
        );
        window.terminalLockManager?.openPasswordModal?.();
        return false;
      }
      try {
        if (enabled) {
          if (this.selectedSymbol !== this.botState?.selected_symbol) {
            throw new Error("Save the selected symbol to the live bot before enabling orders.");
          }
          const notional = Math.max(10, Math.min(500, Number(lid("inputOrderNotional")?.value || 25)));
          const tradeRate = this.tradeRatePerMinute();
          const cooldownSeconds = this.cooldownSecondsForTradeRate(tradeRate);
          const symbol = this.botState?.selected_symbol || this.selectedSymbol || "BTCUSDT";
          const confirmed = window.confirm(`Enable REAL Binance Futures trading on EC2?\n\nContract: ${symbol}\nStrategy: ${this.botState?.strategy_mode || "grid"} on completed ${this.botState?.strategy_interval || "5m"} bars\nOrder target: $${notional.toFixed(0)} single-leg, up to ${this.entryCountLabel()} tranches\nRate: up to ${this.formatTradeRate(tradeRate)} orders/min (${cooldownSeconds}s minimum)\n\nOrders can start after the next completed bar. No hedge leg is placed.`);
          if (!confirmed) { if (toggle) toggle.checked = false; return false; }
          await apiPost("/api/crypto/bot/config", { notional_usd: notional, min_seconds_between_orders: cooldownSeconds });
        }
        const data = await apiPost("/api/crypto/bot/toggle", { enabled, confirm_live_trading: enabled });
        if (data?.bot) {
          this.updateBotStatus(data.bot, { execution_enabled: true });
        }
        return Boolean(data?.success);
      } catch (error) {
        if (toggle) toggle.checked = Boolean(this.botState?.enabled);
        window.alert(error.message);
        return false;
      }
    },

    formatTradeRate(rate) {
      const rounded = Math.round(Number(rate) * 5) / 5;
      return Number.isInteger(rounded) ? rounded.toFixed(0) : rounded.toFixed(1);
    },

    tradeRatePerMinute() {
      const input = lid("inputLiveTradeRate");
      const fallback = 60 / Math.max(6, Number(this.botState?.min_seconds_between_orders || 300));
      const raw = Number(input?.value || fallback);
      const rate = Math.max(0.2, Math.min(10, Math.round((Number.isFinite(raw) ? raw : 0.2) * 5) / 5));
      if (input) input.value = String(rate);
      return rate;
    },

    cooldownSecondsForTradeRate(rate) {
      return Math.max(6, Math.round(60 / Math.max(0.2, Number(rate) || 0.2)));
    },

    renderTradeRatePreview() {
      const rate = this.tradeRatePerMinute();
      const output = $("cryptoLiveTradeRateValue");
      if (output) output.textContent = `${this.formatTradeRate(rate)}/min`;
    },

    async saveLiveBotRate() {
      if (window.terminalLockManager?.isLocked) {
        window.showToast?.("🔒 Terminal is in read-only mode. Unlock using the slide switch at the top.", "warn");
        window.terminalLockManager?.openPasswordModal?.();
        return false;
      }
      const button = lid("btnSaveLiveCooldown");
      const tradeRate = this.tradeRatePerMinute();
      const cooldownSeconds = this.cooldownSecondsForTradeRate(tradeRate);
      if (button) button.disabled = true;
      try {
        const data = await apiPost("/api/crypto/bot/config", { min_seconds_between_orders: cooldownSeconds });
        if (data?.bot) this.updateBotStatus(data.bot, this.liveVenue || { execution_enabled: true });
        window.showToast?.(`Live bot rate saved: ${this.formatTradeRate(tradeRate)} single-leg orders/min (${cooldownSeconds}s minimum).`, "success");
        return true;
      } catch (error) {
        window.alert(error.message);
        return false;
      } finally {
        if (button) button.disabled = false;
      }
    },

    async refreshChart() {
      this.ensureChart();
      this.resize();
      if (!this.chart || !this.series) return;
      const interval = this.interval;
      const sym = this.selectedSymbol || "BTCUSDT";
      const request = this.chartRequest = (this.chartRequest || 0) + 1;
      let data = null;
      try {
        data = await api(`/api/crypto/candles?symbol=${encodeURIComponent(sym)}&interval=${interval}&limit=500`);
      } catch (_) {
        data = null;
      }
      if (!data || !data.success || !data.bars || !data.bars.length) {
        try {
          data = await api(`/api/crypto/price?symbol=${encodeURIComponent(sym)}&interval=${interval}&limit=500`);
        } catch (_) {
          data = null;
        }
      }
      if (interval !== this.interval || request !== this.chartRequest) return;
      if (!data || !data.success || !data.bars || !data.bars.length) {
        if (!this.bars || !this.bars.length) {
          setTimeout(() => {
            if (!this.bars || !this.bars.length) this.refreshChart();
          }, 2500);
        }
        return;
      }
      const oldestNewTime = data.bars[0]?.time;
      const prependedOlder = (this.chartInterval === interval && oldestNewTime != null)
        ? (this.bars || []).filter((b) => b.time < oldestNewTime)
        : [];
      const mergedBars = [...prependedOlder, ...data.bars];
      const previousBars = this.bars;
      const range = this.chartInterval === interval
        ? StrategyExecutionChartController.preserveRange(this.chartSync?.getRange() || this.chart.timeScale().getVisibleLogicalRange(), previousBars, mergedBars)
        : null;
      this.chartSync?.pause();
      try {
        this.currentRatio = Number(mergedBars[mergedBars.length - 1].value);
        this.bars = mergedBars;
        if (typeof TerminalCommon !== "undefined") {
          TerminalCommon.setCachedCandles(`crypto_candles_${sym}_${interval}`, mergedBars);
        }
        this.trendRanges = this.calculateTrendRanges(mergedBars);
        this.series.setData(mergedBars.map((bar) => ({ time: bar.time, value: bar.value })));

        this.updateMaAndDiffs(mergedBars);

        const firstBarTime = Number(mergedBars[0]?.time);
        const lastBarTime = Number(mergedBars.at(-1)?.time);
        const intervalSec = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}[interval] || 300;
        this.actualMarkers = Array.isArray(data.markers) ? data.markers
          .filter((marker) => Number(marker.time) >= (firstBarTime - intervalSec) && Number(marker.time) <= (lastBarTime + intervalSec * 2))
          .map((marker) => {
            const isEntry = marker.is_entry !== false;
            const isShort = marker.direction ? marker.direction === "short" : (isEntry ? (marker.side < 0) : (marker.side > 0));
            const isSell = isShort === isEntry;
            const markerColor = isSell ? "#dc2626" : "#16a34a";
            const markerShape = isEntry ? "arrowRight" : "arrowLeft";
            return {
              time: safeAlignTime(mergedBars, Number(marker.time)),
              rawTime: Number(marker.time),
              position: marker.position || (isSell ? "aboveBar" : "belowBar"),
              color: marker.color || (isSell ? "rgba(220, 38, 38, 0.70)" : "rgba(22, 163, 74, 0.85)"),
              activeColor: marker.activeColor || markerColor,
              shape: markerShape,
              text: "",
              hoverText: marker.hoverText || marker.text || "Actual",
              source: "actual",
              hypothetical: false,
              is_entry: isEntry,
              is_exit: !isEntry,
              direction: isShort ? "short" : "long",
              entry_price: marker.entry_price || marker.ratio || marker.value,
              exit_price: marker.exit_price || (isEntry ? null : (marker.ratio || marker.value)),
              ratio: marker.ratio || marker.value,
              pnl: marker.pnl,
              pnl_pct: marker.pnl_pct,
              pnl_authoritative: Boolean(marker.pnl_authoritative),
              gross_pnl_usd: marker.gross_pnl_usd,
              round_trip_fee_usd: marker.round_trip_fee_usd,
              pairKey: marker.pairKey || null,
            };
          }) : [];
        this.renderMarkers();
        this.renderCurrentPositionReferenceLines();
        const viewport = range || StrategyExecutionChartController.initialRange(mergedBars.length, 48);
        if (this.chartSync) this.chartSync.setRange(viewport);
        else this.chart.timeScale().setVisibleLogicalRange(viewport);
        this.chartInterval = interval;
        window.requestAnimationFrame(() => this.renderTrendRanges());
        this.setText("valShortTermCurrentPrice", this.formatCryptoPrice(this.currentRatio));
        ["1m", "5m", "15m", "1h", "4h", "1d"].forEach((value) => {
          const button = lid(`btnShortInterval${value}`);
          if (button) button.classList.toggle("active", value === this.interval);
        });
        this.updateGridLadderData();
        this.runBacktestIfChanged();
        setTimeout(() => {
          if (!this._historyExhausted && !this._loadingOlderBars && (!this.bars || this.bars.length <= 500)) {
            this.loadOlderBars(500);
          }
        }, 1200);
      } finally { this.chartSync?.resume(); }
    },

    markerTimeAtParam(param) {
      if (!param) return null;
      if (param.time) {
        const direct = (this.rawExecutionMarkers || []).find((m) => m.time === param.time && this.isTradeMarkerVisible(m));
        if (direct) return direct.time;
      }
      if (param.point) {
        return this.executionMarkerTimeAtX(param.point.x);
      }
      return null;
    },

    executionMarkerTimeAtX(mouseX) {
      if (!this.executionChartController || !this.chart) return null;
      return this.executionChartController.executionTimeAtX(mouseX, {
        timeScale: this.chart.timeScale(),
        hostWidth: lid("shortTermSpreadChartHost")?.clientWidth || 0,
      });
    },

    isTradeMarkerVisible(marker) {
      return this.executionChartController ? this.executionChartController.isVisible(marker) : true;
    },

    onChartClick(param) {
      this.selectedExecutionMarkerTime = null;
      this.selectedExecutionMarkerKey = null;
      this.selectedPairKey = null;
      this.updateMarkerState(null);
      this.renderTradeTriangles();
    },

    executionMarkersAtTime(time) {
      if (time == null) return [];
      return (this.rawExecutionMarkers || [])
        .filter((marker) => marker.time === time && this.isTradeMarkerVisible(marker));
    },

    selectedExecutionMarker() {
      if (!this.selectedExecutionMarkerKey) return null;
      return (this.rawExecutionMarkers || [])
        .find((marker) => marker.markerKey === this.selectedExecutionMarkerKey && this.isTradeMarkerVisible(marker)) || null;
    },

    selectExecutionMarker(marker) {
      if (!marker) return;
      this.selectedExecutionMarkerTime = marker.time;
      this.selectedExecutionMarkerKey = marker.markerKey;
      this.selectedPairKey = marker.pairKey || null;
      this.updateMarkerState(marker.time);
      this.renderTradeMarkerTargets();
      this.renderTradeTriangles();
    },

    updateMarkerState(hoveredTime = null, exactMarker = null) {
      if (!this.series) return;
      const activeMarker = exactMarker
        || (this.activeHoveredExecutionMarkerKey
          ? (this.rawExecutionMarkers || []).find((marker) => marker.markerKey === this.activeHoveredExecutionMarkerKey)
          : null)
        || this.selectedExecutionMarker();
      if (typeof this.series.setMarkers === "function") {
        try { this.series.setMarkers([]); } catch (_) {}
      }
      this.syncHoveredMarkerDetails(hoveredTime, activeMarker);
      this.updateTradeHoverOverlay(hoveredTime, activeMarker);
    },

    updateTradeHoverOverlay(hoveredTime = null, exactMarker = null) {
      const overlay = lid("tradeMarkerHover");
      if (!overlay) return;
      const marker = exactMarker || null;
      if (!marker) {
        overlay.style.display = "none";
        overlay.textContent = "";
        return;
      }
      const isExit = !this.isTradeEntry(marker);
      if (isExit) {
        const tradePairs = this.getTradePairs();
        const isShort = this.isShortTrade(marker);
        const matchedPairs = tradePairs.filter((p) =>
          p.exit.markerKey === marker.markerKey
          || (!this.activeHoveredExecutionMarkerKey && p.exit.time === marker.time && this.isShortTrade(p.exit) === isShort)
        );
        if (matchedPairs.length > 1) {
          let totalPnl = 0;
          let hasPnl = false;
          matchedPairs.forEach((p) => {
            const pnlVal = p.exit.pnl ?? p.entry.pnl;
            if (pnlVal != null && Number.isFinite(pnlVal)) {
              totalPnl += pnlVal;
              hasPnl = true;
            }
          });
          const dirLabel = isShort ? "SHORT CAMPAIGN" : "LONG CAMPAIGN";
          const exitPrice = Number(marker.ratio ?? marker.exit_price ?? marker.entry_price);
          const isProfit = hasPnl ? totalPnl > 0 : null;
          const pnlText = hasPnl ? `Net ${totalPnl >= 0 ? "+" : ""}$${totalPnl.toFixed(2)}` : "Unverified P&L";
          const timeText = formatKstDateTime(Number(marker.time) * 1000, false);
          const source = marker.source === "actual" ? "ACTUAL NET" : (marker.backtest ? "BACKTEST PRE-FEE" : "PAPER PRE-FEE");

          const trancheRows = matchedPairs.map((p, idx) => {
            const ep = Number(p.entry.ratio ?? p.entry.entry_price);
            const pnlVal = p.exit.pnl ?? p.entry.pnl;
            const pnlStr = (pnlVal != null && Number.isFinite(pnlVal))
              ? ` · <span style="color:${pnlVal >= 0 ? '#16a34a' : '#dc2626'}">${pnlVal >= 0 ? '+' : ''}$${pnlVal.toFixed(2)}</span>`
              : "";
            const returnPct = (Number.isFinite(ep) && Number.isFinite(exitPrice) && ep > 0)
              ? (isShort ? (ep - exitPrice) / ep * 100 : (exitPrice - ep) / ep * 100)
              : null;
            const retStr = returnPct != null ? ` (price ${returnPct >= 0 ? '+' : ''}${returnPct.toFixed(2)}%)` : "";
            return `<div style="display:flex;justify-content:space-between;gap:8px;font-size:10px;font-weight:700;padding:1px 0;">
              <span>#${idx + 1} Entry @ ${this.formatCryptoPrice(ep)}</span>
              <span>${retStr}${pnlStr}</span>
            </div>`;
          }).join("");

          overlay.innerHTML = `
            <div style="font-weight:900;font-size:11px;margin-bottom:4px;display:flex;align-items:center;justify-content:space-between;gap:8px;border-bottom:1px solid #e2e8f0;padding-bottom:3px;">
              <span>🏁 ${source} · ${dirLabel} EXIT (${matchedPairs.length} Tranches)</span>
              <span style="color:${isProfit === null ? '#64748b' : (isProfit ? '#16a34a' : '#dc2626')};font-weight:900;">${pnlText}</span>
            </div>
            <div style="display:flex;flex-direction:column;gap:1px;margin-bottom:3px;">
              ${trancheRows}
            </div>
            <div style="font-size:9.5px;color:#64748b;font-weight:700;display:flex;justify-content:space-between;">
              <span>Exit Price: ${this.formatCryptoPrice(exitPrice)}</span>
              <span>${timeText}</span>
            </div>
          `;
          overlay.style.display = "block";
          overlay.style.borderColor = isProfit === null ? "#cbd5e1" : (isProfit ? "#86efac" : "#fca5a5");
          overlay.style.color = "#0f172a";
          return;
        }
      }

      const source = marker.source === "actual" ? "ACTUAL NET" : (marker.backtest ? "BACKTEST PRE-FEE" : "PAPER PRE-FEE");
      const siblings = this.executionMarkersAtTime(marker.time);
      const timeText = formatKstDateTime(Number(marker.time) * 1000, false);
      const markerColor = this.tradeMarkerColor(marker);

      if (siblings.length > 1) {
        const isShort = this.isShortTrade(marker);
        const dirLabel = isShort ? "SHORT" : "LONG";
        const prices = siblings.map((m) => Number(m.ratio ?? m.entry_price ?? m.exit_price)).filter(Number.isFinite);
        const minP = prices.length ? Math.min(...prices) : Number(marker.ratio ?? marker.entry_price ?? marker.exit_price);
        const maxP = prices.length ? Math.max(...prices) : minP;
        const avgP = prices.length ? prices.reduce((s, v) => s + v, 0) / prices.length : minP;
        const entryCount = siblings.filter((m) => this.isTradeEntry(m)).length;
        const exitCount = siblings.length - entryCount;
        const rangeText = (minP === maxP) ? this.formatCryptoPrice(avgP) : `${this.formatCryptoPrice(minP)} – ${this.formatCryptoPrice(maxP)}`;

        const rows = siblings.map((m, idx) => {
          const p = Number(m.ratio ?? m.entry_price ?? m.exit_price);
          const notional = m.notional ? ` · $${m.notional.toFixed(0)}` : "";
          const pnlVal = m.pnl;
          const pnlStr = (pnlVal != null && Number.isFinite(pnlVal))
            ? ` · <span style="color:${pnlVal >= 0 ? '#16a34a' : '#dc2626'}">${pnlVal >= 0 ? '+' : ''}$${pnlVal.toFixed(2)}</span>`
            : "";
          const action = this.isTradeEntry(m) ? (isShort ? "SHORT" : "BUY") : (isShort ? "COVER" : "SELL");
          return `<div style="display:flex;justify-content:space-between;gap:8px;font-size:10px;font-weight:700;padding:1px 0;">
            <span>#${idx + 1} ${action} @ ${this.formatCryptoPrice(p)}${notional}</span>
            <span>${pnlStr}</span>
          </div>`;
        }).join("");

        overlay.innerHTML = `
          <div style="font-weight:900;font-size:11px;margin-bottom:4px;display:flex;align-items:center;justify-content:space-between;gap:8px;border-bottom:1px solid #e2e8f0;padding-bottom:3px;">
            <span>🏁 ${source} · ${dirLabel} (${siblings.length} Fills)</span>
            <span style="font-weight:900;">${rangeText}</span>
          </div>
          <div style="display:flex;flex-direction:column;gap:1px;margin-bottom:3px;">
            ${rows}
          </div>
          <div style="font-size:9.5px;color:#64748b;font-weight:700;display:flex;justify-content:space-between;">
            <span>${timeText}</span>
            <span>${entryCount ? entryCount + ' entries' : ''}${entryCount && exitCount ? ' / ' : ''}${exitCount ? exitCount + ' exits' : ''}</span>
          </div>
        `;
        overlay.style.display = "block";
        overlay.style.borderColor = markerColor === "#dc2626" ? "#fca5a5" : "#86efac";
        overlay.style.color = "#0f172a";
        return;
      }

      const ordinal = siblings.findIndex((candidate) => candidate.markerKey === marker.markerKey) + 1;
      const position = siblings.length > 1 ? ` · trade ${ordinal}/${siblings.length}` : "";
      overlay.textContent = `${source}${position} · ${marker.hoverText || "Trade"} · ${timeText}`;
      overlay.style.display = "block";
      overlay.style.borderColor = markerColor === "#dc2626" ? "#fca5a5" : "#86efac";
      overlay.style.color = markerColor === "#dc2626" ? "#991b1b" : "#166534";
    },

    isTradeEntry(marker) {
      return marker?.is_entry !== false && marker?.is_exit !== true;
    },

    isShortTrade(marker) {
      if (marker?.direction) return marker.direction === "short";
      if (typeof marker?.side === "number") {
        return this.isTradeEntry(marker) ? marker.side < 0 : marker.side > 0;
      }
      const text = `${marker?.hoverText || ""} ${marker?.text || ""}`.toUpperCase();
      if (text.includes("SHORT") || text.includes("COVER")) return true;
      return false;
    },

    isTradeSell(marker) {
      const isShort = this.isShortTrade(marker);
      const isEntry = this.isTradeEntry(marker);
      // For Short position: entry is Sell (short), exit is Buy (cover).
      // For Long position: entry is Buy (long), exit is Sell.
      // Therefore, the trade itself is a SELL if: (isShort && isEntry) || (!isShort && !isEntry)
      return isShort === isEntry;
    },

    tradeMarkerColor(marker) {
      // Color according to the direction of the trade itself:
      // Sell = Red (#dc2626), Buy = Green (#16a34a)
      return this.isTradeSell(marker) ? "#dc2626" : "#16a34a";
    },

    tradeMarkerGlyph(marker) {
      const isEntry = this.isTradeEntry(marker);
      if (marker?.hypothetical) {
        return isEntry ? "▷" : "◁";
      }
      return isEntry ? "▶" : "◀";
    },

    getTradePairs() {
      const visible = (this.rawExecutionMarkers || []).filter((m) => this.isTradeMarkerVisible(m));
      if (!visible.length) return [];

      const pairMap = new Map();
      visible.forEach((marker) => {
        const key = marker.pairKey;
        if (!key) return;
        const p = pairMap.get(key) || { entries: [], exits: [] };
        if (this.isTradeEntry(marker)) {
          p.entries.push(marker);
        } else {
          p.exits.push(marker);
        }
        pairMap.set(key, p);
      });

      const tradePairs = [];
      pairMap.forEach((p, pairKey) => {
        if (p.entries.length && p.exits.length) {
          if (p.entries.length === 1 && p.exits.length === 1) {
            tradePairs.push({ entry: p.entries[0], exit: p.exits[0], pairKey });
          } else {
            // Map entries 1-to-1 to each corresponding exit
            for (let i = 0; i < p.entries.length; i++) {
              const entry = p.entries[i];
              const exit = p.exits[i] || p.exits[p.exits.length - 1];
              tradePairs.push({ entry, exit, pairKey });
            }
          }
        }
      });
      return tradePairs;
    },

    renderTradeMarkerTargets() {
      const layer = lid("tradeMarkerTargets");
      if (!layer || !this.chart || !this.series) return;
      const layerWidth = this.alignChartOverlay(layer);
      const layerHeight = layer.clientHeight || 420;
      layer.textContent = "";
      const fragment = document.createDocumentFragment();
      const tradePairs = this.getTradePairs();
      const exitPairsMap = new Map();
      const entryPairsMap = new Map();
      tradePairs.forEach((p) => {
        if (p.exit?.markerKey) {
          const list = exitPairsMap.get(p.exit.markerKey) || [];
          list.push(p);
          exitPairsMap.set(p.exit.markerKey, list);
        }
        if (p.entry?.markerKey) {
          const list = entryPairsMap.get(p.entry.markerKey) || [];
          list.push(p);
          entryPairsMap.set(p.entry.markerKey, list);
        }
      });
      const targetsByPair = new Map();
      const targetsByMarkerKey = new Map();
      const visible = (this.rawExecutionMarkers || []).filter((marker) => this.isTradeMarkerVisible(marker));
      const groups = new Map();
      visible.forEach((marker) => {
        const group = groups.get(marker.time) || [];
        group.push(marker);
        groups.set(marker.time, group);
      });
      groups.forEach((markers) => {
        const markerTime = markers[0]?.time;
        const x = this.chart.timeScale().timeToCoordinate(markerTime);
        if (!Number.isFinite(x) || x < -30 || x > layerWidth + 30) {
          markers.forEach((marker) => {
            marker._targetX = Number.isFinite(x) ? x : null;
            marker._targetY = null;
          });
          return;
        }
        const denseGroup = this.groupTradesAsRange && markers.length > 1;
        if (denseGroup) {
          const pricedMarkers = markers.map((marker) => ({
            marker,
            price: Number(marker.ratio ?? marker.entry_price ?? marker.exit_price),
          })).filter((item) => Number.isFinite(item.price));
          if (pricedMarkers.length) {
            const prices = pricedMarkers.map((item) => item.price);
            const minPrice = Math.min(...prices);
            const maxPrice = Math.max(...prices);
            const avgPrice = prices.reduce((sum, value) => sum + value, 0) / prices.length;
            let topY = this.series.priceToCoordinate(maxPrice);
            let bottomY = this.series.priceToCoordinate(minPrice);
            let avgY = this.series.priceToCoordinate(avgPrice);
            if (!StrategyExecutionChartController.isPriceVisible(avgY, layerHeight)) {
              markers.forEach((marker) => { marker._targetX = x; marker._targetY = null; });
              return;
            }
            topY = Math.max(8, Math.min(layerHeight - 8, Number(topY)));
            bottomY = Math.max(8, Math.min(layerHeight - 8, Number(bottomY)));
            avgY = Math.max(Math.min(topY, bottomY), Math.min(Math.max(topY, bottomY), Number(avgY)));
            let visualTop = Math.min(topY, bottomY);
            let visualBottom = Math.max(topY, bottomY);
            if (visualBottom - visualTop < 6) {
              visualTop = Math.max(6, avgY - 4);
              visualBottom = Math.min(layerHeight - 6, avgY + 4);
            }
            const buttonTop = Math.max(0, visualTop - 6);
            const buttonBottom = Math.min(layerHeight, visualBottom + 6);
            const svgHeight = Math.max(16, buttonBottom - buttonTop);
            const topLocal = visualTop - buttonTop;
            const bottomLocal = visualBottom - buttonTop;
            const avgLocal = avgY - buttonTop;

            const sellCount = markers.filter((m) => this.isTradeSell(m)).length;
            const buyCount = markers.length - sellCount;
            const entryCount = markers.filter((m) => this.isTradeEntry(m)).length;
            const exitCount = markers.length - entryCount;

            const dominantSell = sellCount >= buyCount;
            const dominantEntry = entryCount >= exitCount;
            const markerColor = dominantSell ? "#dc2626" : "#16a34a";

            const range = document.createElement("button");
            range.type = "button";
            range.setAttribute("aria-label", `${markers.length} grouped trades; range ${minPrice.toFixed(3)} to ${maxPrice.toFixed(3)} percent; average ${avgPrice.toFixed(3)} percent`);

            if (dominantEntry) {
              range.style.cssText = `appearance:none;position:absolute;left:${x - 14}px;top:${buttonTop}px;width:16px;height:${svgHeight}px;padding:0;border:0;background:transparent;cursor:pointer;pointer-events:auto;z-index:2;overflow:visible`;
              range.innerHTML = `<svg width="16" height="${svgHeight}" viewBox="0 0 16 ${svgHeight}" style="display:block;overflow:visible;pointer-events:none">
                <line x1="14" y1="${topLocal}" x2="14" y2="${bottomLocal}" stroke="${markerColor}" stroke-width="1" stroke-linecap="round"/>
                <polygon points="7,${avgLocal - 4} 14,${avgLocal} 7,${avgLocal + 4}" fill="${markerColor}" stroke="${markerColor}" stroke-width="0.75" stroke-linejoin="round"/>
              </svg>`;
            } else {
              range.style.cssText = `appearance:none;position:absolute;left:${x - 2}px;top:${buttonTop}px;width:16px;height:${svgHeight}px;padding:0;border:0;background:transparent;cursor:pointer;pointer-events:auto;z-index:2;overflow:visible`;
              range.innerHTML = `<svg width="16" height="${svgHeight}" viewBox="0 0 16 ${svgHeight}" style="display:block;overflow:visible;pointer-events:none">
                <line x1="2" y1="${topLocal}" x2="2" y2="${bottomLocal}" stroke="${markerColor}" stroke-width="1" stroke-linecap="round"/>
                <polygon points="9,${avgLocal - 4} 2,${avgLocal} 9,${avgLocal + 4}" fill="${markerColor}" stroke="${markerColor}" stroke-width="0.75" stroke-linejoin="round"/>
              </svg>`;
            }

            markers.forEach((marker) => {
              marker._targetX = x;
              marker._targetY = avgY;
              targetsByMarkerKey.set(marker.markerKey, range);
              const pairKey = marker.pairKey || marker.markerKey;
              const pairTargets = targetsByPair.get(pairKey) || [];
              pairTargets.push(range);
              targetsByPair.set(pairKey, pairTargets);
            });

            range.addEventListener("mouseenter", () => {
              range._blinkAnimation?.cancel();
              range._blinkAnimation = range.animate(
                [{ opacity: 1 }, { opacity: 0.12 }, { opacity: 1 }],
                { duration: 650, iterations: Infinity, easing: "ease-in-out" }
              );

              // Find and blink all opposite paired targets
              const relatedTargets = [];
              markers.forEach((marker) => {
                const isEntry = this.isTradeEntry(marker);
                if (!isEntry) {
                  const matched = exitPairsMap.get(marker.markerKey) || [];
                  matched.forEach((p) => {
                    const et = targetsByMarkerKey.get(p.entry.markerKey);
                    if (et && et !== range) relatedTargets.push(et);
                  });
                } else {
                  const matched = entryPairsMap.get(marker.markerKey) || [];
                  matched.forEach((p) => {
                    const xt = targetsByMarkerKey.get(p.exit.markerKey);
                    if (xt && xt !== range) relatedTargets.push(xt);
                  });
                }
                const pairTargets = targetsByPair.get(marker.pairKey || marker.markerKey) || [];
                pairTargets.forEach((pt) => { if (pt !== range) relatedTargets.push(pt); });
              });

              new Set(relatedTargets).forEach((targetEl) => {
                targetEl._blinkAnimation?.cancel();
                targetEl._blinkAnimation = targetEl.animate(
                  [{ opacity: 1 }, { opacity: 0.12 }, { opacity: 1 }],
                  { duration: 650, iterations: Infinity, easing: "ease-in-out" }
                );
              });

              this.activeHoveredExecutionMarkerTime = markerTime;
              this.activeHoveredExecutionMarkerKey = markers[0].markerKey;
              this.activeHoveredPairKey = markers[0].pairKey || markers[0].markerKey;
              this.updateMarkerState(markerTime, markers[0]);
              this.renderTradeTriangles();
            });

            range.addEventListener("mouseleave", () => {
              range._blinkAnimation?.cancel();
              range._blinkAnimation = null;

              markers.forEach((marker) => {
                const isEntry = this.isTradeEntry(marker);
                if (!isEntry) {
                  const matched = exitPairsMap.get(marker.markerKey) || [];
                  matched.forEach((p) => {
                    const et = targetsByMarkerKey.get(p.entry.markerKey);
                    if (et) { et._blinkAnimation?.cancel(); et._blinkAnimation = null; }
                  });
                } else {
                  const matched = entryPairsMap.get(marker.markerKey) || [];
                  matched.forEach((p) => {
                    const xt = targetsByMarkerKey.get(p.exit.markerKey);
                    if (xt) { xt._blinkAnimation?.cancel(); xt._blinkAnimation = null; }
                  });
                }
              });

              this.activeHoveredExecutionMarkerTime = null;
              this.activeHoveredExecutionMarkerKey = null;
              this.activeHoveredPairKey = null;
              this.updateMarkerState(this.selectedExecutionMarkerTime, this.selectedExecutionMarker());
              this.renderTradeTriangles();
            });

            range.addEventListener("click", (event) => {
              event.stopPropagation();
              this.selectExecutionMarker(markers[0]);
            });

            fragment.appendChild(range);
          }
          return;
        }
        markers.forEach((marker, index) => {
          const price = Number(marker.ratio ?? marker.entry_price ?? marker.exit_price);
          let y = Number.isFinite(price) ? this.series.priceToCoordinate(price) : null;
          if (!StrategyExecutionChartController.isPriceVisible(y, layerHeight)) {
            marker._targetX = x;
            marker._targetY = null;
            return;
          }
          // Individual trade markers are stacked vertically on the exact candle timestamp x
          const finalX = x;
          const finalY = Math.max(6, Math.min(Math.max(6, layerHeight - 6), y));
          marker._targetX = finalX;
          marker._targetY = finalY;

          const isEntry = this.isTradeEntry(marker);
          const isShort = this.isShortTrade(marker);
          const markerColor = this.tradeMarkerColor(marker);
          const glyph = this.tradeMarkerGlyph(marker);
          const isHypo = Boolean(marker.hypothetical);
          const isSell = this.isTradeSell(marker);
          const baseOpacity = isHypo ? 0.85 : 0.95;
          const fill = isHypo ? "none" : markerColor;
          const strokeWidth = isHypo ? "1" : "0.75";

          const target = document.createElement("button");
          target.type = "button";
          target.setAttribute("aria-label", `${glyph} ${marker.hoverText || "Trade"}, ${index + 1} of ${markers.length}`);

          // Entries point right; exits point left. The tip lands exactly on
          // the execution price so the paired hover PnL triangle stays aligned.
          if (isEntry) {
            target.innerHTML = `<svg width="8" height="8" viewBox="0 0 8 8" style="display:block;overflow:visible;pointer-events:none;"><polygon points="0.5,0.5 7.5,4 0.5,7.5" fill="${fill}" stroke="${markerColor}" stroke-width="${strokeWidth}" stroke-linejoin="round"/></svg>`;
            target.style.cssText = `appearance:none;position:absolute;left:${finalX}px;top:${finalY}px;transform:translate(-100%,-50%);width:8px;height:8px;padding:0;border:0;background:transparent;display:flex;align-items:center;justify-content:center;opacity:${baseOpacity};cursor:pointer;pointer-events:auto`;
          } else {
            target.innerHTML = `<svg width="8" height="8" viewBox="0 0 8 8" style="display:block;overflow:visible;pointer-events:none;"><polygon points="7.5,0.5 0.5,4 7.5,7.5" fill="${fill}" stroke="${markerColor}" stroke-width="${strokeWidth}" stroke-linejoin="round"/></svg>`;
            target.style.cssText = `appearance:none;position:absolute;left:${finalX}px;top:${finalY}px;transform:translate(0,-50%);width:8px;height:8px;padding:0;border:0;background:transparent;display:flex;align-items:center;justify-content:center;opacity:${baseOpacity};cursor:pointer;pointer-events:auto`;
          }

          const pairKey = marker.pairKey || marker.markerKey;
          const pairTargets = targetsByPair.get(pairKey) || [];
          pairTargets.push(target);
          targetsByPair.set(pairKey, pairTargets);
          targetsByMarkerKey.set(marker.markerKey, target);

          target.addEventListener("mouseenter", () => {
            const relatedTargets = [];
            if (!isEntry) {
              const matched = tradePairs.filter((p) => p.exit.markerKey === marker.markerKey);
              matched.forEach((p) => {
                const et = targetsByMarkerKey.get(p.entry.markerKey);
                if (et) relatedTargets.push(et);
              });
            } else {
              const matched = tradePairs.filter((p) => p.entry.markerKey === marker.markerKey);
              matched.forEach((p) => {
                const xt = targetsByMarkerKey.get(p.exit.markerKey);
                if (xt) relatedTargets.push(xt);
              });
            }
            const allTargets = [target, ...relatedTargets];
            new Set(allTargets).forEach((pairTarget) => {
              pairTarget._blinkAnimation?.cancel();
              pairTarget._blinkAnimation = pairTarget.animate(
                [{ opacity: 1 }, { opacity: 0.12 }, { opacity: 1 }],
                { duration: 650, iterations: Infinity, easing: "ease-in-out" }
              );
            });
            this.activeHoveredExecutionMarkerTime = marker.time;
            this.activeHoveredExecutionMarkerKey = marker.markerKey;
            this.activeHoveredPairKey = pairKey;
            this.updateMarkerState(marker.time, marker);
            this.renderTradeTriangles();
          });
          target.addEventListener("mouseleave", () => {
            const relatedTargets = [];
            if (!isEntry) {
              const matched = exitPairsMap.get(marker.markerKey) || [];
              matched.forEach((p) => {
                const et = targetsByMarkerKey.get(p.entry.markerKey);
                if (et) relatedTargets.push(et);
              });
            } else {
              const matched = entryPairsMap.get(marker.markerKey) || [];
              matched.forEach((p) => {
                const xt = targetsByMarkerKey.get(p.exit.markerKey);
                if (xt) relatedTargets.push(xt);
              });
            }
            const allTargets = [target, ...relatedTargets];
            new Set(allTargets).forEach((pairTarget) => {
              pairTarget._blinkAnimation?.cancel();
              pairTarget._blinkAnimation = null;
            });
            this.activeHoveredExecutionMarkerTime = null;
            this.activeHoveredExecutionMarkerKey = null;
            this.activeHoveredPairKey = null;
            this.updateMarkerState(this.selectedExecutionMarkerTime, this.selectedExecutionMarker());
            this.renderTradeTriangles();
          });
          target.addEventListener("click", (event) => {
            event.stopPropagation();
            this.selectExecutionMarker(marker);
          });
          fragment.appendChild(target);
        });
      });
      layer.appendChild(fragment);
      this.renderTradeTriangles();
    },

    renderTradeTriangles() {
      const svg = lid("tradeTrianglesLayer");
      if (!svg || !this.chart || !this.series) return;
      this.alignChartOverlay(svg);
      svg.innerHTML = "";

      // Triangles and diagonal connectors should show ONLY on hover (or selection)
      const hasActive = Boolean(
        this.activeHoveredPairKey
        || this.activeHoveredExecutionMarkerKey
        || this.selectedPairKey
        || this.selectedExecutionMarkerKey
      );
      if (!hasActive) return;

      const tradePairs = this.getTradePairs();
      if (!tradePairs.length) return;

      const visible = (this.rawExecutionMarkers || []).filter((m) => this.isTradeMarkerVisible(m));
      const hoveredMarker = this.activeHoveredExecutionMarkerKey
        ? visible.find((m) => m.markerKey === this.activeHoveredExecutionMarkerKey)
        : (this.activeHoveredExecutionMarkerTime
            ? visible.find((m) => m.time === this.activeHoveredExecutionMarkerTime)
            : null);
      const selectedMarker = this.selectedExecutionMarker();

      const isHoveredExit = Boolean(hoveredMarker && !this.isTradeEntry(hoveredMarker));
      const isSelectedExit = Boolean(selectedMarker && !this.isTradeEntry(selectedMarker));

      const fragment = document.createDocumentFragment();

      tradePairs.forEach((pair) => {
        const { entry, exit, pairKey } = pair;
        if (!entry || !exit) return;

        const isExitHovered = isHoveredExit && (
          exit.markerKey === hoveredMarker.markerKey
          || (!this.activeHoveredExecutionMarkerKey && exit.time === hoveredMarker.time && this.isShortTrade(exit) === this.isShortTrade(hoveredMarker))
        );
        const isEntryHovered = !isHoveredExit && hoveredMarker && (
          entry.markerKey === hoveredMarker.markerKey
          || (!this.activeHoveredExecutionMarkerKey && entry.time === hoveredMarker.time && this.isShortTrade(entry) === this.isShortTrade(hoveredMarker))
        );

        const isExitSelected = isSelectedExit && (
          exit.markerKey === selectedMarker.markerKey
          || (!this.selectedExecutionMarkerKey && exit.time === selectedMarker.time && this.isShortTrade(exit) === this.isShortTrade(selectedMarker))
        );
        const isEntrySelected = !isSelectedExit && selectedMarker && (
          entry.markerKey === selectedMarker.markerKey
          || (!this.selectedExecutionMarkerKey && entry.time === selectedMarker.time && this.isShortTrade(entry) === this.isShortTrade(selectedMarker))
        );

        const isPairHovered = Boolean(!this.activeHoveredExecutionMarkerKey && this.activeHoveredPairKey && pairKey === this.activeHoveredPairKey);
        const isPairSelected = Boolean(!this.selectedExecutionMarkerKey && this.selectedPairKey && pairKey === this.selectedPairKey);

        const isHovered = isExitHovered || isEntryHovered || isPairHovered;
        const isSelected = isExitSelected || isEntrySelected || isPairSelected;
        if (!isHovered && !isSelected) return;

        const p1 = Number(entry.ratio ?? entry.entry_price);
        const p2 = Number(exit.ratio ?? exit.exit_price);
        if (!Number.isFinite(p1) || !Number.isFinite(p2) || p1 <= 0 || p2 <= 0) return;

        let x1 = entry._targetX ?? this.chart.timeScale().timeToCoordinate(entry.time);
        let x2 = exit._targetX ?? this.chart.timeScale().timeToCoordinate(exit.time);
        if (!Number.isFinite(x1) || !Number.isFinite(x2)) return;

        let y1 = this.series.priceToCoordinate(p1);
        if (!Number.isFinite(y1)) y1 = entry._targetY;
        let y2 = this.series.priceToCoordinate(p2);
        if (!Number.isFinite(y2)) y2 = exit._targetY;
        if (!Number.isFinite(y1) || !Number.isFinite(y2)) return;

        if (Math.abs(x1 - x2) < 1) return;

        const isShort = this.isShortTrade(entry);

        const origX1 = x1, origY1 = y1;
        const origX2 = x2, origY2 = y2;
        if (x1 > x2) {
          const tx = x1; x1 = x2; x2 = tx;
          const ty = y1; y1 = y2; y2 = ty;
        }

        // Actual fills use verified net P&L after both commissions. Price
        // direction alone can be favorable while the trade loses money.
        const actualFill = entry.source === "actual" && exit.source === "actual";
        const verifiedNet = actualFill && exit.pnl_authoritative && Number.isFinite(exit.pnl);
        const isProfit = actualFill
          ? (verifiedNet ? exit.pnl > 0 : null)
          : (isShort ? p1 >= p2 : p2 >= p1);

        let cornerX;
        let cornerY;
        if (isShort) {
          // If entry by short, ALWAYS the UPPER triangle of the rectangle
          if (y1 <= y2) {
            cornerX = x2;
            cornerY = y1;
          } else {
            cornerX = x1;
            cornerY = y2;
          }
        } else {
          // If entry by long, ALWAYS the LOWER triangle of the rectangle
          if (y1 <= y2) {
            cornerX = x1;
            cornerY = y2;
          } else {
            cornerX = x2;
            cornerY = y1;
          }
        }
        const pts = `${x1.toFixed(1)},${y1.toFixed(1)} ${cornerX.toFixed(1)},${cornerY.toFixed(1)} ${x2.toFixed(1)},${y2.toFixed(1)}`;

        const fillColor = isProfit === null ? "rgba(100, 116, 139, 0.08)"
          : (isProfit ? "rgba(34, 197, 94, 0.12)" : "rgba(239, 68, 68, 0.12)");
        const strokeColor = isProfit === null ? "rgba(100, 116, 139, 0.65)" : (isProfit ? "rgba(22, 163, 74, 0.65)" : "rgba(220, 38, 38, 0.65)");
        const diagStroke = isProfit === null ? "#64748b" : (isProfit ? "#16a34a" : "#dc2626");

        const polygon = document.createElementNS("http://www.w3.org/2000/svg", "polygon");
        polygon.setAttribute("points", pts);
        polygon.setAttribute("fill", fillColor);
        polygon.setAttribute("stroke", strokeColor);
        polygon.setAttribute("stroke-width", "1");
        polygon.style.transition = "fill 0.15s ease, stroke 0.15s ease";
        fragment.appendChild(polygon);

        const diag = document.createElementNS("http://www.w3.org/2000/svg", "line");
        diag.setAttribute("x1", origX1.toFixed(1));
        diag.setAttribute("y1", origY1.toFixed(1));
        diag.setAttribute("x2", origX2.toFixed(1));
        diag.setAttribute("y2", origY2.toFixed(1));
        diag.setAttribute("stroke", diagStroke);
        diag.setAttribute("stroke-width", "1");
        diag.style.transition = "stroke-width 0.15s ease, stroke 0.15s ease";
        fragment.appendChild(diag);
      });

      svg.appendChild(fragment);
    },

    shortSpreadProfitLadder(entrySpread, maxNetProfitPct = 5, isLong = false) {
      const entry = Number(entrySpread);
      if (!(entry > 0)) return [];
      const verified = (this.botState?.execution_history || []).filter((row) =>
        row.event === "EXIT" && row.pnl_authoritative && row.round_trip_fee_usd != null
        && Number(row.round_trip_fee_usd) >= 0
        && Number(row.qty) > 0 && Number(row.entry_price) > 0);
      const feeTotal = verified.reduce((sum, row) => sum + Number(row.round_trip_fee_usd), 0);
      const entryNotional = verified.reduce((sum, row) => sum + Number(row.qty) * Number(row.entry_price), 0);
      const feeBpsPerSide = entryNotional > 0 ? feeTotal / entryNotional * 5000 : 5;
      const feeRate = feeBpsPerSide / 10000;
      const feeLabel = `${(feeBpsPerSide * 2).toFixed(2)}bps ${verified.length ? "observed avg" : "fee estimate"}`;
      const netProfitTargets = [0, 0.2, 0.5, ...Array.from(
        { length: Math.max(0, Math.floor(maxNetProfitPct)) },
        (_, index) => index + 1
      )].filter((target, index, values) => target <= maxNetProfitPct && values.indexOf(target) === index);
      return netProfitTargets.map((netProfitPct) => ({
        netProfitPct,
        feeRate,
        title: netProfitPct === 0 ? `EST. B/E (${feeLabel}; no funding)` : `EST. NET +${netProfitPct}% (${feeLabel}; no funding)`,
        price: isLong
          ? entry * (1 + feeRate + netProfitPct / 100) / (1 - feeRate)
          : entry * (1 - feeRate - netProfitPct / 100) / (1 + feeRate),
        color: netProfitPct === 0 ? "rgba(71, 85, 105, 0.70)" : "rgba(22, 163, 74, 0.70)",
        lineWidth: 1,
      }));
    },

    clearReferenceLines() {
      if (this.executionChartController) this.executionChartController.clearReferenceLines();
    },

    renderShortTermReferenceLines(entrySpread, options = {}) {
      const entry = Number(entrySpread);
      if (!(entry > 0) || !this.executionChartController) return;
      const levels = this.shortSpreadProfitLadder(entry, 5, options.isLong);
      const stop = window.TerminalCommon?.singleLegStopLossLevel?.(
        "crypto_", this.botState, this.latestReplayConditionResult, entry,
        options.isLong === true, levels[0]?.feeRate ?? 0,
        options.stopSource || "paper"
      );
      if (stop) levels.unshift(stop);
      this.executionChartController.renderReferenceLines({
        entry,
        entryDirection: options.isLong === true ? "long" : options.isLong === false ? "short" : null,
        selected: Boolean(options.selected),
        levels,
        showScaleIn: Boolean(options.showScaleIn),
        scaleInSpread: options.scaleInSpread,
        exit: options.exitSpread,
        exitTitle: options.exitSpread ? `EXIT (${this.formatCryptoPrice(options.exitSpread)})` : "EXIT"
      });
    },

    renderCurrentPositionReferenceLines() {
      if (!this.executionChartController) return;
      const isActualVisible = this.executionChartController.visibility.actual !== false;
      const isVirtualVisible = this.executionChartController.visibility.virtual !== false;

      // 1. The authenticated exchange position is authoritative while it is open.
      const livePosition = isActualVisible && window.TerminalCommon?.singleLegPositionReference(
        this.livePositions,
        { symbol: this.selectedSymbol || "BTCUSDT", marketId: this.currentMarketId }
      );
      if (livePosition) {
        this.renderShortTermReferenceLines(livePosition.entry, {
          selected: false,
          isLong: livePosition.isLong,
          stopSource: "live",
        });
        return;
      }

      // 2. Open entry in virtual ledger
      const openEntry = isVirtualVisible && this.entries.length ? this.entries.at(-1) : null;
      if (openEntry && Number(openEntry.ratio) > 0) {
        this.renderShortTermReferenceLines(openEntry.ratio, {
          selected: false,
          isLong: openEntry.side > 0
        });
        return;
      }

      // 3. Visible markers with entry price
      const visibleMarkers = (this.rawExecutionMarkers || []).filter(m => this.isTradeMarkerVisible(m) && (m.entry_price || m.ratio));
      const lastMarker = visibleMarkers.at(-1);
      if (lastMarker) {
        const lastEntry = Number(lastMarker.entry_price || lastMarker.ratio);
        if (lastEntry > 0) {
          this.renderShortTermReferenceLines(lastEntry, {
            selected: false,
            exitSpread: lastMarker.exit_price || (lastMarker.is_entry ? null : lastMarker.ratio),
            isLong: lastMarker.direction ? lastMarker.direction === "long" : lastMarker.shape === "arrowUp"
          });
          return;
        }
      }

      // A price alone has no trade direction. Do not fabricate a short ladder.
      this.clearReferenceLines();
    },

    syncHoveredMarkerDetails(activeTime = null, selectedMarker = null) {
      const pnlEl = lid("valShortTermNetPnl");
      const profitEl = lid("valSelectedMinProfit");
      if (!activeTime || !selectedMarker) {
        if (pnlEl) pnlEl.textContent = "--";
        if (profitEl) profitEl.textContent = "—";
        this.renderCurrentPositionReferenceLines();
        return;
      }
      const marker = selectedMarker && selectedMarker.time === activeTime ? selectedMarker : null;
      if (!marker) {
        if (pnlEl) pnlEl.textContent = "--";
        if (profitEl) profitEl.textContent = "—";
        this.renderCurrentPositionReferenceLines();
        return;
      }
      const entrySpread = Number(marker.entry_price || marker.ratio);
      if (entrySpread > 0) {
        this.renderShortTermReferenceLines(entrySpread, {
          selected: true,
          exitSpread: marker.exit_price || (marker.is_entry ? null : marker.ratio),
          isLong: marker.direction === "long"
        });
      } else {
        this.renderCurrentPositionReferenceLines();
      }
      if (pnlEl) {
        if (marker.pnl_pct != null) {
          pnlEl.textContent = `${marker.pnl_pct >= 0 ? "+" : ""}${marker.pnl_pct.toFixed(2)}%`;
          pnlEl.style.color = marker.pnl_pct >= 0 ? "#16a34a" : "#dc2626";
        } else if (marker.pnl != null) {
          pnlEl.textContent = `${marker.pnl >= 0 ? "+" : ""}$${marker.pnl.toFixed(2)}`;
          pnlEl.style.color = marker.pnl >= 0 ? "#16a34a" : "#dc2626";
        } else {
          pnlEl.textContent = marker.is_entry ? "Entry Open" : "--";
          pnlEl.style.color = "";
        }
      }
      if (profitEl) {
        const val = marker.ratio != null ? marker.ratio : (marker.entry_price != null ? marker.entry_price : marker.exit_price);
        profitEl.textContent = Number.isFinite(val) ? this.formatCryptoPrice(val) : "—";
      }
    },

    longMultiplier() {
      const val = parseFloat(lid("inputCryptoLongMultiplier")?.value || lid("rangeCryptoLongMultiplier")?.value || 1.0);
      return Number.isFinite(val) && val >= 0.1 ? val : 1.0;
    },

    shortMultiplier() {
      const val = parseFloat(lid("inputCryptoShortMultiplier")?.value || lid("rangeCryptoShortMultiplier")?.value || 1.0);
      return Number.isFinite(val) && val >= 0.1 ? val : 1.0;
    },

    orderNotional(side = 0) {
      const base = Math.max(10, Math.min(500, Number(lid("inputOrderNotional")?.value || 25)));
      if (side > 0) return Number((base * this.longMultiplier()).toFixed(2));
      if (side < 0) return Number((base * this.shortMultiplier()).toFixed(2));
      return base;
    },

    renderCryptoNotionals() {
      const base = Math.max(10, Math.min(500, Number(lid("inputOrderNotional")?.value || 25)));
      const longMul = this.longMultiplier();
      const shortMul = this.shortMultiplier();
      const longNotional = base * longMul;
      const shortNotional = base * shortMul;
      const longLbl = lid("lblCryptoLongNotional");
      if (longLbl) longLbl.textContent = `Long: $${longNotional.toFixed(0)} (${longMul.toFixed(2)}×)`;
      const shortLbl = lid("lblCryptoShortNotional");
      if (shortLbl) shortLbl.textContent = `Short: $${shortNotional.toFixed(0)} (${shortMul.toFixed(2)}×)`;
      if (this.mode === "live") {
        this.setText("lblStepTrancheSize", "🔻 Scale In Short");
        this.setText("lblStepTrancheSub", `$${shortNotional.toFixed(0)} (${shortMul.toFixed(2)}×)`);
        this.setText("lblStepLongTrancheSize", "🔺 Scale In Long");
        this.setText("lblStepLongTrancheSub", `$${longNotional.toFixed(0)} (${longMul.toFixed(2)}×)`);
      } else if (this.mode === "semi_auto") {
        this.setText("lblStepTrancheSize", "🔻 Order Short");
        this.setText("lblStepTrancheSub", `$${shortNotional.toFixed(0)} (${shortMul.toFixed(2)}×)`);
        this.setText("lblStepLongTrancheSize", "🔺 Order Long");
        this.setText("lblStepLongTrancheSub", `$${longNotional.toFixed(0)} (${longMul.toFixed(2)}×)`);
      } else {
        this.setText("lblStepTrancheSize", "🔻 Paper Short");
        this.setText("lblStepTrancheSub", `$${shortNotional.toFixed(0)} (${shortMul.toFixed(2)}×)`);
        this.setText("lblStepLongTrancheSize", "🔺 Paper Long");
        this.setText("lblStepLongTrancheSub", `$${longNotional.toFixed(0)} (${longMul.toFixed(2)}×)`);
      }
    },

    async saveCryptoScaling(payload) {
      if (window.terminalLockManager?.isLocked) {
        window.showToast?.("Unlock the terminal before changing live bot direction or sizing.", "warn");
        return false;
      }
      try {
        const data = await apiPost("/api/crypto/bot/config", payload);
        if (data?.bot) {
          this.updateBotStatus(data.bot, this.liveVenue || { execution_enabled: true });
        }
        return Boolean(data?.success);
      } catch (err) {
        console.warn("Failed to auto-save crypto directional scaling:", err);
        window.showToast?.(`Live bot setting was not saved: ${err.message}`, "danger");
        return false;
      }
    },

    requestBacktest() {
      if (this.backtestDebounceTimer) clearTimeout(this.backtestDebounceTimer);
      this.backtestMarkers = [];
      this.setEntryTrendLoading("settings changed · updating…");
      const targets = lid("tradeMarkerTargets");
      if (targets) targets.textContent = "";
      const svg = lid("tradeTrianglesLayer");
      if (svg) svg.innerHTML = "";
      const summary = lid("dynamicBacktestStatus");
      if (summary) summary.textContent = "Calculating strategy signals…";
      this.renderMarkers();
      this.backtestDebounceTimer = setTimeout(() => this.runBacktest(), 150);
    },

    virtualPnl() { return this.entries.reduce((sum, entry) => sum + (this.currentRatio == null ? 0 : entry.notional * entry.side * (this.currentRatio - entry.ratio) / entry.ratio), 0); },
    virtualPnlText() { const pnl = this.virtualPnl(); return `${pnl >= 0 ? "+" : ""}$${pnl.toFixed(2)}`; },

    async setMode(mode) {
      if (!['paper', 'semi_auto', 'live'].includes(mode)) return;
      const botEnabled = Boolean(this.botState?.enabled);
      const needsBotWrite = (mode === "live" && !botEnabled)
        || (mode !== "live" && (botEnabled || this.mode === "live"));
      if (needsBotWrite && window.terminalLockManager?.isLocked) {
        const isKo = window.currentLang === "ko";
        window.showToast?.(
          isKo ? "🔒 거래 터미널이 읽기 전용 모드입니다. 상단 스위치로 잠금을 해제하세요." : "🔒 Execution terminal is in read-only mode. Unlock using the slide switch at the top.",
          "warn"
        );
        return;
      }
      if (mode === "live" && !botEnabled) {
        if (!await this.toggleLiveBot(true)) return;
      } else if (mode !== "live" && (botEnabled || this.mode === "live")) {
        if (!await this.toggleLiveBot(false)) return;
      }
      this.mode = mode;
      safeStorage.setItem("skhynix_crypto_mode", mode);
      this.applyMode(mode, true);
    },

    applyMode(mode, showNotification = true) {
      const paperBtn = lid("modePaper");
      const semiBtn = lid("modeSemiAuto");
      const liveBtn = lid("modeLive");
      if (paperBtn) paperBtn.classList.toggle("active", mode === "paper");
      if (semiBtn) semiBtn.classList.toggle("active", mode === "semi_auto");
      if (liveBtn) liveBtn.classList.toggle("active", mode === "live");

      const badge = lid("badgeExecMode");
      const ticket = lid("pairOrderTicket");
      const autoBox = lid("autoBotBox");
      const paperBadge = lid("paperBadge");
      const isKo = window.currentLang === "ko";

      if (mode === "live") {
        if (badge) {
          badge.textContent = isKo ? "🤖 24H 전자동 알고리즘 가동" : "24H AUTONOMOUS ENGINE";
          badge.style.background = "#fee2e2";
          badge.style.color = "#991b1b";
          badge.style.borderColor = "#fca5a5";
        }
        if (paperBadge) paperBadge.style.display = "none";
        if (ticket) ticket.classList.add("locked");
        if (autoBox) autoBox.style.display = "block";
        if (lid("aiSignalBox")) lid("aiSignalBox").style.display = "none";
        this.setText("lblAutoBotTitle", "🤖 Binance Futures Single-Leg Bot Active");
        this.setText("lblStepTrancheSize", "➕ Open Live Single-Leg Tranche");
        this.setText("lblStepTrancheSub", this.selectedSymbol);
        this.setText("lblReduceTrancheText", "Reduce Latest Bot-Owned Tranche");
        const flatten = lid("btnEmergencyFlatten");
        if (flatten) flatten.textContent = "🚨 Emergency Flatten";
      } else if (mode === "semi_auto") {
        if (badge) {
          badge.textContent = isKo ? "⚡ 바이낸스 수동 실거래" : "MANUAL LIVE FUTURES";
          badge.style.background = "#f0fdf4";
          badge.style.color = "#15803d";
          badge.style.borderColor = "#86efac";
        }
        if (paperBadge) paperBadge.style.display = "none";
        if (ticket) ticket.classList.remove("locked");
        if (autoBox) autoBox.style.display = "none";
        if (lid("aiSignalBox")) lid("aiSignalBox").style.display = "none";
        this.setText("lblStepTrancheSize", "➕ Open Live Single-Leg Tranche");
        this.setText("lblStepTrancheSub", "CONFIRM ORDER");
        this.setText("lblReduceTrancheText", "Reduce Latest Bot-Owned Tranche");
        const flatten = lid("btnEmergencyFlatten");
        if (flatten) flatten.textContent = "🚨 Emergency Flatten";
      } else {
        if (badge) {
          badge.textContent = isKo ? "✋ 수동 모의매매 / 테스트" : "MANUAL PAPER TRADING";
          badge.style.background = "#e0f2fe";
          badge.style.color = "#0369a1";
          badge.style.borderColor = "#bae6fd";
        }
        if (paperBadge) paperBadge.style.display = "inline-flex";
        if (ticket) ticket.classList.remove("locked");
        if (autoBox) autoBox.style.display = "none";
        if (lid("aiSignalBox")) lid("aiSignalBox").style.display = "none";
        this.setText("lblStepTrancheSize", "➕ Add Paper Tranche");
        this.setText("lblStepTrancheSub", "SIMULATED");
        this.setText("lblReduceTrancheText", "Close All Paper Tranches");
        const flatten = lid("btnEmergencyFlatten");
        const hasLivePosition = (this.botState?.tranches || []).length > 0 ||
          Math.abs(Number(this.currentPositionAmount || 0)) > 0 ||
          (Array.isArray(this.venuePositions) && this.venuePositions.some(p => Math.abs(Number(p.position_amt || p.size || p.position || 0)) > 0));
        if (flatten) {
          flatten.textContent = hasLivePosition ? "🚨 Emergency Flatten (Live)" : "🚨 Reset Paper State";
          flatten.title = hasLivePosition ? "Close live exchange positions and pause bot" : "Reset simulated paper state";
        }
      }

      this.renderVirtualState();
      this.renderCryptoNotionals();

      const isLive = (mode === "live");
      if (liveBtn) liveBtn.classList.toggle("botActiveLive", isLive);
      const banner = lid("autoTradeMasterBanner");
      const pulseEl = lid("autoTradePulseIndicator");
      const titleEl = lid("lblAutoTradeStateTitle");
      const headingEl = lid("lblAutoTradeStatusHeading");
      const detailEl = lid("lblAutoTradeStatusDetail");
      const navLighterPill = $("navCryptoLivePill");

      if (isLive) {
        if (banner) banner.classList.add("active");
        if (pulseEl) pulseEl.className = "autoTradePulseIndicator active";
        if (titleEl) titleEl.textContent = isKo ? "⚡ 그리드 봇: 실시간 가동 중" : "⚡ INSTITUTIONAL GRID BOT: ACTIVE";
        if (headingEl) headingEl.textContent = "EC2 DAEMON: ACTIVE";
        if (detailEl) detailEl.textContent = isKo ? "실시간 그리드 차익거래 가동 중" : "Running 24/7 institutional grid engine on EC2";
        if (navLighterPill) {
          navLighterPill.className = "navLivePill active";
          navLighterPill.textContent = "● GRID AUTO ON";
        }
      } else {
        if (banner) banner.classList.remove("active");
        if (pulseEl) pulseEl.className = "autoTradePulseIndicator paused";
        if (titleEl) titleEl.textContent = isKo ? "○ 그리드 봇: 대기 (일시정지)" : "○ INSTITUTIONAL GRID BOT: PAUSED";
        if (headingEl) headingEl.textContent = "EC2 DAEMON: STANDBY";
        if (detailEl) detailEl.textContent = isKo ? "토글 스위치를 켜서 24/7 그리드 매매를 시작하세요" : "Click toggle switch to start 24/7 grid bot";
        if (navLighterPill) {
          navLighterPill.className = "navLivePill paused";
          navLighterPill.textContent = "○ GRID PAUSED";
        }
      }

      if (showNotification) {
        window.showToast?.(
          isKo ? `매매 모드 전환: ${mode === "live" ? "전자동 봇" : mode === "semi_auto" ? "반자동 승인" : "수동 모의"}` : `Mode switched: ${mode.toUpperCase()}`,
          mode === "live" ? "danger" : "info"
        );
      }
    },

    async stepTrancheLive(explicitSide = null) {
      if (window.terminalLockManager?.isLocked) {
        window.showToast?.("🔒 Terminal is in read-only mode. Unlock using the slide switch at the top.", "warn");
        return;
      }
      let side = 0;
      if (explicitSide === 1 || explicitSide === -1) {
        side = explicitSide;
      } else {
        const dirSelect = lid("selTrancheDirection");
        if (dirSelect) {
          if (dirSelect.value === "short") side = -1;
          else if (dirSelect.value === "long") side = 1;
        }
      }
      if (!side) {
        window.showToast?.("Choose Long or Short explicitly for a real order.", "warn");
        return;
      }
      if (this.selectedSymbol !== this.botState?.selected_symbol) {
        window.showToast?.("Save this symbol to the live bot before ordering.", "warn");
        return;
      }
      const notional = this.orderNotional(side);
      if (!window.confirm(`Place a REAL ${side > 0 ? "BUY" : "SELL"} market order for approximately $${notional.toFixed(2)} of ${this.selectedSymbol} on Binance Futures?`)) return;
      const btn = lid("btnStepTranche");
      if (btn) btn.disabled = true;
      const longBtn = lid("btnStepLongTranche");
      if (longBtn) longBtn.disabled = true;
      window.showToast?.(`Submitting real ${this.selectedSymbol} Futures order...`, "info");
      try {
        const res = await apiPost("/api/crypto/step_tranche", { side, notional_usd: notional, confirm_live_trading: true });
        if (res.success) {
          window.showToast?.(`✅ ${res.message || "Tranche stepped"}`, "success");
          await this.refresh();
        } else {
          window.showToast?.(`Execution Error: ${res.error || res.message || res.detail || "Request failed"}`, "danger");
        }
      } catch (e) {
        window.showToast?.(`Error: ${e.message}`, "danger");
      } finally {
        if (btn) btn.disabled = false;
        if (longBtn) longBtn.disabled = false;
      }
    },

    async reduceTrancheLive() {
      if (window.terminalLockManager?.isLocked) {
        window.showToast?.("🔒 Terminal is in read-only mode. Unlock using the slide switch at the top.", "warn");
        return;
      }
      if (!window.confirm(`Place a REAL reduce-only market order for the latest bot-owned ${this.botState?.selected_symbol || "crypto"} tranche?`)) return;
      const btn = lid("btnReduceTranche");
      if (btn) btn.disabled = true;
      window.showToast?.("Reducing bot-owned Binance Futures tranche...", "info");
      try {
        const res = await apiPost("/api/crypto/reduce_tranche", { confirm_live_trading: true });
        if (res.success) {
          window.showToast?.(`✅ ${res.message || "Tranche reduced"}`, "success");
          await this.refresh();
        } else {
          window.showToast?.(`Reduce Error: ${res.error || res.message || res.detail || "Request failed"}`, "danger");
        }
      } catch (e) {
        window.showToast?.(`Error: ${e.message}`, "danger");
      } finally {
        if (btn) btn.disabled = false;
      }
    },

    async emergencyFlatten() {
      const hasLivePosition = (this.botState?.tranches || []).length > 0 ||
        Math.abs(Number(this.currentPositionAmount || 0)) > 0 ||
        (Array.isArray(this.venuePositions) && this.venuePositions.some(p => Math.abs(Number(p.position_amt || p.size || p.position || 0)) > 0));
      if (this.mode === "live" || this.mode === "semi_auto" || hasLivePosition) {
        if (window.terminalLockManager?.isLocked) {
          window.showToast?.("🔒 Terminal is in read-only mode. Unlock before emergency flatten.", "warn");
          return;
        }
        const sym = this.botState?.selected_symbol || this.selectedSymbol || "crypto";
        const confirmed = window.confirm(`REAL Binance Futures flatten: pause the bot and close all open ${sym} positions at market on Binance Futures?`);
        if (!confirmed) return;
        window.showToast?.(`Closing real Binance Futures ${sym} inventory and pausing bot...`, "info");
        try {
          const res = await apiPost("/api/crypto/flatten", {});
          if (res.success) {
            window.showToast?.("✅ Binance Futures inventory flattened and bot paused.", "success");
            await this.refresh();
          } else {
            window.showToast?.(`Error: ${res.error || res.message || res.detail || "Flatten failed"}`, "danger");
          }
        } catch (e) {
          window.showToast?.(`Flatten failed: ${e.message}`, "danger");
        }
      } else {
        this.exitVirtual();
      }
    },

    resetPaperBalance() {
      this.entries = [];
      this.ledger = [];
      this.save();
      this.renderVirtualState();
      this.renderMarkers();
      this.renderCurrentPositionReferenceLines();
      this.updateGridLadderData();
      window.showToast?.("↺ Reset paper balance to $10,000", "info");
    },

    computePriceMetrics() {
      if (!this.bars || this.bars.length < 24 || !Number.isFinite(this.currentRatio)) {
        return null;
      }
      const windowSize = 24;
      const sample = this.bars.slice(-windowSize).map((b) => Number(b.value));
      const mean = sample.reduce((a, b) => a + b, 0) / sample.length;
      const variance = sample.reduce((a, b) => a + (b - mean) ** 2, 0) / sample.length;
      const std = Math.sqrt(variance);
      const zScore = std > 1e-12 ? (this.currentRatio - mean) / std : 0.0;

      let prevZScore = null;
      if (this.bars.length >= windowSize + 1) {
        const prevSample = this.bars.slice(-windowSize - 1, -1).map((b) => Number(b.value));
        const prevMean = prevSample.reduce((a, b) => a + b, 0) / prevSample.length;
        const prevVar = prevSample.reduce((a, b) => a + (b - prevMean) ** 2, 0) / prevSample.length;
        const prevStd = Math.sqrt(prevVar);
        const prevBarVal = Number(this.bars.at(-2)?.value ?? prevMean);
        prevZScore = prevStd > 1e-12 ? (prevBarVal - prevMean) / prevStd : 0.0;
      }

      const ma7Sample = this.bars.slice(-7).map((b) => Number(b.value));
      const ma7 = ma7Sample.reduce((a, b) => a + b, 0) / ma7Sample.length;

      return { mean, std, zScore, prevZScore, ma7 };
    },

    getActiveZThresholds() {
      let entry = 1.5, exit = 0.25;
      if (this.currentParadigm === "ou_quant") {
        entry = Number($("crypto_inpOuEntryZ")?.value || this.botState?.strategy_params?.entry_z || this.botState?.entry_z || 1.4);
        exit = Number($("crypto_inpOuExitZ")?.value || this.botState?.strategy_params?.exit_z || this.botState?.exit_z || 0.20);
      } else if (this.currentParadigm === "custom") {
        entry = Number($("crypto_inpCustomEntryZ")?.value || 1.5);
        exit = Number($("crypto_inpCustomExitZ")?.value || 0.25);
      }
      return { entryZ: entry, exitZ: exit };
    },

    isEnforceConditionsEnabled() {
      const chk = lid("chkEnforceConditions");
      return chk ? chk.checked : true;
    },

    validateVirtualEntryConditions(side) {
      if (!this.isEnforceConditionsEnabled()) {
        return { ok: true };
      }

      const metrics = this.computePriceMetrics();
      if (!metrics) {
        return { ok: true };
      }

      const { entryZ } = this.getActiveZThresholds();
      const useMaStretch = lid("chkCondEntryMaStretch")?.checked !== false;
      const useBaseSpacing = lid("chkCondEntryBase")?.checked !== false;
      const usePeak = lid("chkCondEntryPeak")?.checked !== false;
      const useMaStack = lid("chkCondEntryMaStack5m")?.checked === true;

      // 1. MA Stretch / Z-score magnitude
      if (useMaStretch && Math.abs(metrics.zScore) < entryZ) {
        return {
          ok: false,
          reason: `|Z| = ${Math.abs(metrics.zScore).toFixed(2)} < required ${entryZ.toFixed(2)} (MA Stretch unmet)`,
        };
      }

      // 2. Base Spacing (minimum 0.10pt gap from last same-side tranche)
      if (useBaseSpacing && this.entries.length > 0) {
        const lastSameSide = [...this.entries].reverse().find((e) => e.side === side);
        if (lastSameSide) {
          const spacing = side < 0 ? (this.currentRatio - lastSameSide.ratio) : (lastSameSide.ratio - this.currentRatio);
          if (spacing < 0.10) {
            return {
              ok: false,
              reason: `Spread spacing from last entry @ ${lastSameSide.ratio.toFixed(3)}% is ${spacing >= 0 ? "+" : ""}${spacing.toFixed(3)}pt < +0.10pt (Base Spacing unmet)`,
            };
          }
        }
      }

      // 3. Peak Rollover (momentum crest)
      if (usePeak && metrics.prevZScore !== null) {
        if (Math.abs(metrics.zScore) > Math.abs(metrics.prevZScore)) {
          return {
            ok: false,
            reason: `Momentum is still expanding: |Z| ${Math.abs(metrics.zScore).toFixed(2)} > prev ${Math.abs(metrics.prevZScore).toFixed(2)} (Peak Rollover unmet)`,
          };
        }
      }

      // 4. 5m MA Stack
      if (useMaStack) {
        const isAligned = side < 0
          ? (this.currentRatio > metrics.ma7 && metrics.ma7 > metrics.mean)
          : (this.currentRatio < metrics.ma7 && metrics.ma7 < metrics.mean);
        if (!isAligned) {
          return {
            ok: false,
            reason: `5m MA Stack alignment not satisfied (requires ${side < 0 ? "Ratio > MA7 > MA24" : "Ratio < MA7 < MA24"})`,
          };
        }
      }

      return { ok: true };
    },

    validateVirtualExitConditions() {
      if (!this.isEnforceConditionsEnabled()) {
        return { ok: true };
      }

      const metrics = this.computePriceMetrics();
      if (!metrics) {
        return { ok: true };
      }

      const { exitZ } = this.getActiveZThresholds();
      const useConvergence = lid("chkCondExitConvergence")?.checked !== false;
      const useDwell = lid("chkCondExitDwell")?.checked !== false;
      const useBottoming = lid("chkCondExitBottoming")?.checked === true;

      // Calculate total unrealized PnL
      let totalPnl = 0;
      this.entries.forEach((e) => {
        totalPnl += e.notional * e.side * (this.currentRatio - e.ratio) / e.ratio;
      });

      // 1. Exit convergence: |Z| <= exitZ or positive net profit
      if (useConvergence && Math.abs(metrics.zScore) > exitZ && totalPnl <= 0) {
        return {
          ok: false,
          reason: `Exit convergence unmet: |Z| = ${Math.abs(metrics.zScore).toFixed(2)} > ${exitZ.toFixed(2)} and net PnL is non-positive ($${totalPnl.toFixed(2)})`,
        };
      }

      // 2. Dwell time: minimum 4 bars held
      if (useDwell && this.entries.length > 0 && this.bars?.length > 0) {
        const oldestTime = Math.min(...this.entries.map((e) => e.time));
        const barsSince = this.bars.filter((b) => b.time * 1000 >= oldestTime).length;
        if (barsSince < 4) {
          return {
            ok: false,
            reason: `Dwell time unmet: held for ${barsSince} bar${barsSince === 1 ? "" : "s"} < minimum 4 bars`,
          };
        }
      }

      // 3. Bottoming rollover
      if (useBottoming && metrics.prevZScore !== null) {
        if (Math.abs(metrics.zScore) < Math.abs(metrics.prevZScore)) {
          return {
            ok: false,
            reason: `Convergence rollover unmet: |Z| is still dropping towards mean`,
          };
        }
      }

      return { ok: true };
    },

    addVirtualEntry(explicitSide = null) {
      if (!Number.isFinite(this.currentRatio)) {
        if (typeof window.showToast === "function") {
          window.showToast("Asset price not available yet — awaiting market feed", "warning");
        }
        return;
      }
      const sym = this.selectedSymbol || "BTCUSDT";
      let side = 0;
      let dirLabel = "";
      let dirToast = "";
      if (explicitSide === 1 || explicitSide === -1) {
        side = explicitSide;
        dirLabel = side < 0 ? `SHORT ${sym}` : `LONG ${sym}`;
        dirToast = side < 0 ? `▼ Short ${sym} (Sell Rip)` : `▲ Long ${sym} (Buy Dip)`;
      } else {
        const dirSelect = lid("selTrancheDirection");
        const metrics = this.computePriceMetrics();
        side = (metrics && metrics.zScore > 0) ? -1 : 1;
        dirLabel = side < 0 ? `SHORT ${sym}` : `LONG ${sym}`;
        dirToast = side < 0 ? `⚡ Auto: Short ${sym} (Rip Harvester)` : `⚡ Auto: Long ${sym} (Dip Buyer)`;

        if (dirSelect) {
          if (dirSelect.value === "short") {
            side = -1;
            dirLabel = `SHORT ${sym}`;
            dirToast = `▼ Short ${sym} (Sell Rip)`;
          } else if (dirSelect.value === "long") {
            side = 1;
            dirLabel = `LONG ${sym}`;
            dirToast = `▲ Long ${sym} (Buy Dip)`;
          }
        }
      }

      const validation = this.validateVirtualEntryConditions(side);
      if (!validation.ok) {
        if (typeof window.showToast === "function") {
          window.showToast(`⚠️ Paper Entry Blocked: ${validation.reason}. (Toggle condition switch or uncheck 'Enforce Live Conditions' to override)`, "warning");
        }
        return;
      }

      const notional = this.orderNotional(side);
      const entry = { time: Date.now(), symbol: sym, ratio: this.currentRatio, notional, side };
      this.entries.push(entry);
      this.ledger.unshift({ ...entry, action: dirLabel, pnl: null });
      this.save();
      this.renderVirtualState();
      this.renderMarkers();
      this.renderCurrentPositionReferenceLines();
      this.updateGridLadderData();
      this.executionChartFrame?.setStatus(`📄 Paper: ${this.entries.length} open tranches`);

      if (typeof window.showToast === "function") {
        window.showToast(
          `📄 Paper Tranche #${this.entries.length} Added: ${dirToast} @ ${this.formatCryptoPrice(this.currentRatio)} ($${notional} virtual)`,
          "info"
        );
      }
    },

    exitVirtual() {
      if (!this.entries.length || !Number.isFinite(this.currentRatio)) {
        if (typeof window.showToast === "function") {
          window.showToast("No active paper tranches to exit", "warning");
        }
        return;
      }

      const validation = this.validateVirtualExitConditions();
      if (!validation.ok) {
        if (typeof window.showToast === "function") {
          window.showToast(`⚠️ Paper Exit Blocked: ${validation.reason}. (Toggle condition switch or uncheck 'Enforce Live Conditions' to force exit)`, "warning");
        }
        return;
      }

      const count = this.entries.length;
      let totalPnl = 0;
      let totalNotional = 0;
      const closedEntries = [...this.entries];
      const trancheDetails = [];
      closedEntries.forEach((entry, idx) => {
        const pnl = entry.notional * entry.side * (this.currentRatio - entry.ratio) / entry.ratio;
        totalPnl += pnl;
        totalNotional += entry.notional;
        trancheDetails.push({
          idx: idx + 1,
          time: entry.time,
          ratio: entry.ratio,
          notional: entry.notional,
          pnl,
        });
      });
      const firstSide = closedEntries[0]?.side || -1;
      const exitTime = Date.now();
      const campaignKey = `paper:campaign:${exitTime}`;

      this.ledger.unshift({
        time: exitTime,
        ratio: this.currentRatio,
        notional: totalNotional,
        action: "EXIT",
        side: firstSide,
        pnl: totalPnl,
        count,
        is_campaign_exit: true,
        campaignKey,
        tranches: trancheDetails,
      });
      this.entries = [];
      this.save();
      this.renderVirtualState();
      this.renderMarkers();
      this.renderCurrentPositionReferenceLines();
      this.updateGridLadderData();
      this.executionChartFrame?.setStatus(`📄 Paper: ${count} tranches exited · PnL ${totalPnl >= 0 ? "+" : ""}$${totalPnl.toFixed(2)}`);

      if (typeof window.showToast === "function") {
        const pnlText = `${totalPnl >= 0 ? "+" : ""}$${totalPnl.toFixed(2)}`;
        window.showToast(
          `📄 Closed ${count} Paper Tranche${count > 1 ? "s" : ""}: Net PnL ${pnlText}`,
          totalPnl >= 0 ? "success" : "warning"
        );
      }
    },

    renderMarkers() {
      if (!this.series || typeof this.series.setMarkers !== "function") return;
      if (!this.bars.length) return;
      const firstBarTime = Number(this.bars[0]?.time);
      const lastBarTime = Number(this.bars.at(-1)?.time);

      // Consolidate simultaneous/legacy paper exit rows into single campaign markers
      const paperRows = [];
      const exitBucketMap = new Map();
      const sym = this.selectedSymbol || "BTCUSDT";
      const openTimesInLedger = new Set();
      (this.ledger || []).forEach((row) => {
        if (row.symbol && this.selectedSymbol && row.symbol !== this.selectedSymbol) return;
        if (row.action === "EXIT") {
          const bucket = Math.floor((row.time || 0) / 1000);
          const group = exitBucketMap.get(bucket) || [];
          group.push(row);
          exitBucketMap.set(bucket, group);
        } else {
          openTimesInLedger.add(row.time);
          paperRows.push(row);
        }
      });
      (this.entries || []).forEach((entry) => {
        if (entry.symbol && this.selectedSymbol && entry.symbol !== this.selectedSymbol) return;
        if (!openTimesInLedger.has(entry.time)) {
          paperRows.push({
            ...entry,
            action: entry.side < 0 ? `SHORT ${entry.symbol || sym}` : `LONG ${entry.symbol || sym}`,
            pnl: null,
          });
        }
      });
      exitBucketMap.forEach((rows) => {
        if (rows.length === 1 || !this.groupTradesAsRange) {
          rows.forEach((r) => paperRows.push(r));
        } else {
          const totalPnl = rows.reduce((s, r) => s + (Number(r.pnl) || 0), 0);
          const totalNotional = rows.reduce((s, r) => s + (Number(r.notional) || 0), 0);
          paperRows.push({
            ...rows[0],
            notional: totalNotional,
            pnl: totalPnl,
            count: rows.length,
            is_campaign_exit: true,
          });
        }
      });

      const intervalSec = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}[this.interval] || 300;
      const minTime = firstBarTime - intervalSec;
      const maxTime = lastBarTime + intervalSec * 2;

      const paperMarkers = paperRows
        .filter((row) => {
          const tSec = (row.time || 0) / 1000;
          return tSec >= minTime && tSec <= maxTime;
        })
        .slice(0, 40)
        .map((row) => {
        const isExit = row.action === "EXIT";
        const isShort = row.side < 0 || (typeof row.action === "string" && row.action.includes("SHORT"));
        const isSell = isShort ? !isExit : isExit;
        const markerColor = isSell ? "#dc2626" : "#16a34a";
        const markerShape = isExit ? "arrowLeft" : "arrowRight";
        const cntStr = (row.count && row.count > 1) ? ` (${row.count}x)` : "";
        return {
          time: safeAlignTime(this.bars, (row.time || 0) / 1000),
          rawTime: (row.time || 0) / 1000,
          position: isSell ? "aboveBar" : "belowBar",
          color: isSell ? "rgba(220, 38, 38, 0.70)" : "rgba(22, 163, 74, 0.85)",
          activeColor: markerColor,
          shape: markerShape,
          text: "",
          hoverText: isExit
            ? `${isShort ? "COVER" : "SELL"}${cntStr} ${row.ratio ? this.formatCryptoPrice(row.ratio) : ""}${row.pnl != null ? " · " + (row.pnl >= 0 ? "+" : "") + "$" + row.pnl.toFixed(2) : ""}`
            : `${isShort ? "SHORT" : "BUY"} ${row.ratio ? this.formatCryptoPrice(row.ratio) : ""} ($${(row.notional || 0).toFixed(0)})`,
          source: "virtual",
          hypothetical: true,
          is_paper: true,
          is_entry: !isExit,
          is_campaign_exit: Boolean(row.is_campaign_exit || (row.count && row.count > 1)),
          count: row.count || 1,
          direction: isShort ? "short" : "long",
          ratio: row.ratio,
          entry_price: row.ratio,
          exit_price: isExit ? row.ratio : null,
          pnl: row.pnl,
        };
        });
      let rawMarkers = [
        ...(this.actualMarkers || []),
        ...paperMarkers,
        ...(this.backtestMarkers || []),
      ].sort((a, b) => (a.time - b.time) || (a.is_entry === false ? 1 : -1));

      const openPairs = new Map();
      let pairSequence = 0;
      rawMarkers.forEach((marker, index) => {
        if (marker.is_signal && !marker.is_simulated_fill) return;
        const dir = marker.direction || (marker.shape === "arrowDown" ? (marker.is_entry !== false ? "short" : "long") : (marker.is_entry !== false ? "long" : "short"));
        const stream = `${marker.source || "trade"}:${marker.backtest ? "backtest" : (marker.is_paper ? "paper" : "live")}:${dir}`;
        const stack = openPairs.get(stream) || [];

        if (marker.is_entry !== false) {
          stack.push(marker);
          openPairs.set(stream, stack);
        } else {
          let closedEntries = [];

          // 1. If this exit marker has a pre-assigned pairKey matching an entry in the stack, pair 1-to-1
          let preMatchedIdx = -1;
          if (marker.pairKey) {
            preMatchedIdx = stack.findIndex((e) => e.pairKey === marker.pairKey);
          }

          if (preMatchedIdx >= 0) {
            closedEntries = [stack.splice(preMatchedIdx, 1)[0]];
            if (closedEntries[0]?.direction && !marker.direction) marker.direction = closedEntries[0].direction;
          } else {
            // 2. Otherwise match: only true multi-tranche campaigns close multiple entries
            const isCampaign = Boolean(
              marker.is_campaign_exit
              || (marker.count && marker.count > 1 && marker.count >= stack.length)
            );

            if (isCampaign) {
              closedEntries = [...stack];
              stack.length = 0;
            } else if (marker.count && marker.count > 1) {
              const n = Math.min(marker.count, stack.length);
              closedEntries = stack.splice(-n);
            } else {
              const entry = stack.pop();
              if (entry) closedEntries = [entry];
            }

            pairSequence += 1;
            const assignedPairKey = marker.pairKey || `${stream}:pair:${pairSequence}`;
            marker.pairKey = assignedPairKey;

            if (closedEntries.length > 0) {
              closedEntries.forEach((entry) => {
                if (!entry.pairKey) entry.pairKey = assignedPairKey;
                if (!entry.direction && marker.direction) entry.direction = marker.direction;
              });
              if (closedEntries[0]?.direction && !marker.direction) marker.direction = closedEntries[0].direction;
            } else if (!marker.pairKey) {
              marker.pairKey = `${stream}:unmatched:${index}`;
            }
          }
          openPairs.set(stream, stack);
        }
      });

      openPairs.forEach((stack, stream) => {
        stack.forEach((entry) => {
          if (!entry.pairKey) {
            pairSequence += 1;
            entry.pairKey = `${stream}:open:${pairSequence}`;
          }
        });
      });

      rawMarkers = rawMarkers
        .map((marker) => ({ ...marker, text: "" }))
        .map((marker, index) => ({
          ...marker,
          markerKey: `${marker.source || "trade"}:${marker.backtest ? "backtest" : "live"}:${marker.time}:${index}`,
        }));

      if (this.selectedExecutionMarkerKey && !rawMarkers.some((marker) => marker.markerKey === this.selectedExecutionMarkerKey)) {
        this.selectedExecutionMarkerKey = null;
        this.selectedExecutionMarkerTime = null;
      }

      this.rawExecutionMarkers = rawMarkers;
      this.executionChartController?.setExecutions(rawMarkers);

      this.updateMarkerState(this.activeHoveredExecutionMarkerTime);
      window.requestAnimationFrame(() => this.renderTradeMarkerTargets());
    },

    updateMarkerButtons() {
      this.executionChartController?.setVisibility("actual", this.showActualMarkers);
      this.executionChartController?.setVisibility("virtual", this.showVirtualMarkers);
      this.executionChartFrame?.setVisibility("actual", this.showActualMarkers);
      this.executionChartFrame?.setVisibility("virtual", this.showVirtualMarkers);
      this.executionChartFrame?.setGrouping?.(this.groupTradesAsRange);
      this.updateMarkerState(this.activeHoveredExecutionMarkerTime);
      this.renderTradeMarkerTargets();
      if (this.activeHoveredExecutionMarkerTime === null) {
        this.renderCurrentPositionReferenceLines();
      }
    },

    setTradeGrouping(asRange) {
      this.groupTradesAsRange = Boolean(asRange);
      safeStorage.setItem("crypto_group_trades_as_range", this.groupTradesAsRange ? "true" : "false");
      this.executionChartFrame?.setGrouping?.(this.groupTradesAsRange);
      this.renderTradeMarkerTargets();
      this.renderTradeTriangles();
    },

    toggleMA(period) {
      this.maVisibility[period] = !this.maVisibility[period];
      this.maSeries[period]?.applyOptions({ visible: this.maVisibility[period] });
      this.maExtremumHoverSeries?.[period]?.applyOptions({ visible: this.maVisibility[period] });
      if (!this.maVisibility[period]) this.maExtremumHoverSeries?.[period]?.setData([]);
      const legend = lid(`legendShortMa${period}`);
      if (legend) { legend.style.opacity = this.maVisibility[period] ? "1" : ".35"; legend.style.textDecoration = this.maVisibility[period] ? "none" : "line-through"; }
    },

    replayRefreshKey(settings = this.replaySettings()) {
      // Live candles, quotes, account status, and P&L refresh independently.
      // Paper replay changes only when its explicit symbol/interval/rules change.
      return new URLSearchParams(settings).toString();
    },

    runBacktestIfChanged() {
      const key = this.replayRefreshKey();
      if ((key === this._lastReplayRefreshKey && this.latestReplayConditionResult && this.replayConditionSignature === key) || key === this._pendingReplayRefreshKey) return;
      return this.runBacktest();
    },

    async runBacktest() {
      const requestId = this.backtestRequestId = (this.backtestRequestId || 0) + 1;
      this.replayLoading = true;
      this.replayError = null;
      window.beginMainTabLoading?.("crypto");
      let requestedSettings;
      const summary = lid("dynamicBacktestStatus");
      const button = lid("btnRerunDynamicBacktest");
      if (button) button.disabled = true;
      if (summary) summary.textContent = "Calculating strategy signals…";
      this.executionChartFrame?.setStatus("⏳ Calculating paper replay…");
      this.backtestMarkers = [];
      this.setEntryTrendLoading("replay updating…");
      this.latestReplayConditionResult = null;
      this.replayConditionSignature = null;
      const targets = lid("tradeMarkerTargets");
      if (targets) targets.textContent = "";
      const svg = lid("tradeTrianglesLayer");
      if (svg) svg.innerHTML = "";
      this.renderMarkers();
      this.renderCurrentPositionReferenceLines();
      try {
        const macroPeriod = $("crypto_macroMaPeriodSlider") || lid("macroMaPeriod");
        if (this.currentParadigm === "ma_proximity" && window.TerminalCommon.invalidMaProximityInput("crypto_"))
          throw new Error("Check the SMA periods in Entry conditions");
        if (!["ou_quant", "ma_proximity"].includes(this.currentParadigm) && macroPeriod && !macroPeriod.checkValidity())
          throw new Error("Hourly MA period must be an integer between 2 and 120");
        const settings = this.replaySettings();
        requestedSettings = settings;
        const replayKey = this.replayRefreshKey(settings);
        this._pendingReplayRefreshKey = replayKey;
        this.updateMaAndDiffs(this.bars);
        this.updateRulesMatchStatus();
        const trendSlope = settings.trend_slope_min;
        const trendPullback = settings.trend_pullback_dist;
        const toggles = new URLSearchParams(settings);
        const data = await window.TerminalCommon.fetchReplay(api, `/api/crypto/backtest?${toggles}`);
        if (requestId !== this.backtestRequestId || JSON.stringify(settings) !== JSON.stringify(this.replaySettings())) return;
        if (!data?.success) throw new Error(data?.error || "Replay data unavailable");
        if (!data.latest_conditions || !data.latest_condition_time) throw new Error("Completed-candle condition results unavailable. Use Rerun Paper to retry.");
        this.applyEntryTrend(data.entry_trend);
        this.latestReplayConditionResult = data;
        this.replayConditionSignature = new URLSearchParams(settings).toString();
        this.updateRulesMatchStatus();
        this._lastReplayRefreshKey = replayKey;
        const pName = this.paradigms[this.currentParadigm]?.name || "Virtual";
        this.backtestMarkers = (data.trades || []).flatMap((trade, tradeIndex) => [
          {
            time: safeAlignTime(this.bars, trade.entry_time),
            rawTime: trade.entry_time,
            position: trade.side < 0 ? "aboveBar" : "belowBar",
            color: trade.side < 0 ? "rgba(220,38,38,.85)" : "rgba(22,163,74,.85)",
            shape: trade.side < 0 ? "arrowDown" : "arrowUp",
            text: "",
            hoverText: `${trade.side < 0 ? "SHORT" : "BUY"} ${trade.entry ? this.formatCryptoPrice(trade.entry) : ""}`,
            source: "virtual",
            hypothetical: true,
            backtest: true,
            pairKey: `backtest:${tradeIndex}`,
            direction: trade.side < 0 ? "short" : "long",
            is_entry: true,
            entry_price: trade.entry,
            ratio: trade.entry,
          },
          {
            time: safeAlignTime(this.bars, trade.exit_time),
            rawTime: trade.exit_time,
            position: trade.side < 0 ? "belowBar" : "aboveBar",
            color: trade.side < 0 ? "rgba(22,163,74,.85)" : "rgba(220,38,38,.85)",
            shape: trade.side < 0 ? "arrowUp" : "arrowDown",
            text: "",
            hoverText: `${trade.side < 0 ? "COVER" : "SELL"} ${trade.exit ? this.formatCryptoPrice(trade.exit) : ""} · ${trade.pnl_pct >= 0 ? "+" : ""}${trade.pnl_pct.toFixed(2)}% pre-fee`,
            source: "virtual",
            hypothetical: true,
            backtest: true,
            pairKey: `backtest:${tradeIndex}`,
            direction: trade.side < 0 ? "short" : "long",
            is_entry: false,
            entry_price: trade.entry,
            exit_price: trade.exit,
            ratio: trade.exit,
            pnl_pct: trade.pnl_pct,
          },
        ]);
        this.backtestMarkers.push(...(data.open_positions || []).map((entry, index) => ({
          time: safeAlignTime(this.bars, entry.entry_time),
          rawTime: entry.entry_time,
          position: entry.side < 0 ? "aboveBar" : "belowBar",
          color: entry.side < 0 ? "rgba(220,38,38,.85)" : "rgba(22,163,74,.85)",
          shape: entry.side < 0 ? "arrowDown" : "arrowUp", text: "", source: "virtual", hypothetical: true, backtest: true,
          pairKey: `backtest:open:${entry.entry_time}:${index}`,
          direction: entry.side < 0 ? "short" : "long", is_entry: true, is_open: true,
          entry_price: entry.entry, ratio: entry.entry,
          unrealized_pnl_pct: entry.unrealized_pnl_pct,
          hoverText: `${entry.side < 0 ? "SHORT" : "BUY"} ${this.formatCryptoPrice(entry.entry)} · OPEN · unrealized ${entry.unrealized_pnl_pct >= 0 ? "+" : ""}${entry.unrealized_pnl_pct.toFixed(2)}% pre-fee`,
        })));
        // Entry arrows represent condition matches, not position fills.
        this.backtestMarkers = this.backtestMarkers.filter((marker) => !marker.is_entry);
        const signalLinks = TerminalCommon.replaySignalLinks(data);
        this.backtestMarkers.push(...(data.entry_signals || []).map((signal, index) => ({
          time: safeAlignTime(this.bars, signal.time), rawTime: signal.time,
          position: signal.side < 0 ? "aboveBar" : "belowBar",
          color: signal.side < 0 ? "rgba(220,38,38,.85)" : "rgba(22,163,74,.85)",
          shape: signal.side < 0 ? "arrowDown" : "arrowUp", text: "",
          source: "virtual", hypothetical: true, backtest: true,
          pairKey: `backtest:signal:${signal.time}:${index}`,
          ...signalLinks.get(`${Number(signal.time)}:${Number(signal.side)}`),
          direction: signal.side < 0 ? "short" : "long", is_entry: true, is_signal: true,
          entry_price: signal.price, ratio: signal.price,
          hoverText: `${signal.side < 0 ? "SHORT" : "BUY"} CONDITION ${this.formatCryptoPrice(signal.price)}`,
        })));
        this.renderMarkers();
        this.renderCurrentPositionReferenceLines();
        const tradesCount = (data.trades || []).length;
        const openCount = (data.open_positions || []).length;
        const signalCount = (data.entry_signals || []).length;
        if (signalCount + tradesCount + openCount > 0) {
          const winRate = Number(data.summary?.win_rate || 0).toFixed(0);
          this.executionChartFrame?.setStatus(`✓ ${signalCount} entry signals · ${tradesCount} paper trades (${winRate}% win) · ${openCount} open`);
        } else {
          this.executionChartFrame?.setStatus("0 paper replay trades in window (conditions not met)");
        }
        const sharedSignal = ["shared_live_ou", "shared_live_grid"].includes(data.metrics?.signal_engine);
        if (summary) summary.innerHTML = `[<strong>PAPER · ${pName} · ${this.selectedSymbol || "BTCUSDT"} · ${this.interval}</strong>] <strong>${signalCount}</strong> entry signals · <strong>${data.summary.trades}</strong> closed trades · <strong>${data.summary.win_rate.toFixed(1)}%</strong> wins · realized return sum <strong>${data.summary.net_pct.toFixed(3)}%</strong> · <strong>${data.open_positions?.length || 0}</strong> open · unrealized return sum <strong>${Number(data.summary.unrealized_pct || 0).toFixed(3)}%</strong> · <em>${sharedSignal ? "shared live signal timing" : "paper replay"}; price signals only, costs excluded</em>`;

        if (data.metrics && this.currentParadigm === "ou_quant") {
          const thetaEl = $("crypto_valOuTheta");
          if (thetaEl && data.metrics.avg_theta) thetaEl.textContent = `${data.metrics.avg_theta.toFixed(4)} / bar`;
          const hlEl = $("crypto_valOuHalfLife");
          if (hlEl && data.metrics.avg_half_life_bars) hlEl.textContent = `${data.metrics.avg_half_life_bars} bars (${data.metrics.half_life_mins}m)`;
          const slopeEl = $("crypto_valOuMacroSlope");
          if (slopeEl) {
            const slope = data.latest_evaluation?.macro_ema_slope;
            slopeEl.textContent = slope == null ? "Insufficient bars" : `${Number(slope).toFixed(4)} pp`;
          }
          const zEl = $("crypto_valOuZScore");
          if (zEl) {
            const z = data.latest_evaluation?.z;
            zEl.textContent = z == null ? "Insufficient bars" : `${Number(z) >= 0 ? "+" : ""}${Number(z).toFixed(3)}σ`;
          }
        } else if (data.metrics && this.currentParadigm === "trend_pullback") {
          const slopeEl = $("crypto_valTrendSlope");
          if (slopeEl && data.metrics.latest_slope != null) {
            slopeEl.textContent = `${data.metrics.latest_slope >= 0 ? "+" : ""}${data.metrics.latest_slope.toFixed(5)} / bar`;
            slopeEl.style.color = data.metrics.latest_slope >= trendSlope ? "#16a34a" : (data.metrics.latest_slope <= -trendSlope ? "#dc2626" : "#475569");
          }
          const tlEl = $("crypto_valTrendlinePrice");
          if (tlEl && data.metrics.latest_trendline != null) tlEl.textContent = this.formatCryptoPrice(data.metrics.latest_trendline);
          const distEl = $("crypto_valTrendDistance");
          if (distEl && data.metrics.latest_distance != null) {
            distEl.textContent = `${data.metrics.latest_distance >= 0 ? "+" : ""}${data.metrics.latest_distance.toFixed(3)}%`;
            distEl.style.color = Math.abs(data.metrics.latest_distance) >= trendPullback ? "#7c3aed" : "#0f172a";
          }
          const badgeEl = $("crypto_valTrendRegimeBadge");
          if (badgeEl && data.metrics.macro_regime) {
            badgeEl.textContent = `REGIME: ${data.metrics.macro_regime}`;
            badgeEl.style.background = data.metrics.macro_regime === "UPTREND" ? "#dcfce7" : (data.metrics.macro_regime === "DOWNTREND" ? "#fee2e2" : "#f1f5f9");
            badgeEl.style.color = data.metrics.macro_regime === "UPTREND" ? "#166534" : (data.metrics.macro_regime === "DOWNTREND" ? "#991b1b" : "#475569");
          }
        } else if (data.metrics && this.currentParadigm === "ma_acceleration") {
          const velEl = $("crypto_valMaVelocity");
          if (velEl && data.metrics.latest_slope != null) {
            const slope = Number(data.metrics.latest_slope);
            velEl.textContent = `${slope >= 0 ? "+" : ""}${slope.toFixed(4)} / bar`;
            velEl.style.color = slope > 0 ? "#16a34a" : (slope < 0 ? "#dc2626" : "#475569");
          }
          const accEl = $("crypto_valMaAcceleration");
          if (accEl && data.metrics.latest_acceleration != null) {
            const accel = Number(data.metrics.latest_acceleration);
            accEl.textContent = `${accel >= 0 ? "+" : ""}${accel.toFixed(5)} / bar²`;
            accEl.style.color = accel > 0 ? "#0284c7" : (accel < 0 ? "#dc2626" : "#475569");
          }
          const maEl = $("crypto_valMaCurrentLevel");
          if (maEl && data.metrics.latest_ma != null) {
            maEl.textContent = this.formatCryptoPrice(data.metrics.latest_ma);
          }
          const gapEl = $("crypto_valMaPriceGap");
          if (gapEl && data.metrics.price_vs_ma_pct != null) {
            const gap = Number(data.metrics.price_vs_ma_pct);
            gapEl.textContent = `${gap >= 0 ? "+" : ""}${gap.toFixed(3)}%`;
            gapEl.style.color = gap < 0 ? "#16a34a" : "#dc2626";
          }
          const badgeEl = $("crypto_valMaAccelRegimeBadge");
          if (badgeEl && data.metrics.latest_slope != null && data.metrics.latest_acceleration != null) {
            const slope = Number(data.metrics.latest_slope);
            const accel = Number(data.metrics.latest_acceleration);
            const isRisingAcc = slope > 0 && accel > 0;
            const isFallingDec = slope < 0 && accel < 0;
            badgeEl.textContent = isRisingAcc ? "🚀 RISING & ACCELERATING" : (isFallingDec ? "🔻 FALLING & DECELERATING" : "⚖️ DRIFTING / FLAT");
            badgeEl.style.background = isRisingAcc ? "#dcfce7" : (isFallingDec ? "#fee2e2" : "#f1f5f9");
            badgeEl.style.color = isRisingAcc ? "#166534" : (isFallingDec ? "#991b1b" : "#475569");
          }
        } else if (data.metrics && this.currentParadigm === "golden_death_cross") {
          const fastMaEl = $("crypto_valCrossFastMa");
          if (fastMaEl && data.metrics.fast_ma != null) {
            fastMaEl.textContent = this.formatCryptoPrice(data.metrics.fast_ma);
          }
          const slowMaEl = $("crypto_valCrossSlowMa");
          if (slowMaEl && data.metrics.slow_ma != null) {
            slowMaEl.textContent = this.formatCryptoPrice(data.metrics.slow_ma);
          }
          const spreadEl = $("crypto_valCrossSpread");
          if (spreadEl && data.metrics.spread_bps != null) {
            const spreadBps = Number(data.metrics.spread_bps);
            const spreadPct = Number(data.metrics.spread_pct ?? 0);
            spreadEl.textContent = `${spreadBps >= 0 ? "+" : ""}${spreadBps.toFixed(1)} bps (${spreadPct >= 0 ? "+" : ""}${spreadPct.toFixed(2)}%)`;
            spreadEl.style.color = spreadBps > 0 ? "#16a34a" : (spreadBps < 0 ? "#dc2626" : "#475569");
          }
          const regimeEl = $("crypto_valCrossRegime");
          if (regimeEl && data.metrics.regime != null) {
            regimeEl.textContent = data.metrics.regime;
            regimeEl.style.color = data.metrics.regime === "GOLDEN_CROSS" ? "#16a34a" : (data.metrics.regime === "DEATH_CROSS" ? "#dc2626" : "#475569");
          }
          const badgeEl = $("crypto_valCrossStateBadge");
          if (badgeEl && data.metrics.regime != null) {
            const isGolden = data.metrics.regime === "GOLDEN_CROSS";
            const isDeath = data.metrics.regime === "DEATH_CROSS";
            badgeEl.textContent = isGolden ? "⚔️ GOLDEN CROSS (BULLISH)" : (isDeath ? "💀 DEATH CROSS (BEARISH)" : "⚖️ PARALLEL / NEUTRAL");
            badgeEl.style.background = isGolden ? "#dcfce7" : (isDeath ? "#fee2e2" : "#f1f5f9");
            badgeEl.style.color = isGolden ? "#166534" : (isDeath ? "#991b1b" : "#475569");
            badgeEl.style.borderColor = isGolden ? "#86efac" : (isDeath ? "#fca5a5" : "#cbd5e1");
          }
        }
      } catch (error) {
        if (requestId === this.backtestRequestId) {
          this.replayError = error.message || "Condition replay unavailable";
          this.latestReplayConditionResult = null;
          this.backtestMarkers = [];
          const layer = $("cryptoTrendBandLayer");
          if (layer) layer.style.opacity = "1";
          this.renderTrendRanges();
          this.renderMarkers();
          this.renderCurrentPositionReferenceLines();
          this.updateRulesMatchStatus();
          if (summary) summary.textContent = error.message;
          this.executionChartFrame?.setStatus(`⚠️ Replay failed: ${error.message || "error"}`);
        }
      } finally {
        if (requestId === this.backtestRequestId) {
          this._pendingReplayRefreshKey = null;
          this.replayLoading = false;
          window.updateMainTabLoading?.("crypto");
          // Status synchronization can change the inputs while a request runs.
          // A discarded response must not leave conditions without a replacement.
          if (requestedSettings && !this.replayError && JSON.stringify(requestedSettings) !== JSON.stringify(this.replaySettings()))
            setTimeout(() => this.runBacktestIfChanged(), 0);
          if (button) button.disabled = false;
        }
      }
    },

    save() { safeStorage.setItem(STORAGE_KEY, JSON.stringify({ entries: this.entries, ledger: this.ledger.slice(0, 100) })); },

    tradeExposure(trade) {
      if (trade?.symbol && trade?.qty != null && trade?.price != null) {
        const gross = Math.abs(Number(trade.notional_usd ?? (Number(trade.qty) * Number(trade.price))));
        return { adr: gross, domestic: 0, gross, margin: gross };
      }
      const ratio = Math.abs(Number(trade.exit_ratio || trade.entry_ratio || trade.ratio || this.currentRatio || 0));
      const configured = Math.abs(Number(trade.notional_usd || trade.notional || 0));
      const adrQty = Math.abs(Number(trade.adr_qty || 0));
      const domesticQty = Math.abs(Number(trade.domestic_qty || 0));
      const adrPrice = Math.abs(Number(trade.adr_price || trade.orders?.first_leg?.fill_price || trade.orders?.first_leg?.reference_price || 0));
      const domesticPrice = Math.abs(Number(trade.domestic_price || trade.orders?.second_leg?.fill_price || trade.orders?.second_leg?.reference_price || 0));
      const adr = Math.abs(Number(trade.adr_notional_usd || 0)) || (adrQty && adrPrice ? adrQty * adrPrice : configured);
      const domestic = Math.abs(Number(trade.domestic_notional_usd || 0)) || (domesticQty && domesticPrice ? domesticQty * domesticPrice : (adr && ratio ? adr * 100 / ratio : configured));
      const gross = Math.abs(Number(trade.gross_notional_usd || 0)) || adr + domestic;
      const margin = Math.abs(Number(trade.margin_usd || 0)) || gross;
      return { adr, domestic, gross, margin };
    },

    retainVerifiedRealizedSnapshot(bot) {
      if (!bot) return bot;
      const count = Number(bot.verified_exit_count);
      const pnl = Number(bot.verified_realized_pnl_usd);
      const reconciliation = bot.pnl_reconciliation;
      const completeSnapshot = reconciliation && !reconciliation.error
        && Number.isFinite(count) && Number.isFinite(pnl)
        && Number.isFinite(Number(reconciliation.total_exits));
      if (completeSnapshot) {
        this._verifiedRealizedSnapshot = {
          count, pnl,
          reconciliation: { ...reconciliation, stale: false },
        };
        return bot;
      }
      const snapshot = this._verifiedRealizedSnapshot;
      if (!snapshot) return bot;
      const history = Array.isArray(bot.execution_history) ? bot.execution_history : [];
      const currentExitCount = history.filter(row => row.event === "EXIT" || row.is_exit).length;
      return {
        ...bot,
        verified_exit_count: snapshot.count,
        verified_realized_pnl_usd: snapshot.pnl,
        pnl_reconciliation: {
          ...snapshot.reconciliation,
          total_exits: Math.max(Number(snapshot.reconciliation.total_exits) || 0, currentExitCount),
          stale: true,
          error: reconciliation?.error,
        },
      };
    },

    verifiedRealizedSummary() {
      const serverPnl = Number(this.botState?.verified_realized_pnl_usd);
      const serverCount = Number(this.botState?.verified_exit_count);
      if (Number.isFinite(serverPnl) && Number.isFinite(serverCount)) {
        return { pnl: serverPnl, count: serverCount,
          stale: Boolean(this.botState?.pnl_reconciliation?.stale) };
      }
      const history = Array.isArray(this.botState?.execution_history) ? this.botState.execution_history : [];
      const exits = history.filter((trade) => (trade.event === "EXIT" || trade.is_exit)
        && (trade.pnl_authoritative || trade.pnl_source === "LIGHTER_REALIZED_PNL"));
      return {
        pnl: exits.reduce((sum, trade) => sum + Number(trade.net_pnl_usd ?? trade.pnl ?? 0), 0),
        count: exits.length, stale: false,
      };
    },

    renderVirtualState() {
      const hasLiveExposure = (this.livePositions || []).some((pos) => Math.abs(Number(pos.position_amt ?? pos.size ?? 0)) > 1e-6);
      const showExchangeState = this.mode === "live" || Boolean(this.botState?.enabled) || hasLiveExposure;
      if (showExchangeState) {
        if (!(this.accountDataReady || this.liveVenue?.authenticated === true)) {
          TerminalCommon.setTerminalAccountLoading("crypto_", "BINANCE ACCOUNT LOADING");
          return;
        }
        this.setText("lblUnrealizedPnl", "Bot Realized Net PnL · ex funding");
        const col = this.liveVenue?.collateral != null ? Number(this.liveVenue.collateral) : null;
        const validTranches = (this.botState?.tranches || []).filter(t => Number(t.qty) > 0);
        const liveUnrealized = (this.livePositions || []).reduce((acc, pos) => acc + Number(pos.unrealized_pnl || 0), 0);
        const openLive = (this.livePositions || []).filter(p => Math.abs(Number(p.position_amt ?? p.size ?? 0)) > 1e-6);
        const liveGross = openLive.reduce((sum, pos) => {
          const quantity = Math.abs(Number(pos.position_amt ?? pos.size ?? 0));
          const mark = Number(pos.mark_price || pos.avg_entry_price || pos.entry_price || pos.price || 0);
          return sum + (Math.abs(Number(pos.notional || 0)) || quantity * mark);
        }, 0);
        const pnlPct = col > 0 ? (liveUnrealized / col) * 100 : (liveGross > 0 ? (liveUnrealized / liveGross) * 100 : 0);
        const pnlPctSign = pnlPct > 0 ? "+" : (pnlPct < 0 ? "-" : (liveUnrealized < 0 ? "-" : (liveUnrealized > 0 ? "+" : "")));
        const pnlAmountSign = liveUnrealized >= 0 ? "+" : "-";
        const pnlText = `${pnlAmountSign}$${Math.abs(liveUnrealized).toFixed(2)} (${pnlPctSign}${Math.abs(pnlPct).toFixed(2)}%)`;
        const realized = this.verifiedRealizedSummary();
        const realizedSign = realized.pnl >= 0 ? "+" : "";
        this.setText("valAccountEquity", col != null ? `$${col.toFixed(2)}` : "—");
        this.setText("badgeEquitySource", col != null ? "REAL FUTURES" : "UNAVAILABLE");
        const actualFreeMargin = this.liveVenue?.available_margin;
        this.setText("valActivePairs", `${openLive.length} Open on Exchange`);
        const maxTranches = (this.botState?.max_tranches === null ? Infinity : Number(this.botState?.max_tranches ?? 5));
        this.setText("valHedgedTranches", `${validTranches.length} / ${Number.isFinite(maxTranches) ? maxTranches : "Unlimited"} Campaign Slots`);
        this.setText("valHedgedQuantities", `Selected contract $${liveGross.toFixed(2)} USDT`);
        this.setText("valHedgedCombinedPnl", pnlText);
        const pnlEl = lid("valHedgedCombinedPnl");
        if (pnlEl) pnlEl.style.color = liveUnrealized > 0 ? "#16a34a" : (liveUnrealized < 0 ? "#dc2626" : "#0f172a");
        const execStatus = this.botState?.blocked_reason || this.botState?.last_error;
        this.setText("valHedgedPnlSubtitle", execStatus
          ? `Execution status: ${execStatus}`
          : (validTranches.length > 0 ? "Exchange unrealized PnL; fees excluded" : "No bot-owned open tranche"));
        const totalExits = Number(this.botState?.pnl_reconciliation?.total_exits ?? realized.count);
        this.setText("valUnrealizedPnl", realized.count
          ? `${realizedSign}$${realized.pnl.toFixed(2)} · ${realized.count}/${totalExits} verified exits${realized.stale ? " · last verified" : ""}`
          : "— (fees / realized PnL not reconciled)");
        const realizedEl = lid("valUnrealizedPnl");
        if (realizedEl) realizedEl.style.color = realized.pnl > 0 ? "#16a34a" : (realized.pnl < 0 ? "#dc2626" : "#64748b");
        this.setText("countPositions", String(openLive.length));

        const body = lid("activePositionsBody");
        const positionSummary = lid("activePositionsSummary");
        if (positionSummary) {
          const liveRisk = this.botState?.risk_capacity || {};
          const liveLevCap = Number(liveRisk.gross_leverage_cap || 8);
          positionSummary.innerHTML = `<span>Selected contract <b>$${liveGross.toFixed(2)} USDT</b></span><span>Futures equity <b>${col != null ? `$${col.toFixed(2)}` : "unavailable"}</b></span><span>Available margin <b>${actualFreeMargin != null ? `$${Number(actualFreeMargin).toFixed(2)}` : "unavailable"}</b></span><span style="color:#64748b">Authenticated exchange account</span>`;
        }
        if (body) {
          if (openLive.length) {
            body.innerHTML = openLive.map((pos, idx) => {
              const sym = pos.symbol || (Number(pos.market_id) === 216 ? "SOLUSDT" : this.selectedSymbol);
              const rawSize = Number(pos.position_amt ?? pos.size ?? 0);
              const sign = pos.sign != null ? Number(pos.sign) : (rawSize < 0 ? -1 : 1);
              const isLong = sign === 1;
              const signedSize = sign === -1 ? -Math.abs(rawSize) : Math.abs(rawSize);
              const pnl = Number(pos.unrealized_pnl || 0);
              const price = Number(pos.avg_entry_price || pos.entry_price || pos.price || 0);
              const mark = Number(pos.mark_price || pos.price || price);
              const notional = Math.abs(Number(pos.notional || 0)) || Math.abs(rawSize) * mark;
              const lev = Number(pos.leverage || this.botState?.gross_leverage_cap || 1);
              const margin = Math.abs(Number(pos.initial_margin || 0)) || (lev > 0 ? notional / lev : notional);
              let roePct = Number(pos.roe_percent);
              if (!Number.isFinite(roePct) || (roePct === 0 && pnl !== 0)) {
                roePct = margin > 0 ? (pnl / margin) * 100 : (notional > 0 ? (pnl / notional) * 100 : 0);
              }
              const roeSign = roePct > 0 ? "+" : (roePct < 0 ? "-" : (pnl < 0 ? "-" : (pnl > 0 ? "+" : "")));
              const roeFormatted = `${roeSign}${Math.abs(roePct).toFixed(3)}%`;
              const sideBadge = isLong
                ? '<span style="color:#16a34a;font-weight:800;background:#dcfce7;padding:2px 6px;border-radius:4px;">LONG</span>'
                : '<span style="color:#dc2626;font-weight:800;background:#fee2e2;padding:2px 6px;border-radius:4px;">SHORT</span>';
              return `<tr><td>L-${idx + 1}</td><td><strong>${sym}</strong></td><td>${sideBadge}</td><td style="font-family:monospace">${signedSize > 0 ? "+" : ""}${signedSize.toFixed(4)}</td><td>$${price.toFixed(price > 500 ? 3 : 2)}</td><td><b>$${notional.toFixed(2)}</b> USDT</td><td>$${margin.toFixed(2)}</td><td style="font-weight:700;color:${pnl >= 0 ? "#16a34a" : "#dc2626"}">${pnl >= 0 ? "+" : "-"}$${Math.abs(pnl).toFixed(4)}<br><small>${roeFormatted}</small></td></tr>`;
            }).join("");
          } else {
            body.innerHTML = '<tr><td colspan="8" style="text-align:center;color:#64748b;padding:24px 16px;line-height:1.6;">No selected-contract Futures position on the exchange.</td></tr>';
          }
        }
        this.updateLeverageMetrics();
        this.renderExecutionHistory();
        return;
      }

      const total = this.entries.reduce((sum, entry) => sum + entry.notional, 0);
      this.setText("lblUnrealizedPnl", "Paper Unrealized PnL");
      const accountCollateral = this.liveVenue?.collateral == null ? null : Number(this.liveVenue.collateral);
      this.setText("valAccountEquity", accountCollateral != null && Number.isFinite(accountCollateral) ? `$${accountCollateral.toFixed(2)}` : "—");
      this.setText("badgeEquitySource", accountCollateral != null ? "REAL FUTURES" : "UNAVAILABLE");
      this.setText("valHedgedTranches", `${this.entries.length} / 8 Grid Units`);
      const paperGross = total;
      this.setText("valHedgedQuantities", `Gross $${paperGross.toFixed(2)} virtual · Margin $${paperGross.toFixed(2)}`);
      this.setText("valHedgedCombinedPnl", this.virtualPnlText());
      this.setText("valHedgedPnlSubtitle", this.entries.length > 0 ? "Simulated Single-Leg Position" : "No active paper tranches");
      this.setText("valActivePairs", this.entries.length ? `${this.entries.length} Active Rungs` : "0 Open (Flat)");
      this.setText("valUnrealizedPnl", this.virtualPnlText());
      this.setText("countPositions", String(this.entries.length));
      const body = lid("activePositionsBody");
      const positionSummary = lid("activePositionsSummary");
      if (positionSummary) positionSummary.innerHTML = `<span>Paper bankroll <b>$10,000.00</b></span><span>Paper gross size <b>$${paperGross.toFixed(2)}</b></span><span>Est. paper margin <b>$${paperGross.toFixed(2)}</b></span><span style="color:#64748b">Simulation only</span>`;
      if (body) body.innerHTML = this.entries.length ? this.entries.map((entry, index) => {
        const gross = Number(entry.notional || 0);
        const sym = entry.symbol || this.selectedSymbol || "BTCUSDT";
        const base = sym.replace("USDT", "");
        const sideBadge = entry.side < 0
          ? '<span style="color:#dc2626;font-weight:800;background:#fee2e2;padding:2px 6px;border-radius:4px;">SHORT</span>'
          : '<span style="color:#16a34a;font-weight:800;background:#dcfce7;padding:2px 6px;border-radius:4px;">LONG</span>';
        const qty = entry.ratio > 0 ? (gross / entry.ratio) : 0;
        return `<tr><td>G-${index + 1}</td><td><strong>${sym} Perp</strong></td><td>${sideBadge}</td><td style="font-family:monospace">${this.formatCryptoQty(qty)} ${base}</td><td style="font-family:monospace">${this.formatCryptoPrice(entry.ratio)}</td><td><b>$${gross.toFixed(2)}</b></td><td>$${gross.toFixed(2)}</td><td>${this.virtualPnlText()}</td></tr>`;
      }).join("") : '<tr><td colspan="8" style="text-align:center;color:#94a3b8;padding:20px;">No active crypto positions</td></tr>';
      this.updateLeverageMetrics();
      this.renderExecutionHistory();
    },

    renderExecutionHistory() {
      const historyBody = lid("executionHistoryBody");
      if (!historyBody) return;

      const normalized = Array.isArray(this.botState?.execution_history) ? this.botState.execution_history : [];
      const legacy = Array.isArray(this.botState?.history) ? this.botState.history : [];
      const history = normalized.length ? normalized : legacy;
      if (history.length) {
        const persistedCount = Number(this.botState?.history_event_count || history.length);
        this.setText("countOrderLog", String(persistedCount));
        const exits = history.filter((trade) => trade.event === "EXIT" || trade.is_exit);
        const authoritativeExits = exits.filter((trade) => trade.pnl_authoritative || trade.pnl_source === "LIGHTER_REALIZED_PNL");
        const totalFees = authoritativeExits.reduce((sum, trade) => sum + Number(trade.round_trip_fee_usd ?? trade.fee_usd ?? 0), 0);
        const totalGrossTurnover = history.reduce((sum, trade) => sum + this.tradeExposure(trade).gross, 0);
        const wins = authoritativeExits.filter((trade) => Number(trade.net_pnl_usd ?? trade.pnl ?? 0) > 0).length;
        const summary = lid("executionHistorySummary");
        if (summary) {
          const verifiedSummary = this.verifiedRealizedSummary();
          const pnlSign = verifiedSummary.pnl >= 0 ? "+" : "";
          summary.innerHTML = `<span><b>${persistedCount}</b> recorded orders</span><span>Turnover <b>$${totalGrossTurnover.toFixed(2)}</b></span><span>Verified exits <b>${verifiedSummary.count}/${exits.length}</b></span><span>Net after commissions <b>${verifiedSummary.count ? `${pnlSign}$${verifiedSummary.pnl.toFixed(4)}` : "—"}</b></span><span>Matched round-trip fees <b>${verifiedSummary.count ? `$${totalFees.toFixed(4)}` : "—"}</b></span><span>Wins <b>${verifiedSummary.count ? wins : "—"}</b></span><span style="color:#64748b">Binance fills · funding excluded; unmatched exits remain unverified</span>`;
        }
        historyBody.innerHTML = history.slice().reverse().map((trade) => {
          const timeStr = formatKstDateTime(trade.time ? trade.time * 1000 : Date.now());
          const isExit = trade.event === "EXIT" || Boolean(trade.is_exit);
          const originalSide = isExit ? Number(trade.original_side ?? -Number(trade.side || 0)) : Number(trade.side || 0);
          const isShort = originalSide < 0;
          const eventBadge = isExit
            ? '<span style="color:#0369a1;font-weight:900;background:#e0f2fe;padding:2px 7px;border-radius:4px;">EXIT</span>'
            : '<span style="color:#7c3aed;font-weight:900;background:#ede9fe;padding:2px 7px;border-radius:4px;">ENTRY</span>';
          const directionBadge = isShort
            ? '<span style="color:#dc2626;font-weight:800;">SHORT RIP</span>'
            : '<span style="color:#16a34a;font-weight:800;">LONG DIP</span>';
          const sym = trade.symbol || this.selectedSymbol || "BTCUSDT";
          const exposure = this.tradeExposure(trade);
          const exposureStr = `${sym}<br><small><b>Gross $${exposure.gross.toFixed(2)} · est. margin $${exposure.margin.toFixed(2)}</b></small>`;
          const entryRatio = Number(trade.entry_ratio || trade.entry_price || (!isExit ? trade.price : 0) || 0);
          const exitRatio = Number(trade.exit_ratio || trade.exit_price || (isExit ? trade.price : 0) || 0);
          const ratioStr = isExit && exitRatio
            ? `${entryRatio ? this.formatCryptoPrice(entryRatio) + ' → ' : ''}${this.formatCryptoPrice(exitRatio)}`
            : (entryRatio ? this.formatCryptoPrice(entryRatio) : "—");
          const fee = Number(isExit ? (trade.round_trip_fee_usd ?? trade.fee_usd ?? 0) : (trade.fee_usd || 0));
          const feeBps = Number(trade.fee_bps || 0);
          const grossPnl = isExit ? Number(trade.gross_pnl_usd ?? trade.pnl ?? 0) : null;
          const netPnl = isExit ? Number(trade.net_pnl_usd ?? trade.pnl ?? 0) : null;
          const pnlPct = isExit ? Number(trade.pnl_pct ?? ((netPnl / Number(trade.notional_usd || 25)) * 100)) : null;
          const pnlVerified = trade.pnl_authoritative || trade.pnl_source === "LIGHTER_REALIZED_PNL";
          const pnlStr = isExit && pnlVerified
            ? `<div style="font-weight:800;color:${netPnl >= 0 ? '#16a34a' : '#dc2626'}">${netPnl >= 0 ? '+' : ''}$${netPnl.toFixed(4)} net (${pnlPct >= 0 ? '+' : ''}${pnlPct.toFixed(3)}%)</div><small style="color:#64748b">Gross ${grossPnl >= 0 ? '+' : ''}$${grossPnl.toFixed(4)}</small>`
            : (isExit ? '<span style="color:#b45309;font-weight:700">Realized P&amp;L unverified</span>' : '<span style="color:#64748b">Open cost basis</span>');
          const status = trade.status || (isExit ? "CLOSED" : "OPEN");
          return `<tr>
            <td style="font-family:monospace;font-size:11px;color:#475569;">${timeStr}</td>
            <td>${eventBadge}</td>
            <td>${directionBadge}</td>
            <td style="font-family:monospace;line-height:1.45;">${exposureStr}</td>
            <td style="font-family:monospace;font-weight:700;">${ratioStr}</td>
            <td style="font-family:monospace;color:#64748b;">${(isExit ? trade.round_trip_fee_usd ?? trade.fee_usd : trade.fee_usd) == null ? "—" : `$${fee.toFixed(4)}${isExit && trade.round_trip_fee_usd != null ? " total" : ""}`}</td>
            <td>${pnlStr}</td>
            <td><span style="color:${status === 'CLOSED' ? '#059669' : '#0369a1'};font-weight:800;">● ${status}</span></td>
          </tr>`;
        }).join("");
      } else {
        const ledger = Array.isArray(this.ledger) ? this.ledger : [];
        this.setText("countOrderLog", String(ledger.length));
        const summary = lid("executionHistorySummary");
        if (summary) summary.textContent = ledger.length ? `${ledger.length} paper execution events` : "No persisted live or paper executions";
        if (!ledger.length) {
          historyBody.innerHTML = '<tr><td colspan="8" style="text-align:center;color:#94a3b8;padding:24px;">No paper executions logged yet</td></tr>';
          return;
        }
        historyBody.innerHTML = ledger.slice(0, 50).map((row) => {
          const timeStr = formatKstDateTime(row.time || Date.now(), false);
          const isExit = row.action === "EXIT";
          const isShort = row.side < 0 || String(row.action).includes("SHORT");
          const sideBadge = isExit
            ? '<span style="color:#059669;font-weight:800;background:#d1fae5;padding:2px 6px;border-radius:4px;">PAPER EXIT</span>'
            : (isShort
              ? '<span style="color:#dc2626;font-weight:800;background:#fee2e2;padding:2px 6px;border-radius:4px;">PAPER SHORT</span>'
              : '<span style="color:#16a34a;font-weight:800;background:#dcfce7;padding:2px 6px;border-radius:4px;">PAPER LONG</span>');
          const pnlVal = row.pnl != null ? Number(row.pnl) : null;
          const pnlStr = pnlVal != null
            ? `<span style="font-weight:700;color:${pnlVal >= 0 ? "#16a34a" : "#dc2626"}">${pnlVal >= 0 ? "+" : ""}$${pnlVal.toFixed(2)}</span>`
            : "—";
          const sym = row.symbol || this.selectedSymbol || "BTCUSDT";
          return `<tr>
            <td style="font-family:monospace;font-size:11px;color:#475569;">${timeStr}</td>
            <td><strong>${sym} Perp</strong></td>
            <td>${sideBadge}</td>
            <td style="font-family:monospace;line-height:1.45;">$${Number(row.notional || 0).toFixed(2)}<br><small><b>Est. margin $${Number(row.notional || 0).toFixed(2)}</b></small></td>
            <td style="font-family:monospace;font-weight:700;">${row.ratio ? this.formatCryptoPrice(row.ratio) : "—"}</td>
            <td style="color:#64748b;">$0.00</td>
            <td>${pnlStr}</td>
            <td><span style="color:#64748b;font-weight:700;">SIMULATED</span></td>
          </tr>`;
        }).join("");
      }
    }
  };

  window.cryptoEngine = cryptoEngine;
  const startEngine = () => {
    cryptoEngine.init();
    const tabEl = document.getElementById("tabContentCrypto");
    if (tabEl && tabEl.style.display !== "none") {
      cryptoEngine.onTabActivated();
    }
  };
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", startEngine);
  } else {
    startEngine();
  }
})();
