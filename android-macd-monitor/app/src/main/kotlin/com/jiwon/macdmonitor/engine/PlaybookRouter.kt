package com.jiwon.macdmonitor.engine

enum class MacroRegime(val label: String) {
    LONG_ONLY("LONG-ONLY"),
    SHORT_ONLY("SHORT-ONLY"),
    TRANSITION("TRANSITION"),
}

enum class PositionSide(val label: String) {
    FLAT("FLAT"),
    LONG("LONG"),
    SHORT("SHORT"),
}

enum class EngineMode(val label: String, val subtitle: String) {
    PLAYBOOK_5TF(
        label = "5-TF Playbook",
        subtitle = "1D regime · 4H swing · 1H trend · 15m wave · 5m trigger",
    ),
    SWING_1H_CROSS(
        label = "1H Cross",
        subtitle = "Backtest #1 (365d +26.6% @ 4bps): 1D H bias + 1H H cross in/out",
    ),
    SWING_1H_PULLBACK(
        label = "1H Pullback",
        subtitle = "Backtest #1 (90d +27.5% @ 4bps): 1D H bias + 1H S1/S6 turn → 1H cross out",
    ),
}

enum class TradeAction(val shortCode: String, val isAlertWorthy: Boolean) {
    WAIT("WAIT", false),
    HOLD("HOLD", false),
    LONG_ENTER("LONG_ENTER", true),
    LONG_INCREASE("LONG_INCREASE", true),
    LONG_DECREASE("LONG_DECREASE", true),
    LONG_EXIT("LONG_EXIT", true),
    SHORT_ENTER("SHORT_ENTER", true),
    SHORT_INCREASE("SHORT_INCREASE", true),
    SHORT_DECREASE("SHORT_DECREASE", true),
    SHORT_EXIT("SHORT_EXIT", true),
}

data class EntrySignals(
    val regime: MacroRegime,
    val longEnter: Boolean,
    val shortEnter: Boolean,
)

data class ActionDecision(
    val action: TradeAction,
    val headline: String,
    val detail: String,
    val regime: MacroRegime,
    val entrySignals: EntrySignals,
    val priceAlerts: List<String> = emptyList(),
)

enum class UnanimousAlignment(val label: String) {
    ALL_BUY("ALL BUY"),
    ALL_SELL("ALL SELL"),
    NONE("MIXED"),
}

data class AlignmentCandidates(
    val timeframes: Set<Timeframe> = PlaybookRouter.DEFAULT_ALIGNMENT_TIMEFRAMES,
    val buyStates: Set<MacdState> = PlaybookRouter.BUY_STATES,
    val sellStates: Set<MacdState> = PlaybookRouter.SELL_STATES,
) {
    val orderedTimeframes: List<Timeframe>
        get() = Timeframe.entries.filter { it in timeframes }.ifEmpty {
            Timeframe.entries.filter { it in PlaybookRouter.DEFAULT_ALIGNMENT_TIMEFRAMES }
        }

    val buyStatesLabel: String
        get() = MacdState.entries.filter { it in buyStates }.joinToString("/") { it.name }.ifEmpty { "none" }

    val sellStatesLabel: String
        get() = MacdState.entries.filter { it in sellStates }.joinToString("/") { it.name }.ifEmpty { "none" }
}

data class AlignmentStatus(
    val alignment: UnanimousAlignment,
    val buyCount: Int,
    val sellCount: Int,
    val totalCount: Int,
    val statesByTf: List<Pair<Timeframe, MacdState>>,
    val buyStates: Set<MacdState> = PlaybookRouter.BUY_STATES,
    val sellStates: Set<MacdState> = PlaybookRouter.SELL_STATES,
    val rawAlignment: UnanimousAlignment = alignment,
    val blockedByEmaGate: Boolean = false,
    val emaGateEnabled: Boolean = false,
    val emaTrend: EmaTrendSnapshot? = null,
) {
    val summaryLine: String
        get() = statesByTf.joinToString(" · ") { (tf, st) -> "${tf.label}:${st.name}" }

    val alignmentHeadline: String
        get() = when (alignment) {
            UnanimousAlignment.ALL_BUY -> "ALL-$totalCount BUY"
            UnanimousAlignment.ALL_SELL -> "ALL-$totalCount SELL"
            UnanimousAlignment.NONE -> "MIXED"
        }

    val rawAlignmentHeadline: String
        get() = when (rawAlignment) {
            UnanimousAlignment.ALL_BUY -> "ALL-$totalCount BUY"
            UnanimousAlignment.ALL_SELL -> "ALL-$totalCount SELL"
            UnanimousAlignment.NONE -> "MIXED"
        }

    val buyStatesLabel: String
        get() = MacdState.entries.filter { it in buyStates }.joinToString("/") { it.name }.ifEmpty { "none" }

    val sellStatesLabel: String
        get() = MacdState.entries.filter { it in sellStates }.joinToString("/") { it.name }.ifEmpty { "none" }
}

data class UnanimousCatchUpResult(
    val latest: AlignmentStatus,
    val latest5mCloseMs: Long,
    val latest5mClosePrice: Double,
    val triggeredStatus: AlignmentStatus?,
    val triggeredCandleCloseMs: Long,
    val triggeredCandleClosePrice: Double,
)

object PlaybookRouter {

    /** Default timeframes checked for unanimous alignment: 4H · 1H · 15m · 5m. */
    val DEFAULT_ALIGNMENT_TIMEFRAMES: Set<Timeframe> = setOf(
        Timeframe.H4,
        Timeframe.H1,
        Timeframe.M15,
        Timeframe.M5,
    )

    /** Default bullish candidate states: Early Bullish Reversal (S2), Strong Uptrend (S3), Pullback Exhausting Dip-Buy (S6). */
    val BUY_STATES: Set<MacdState> = setOf(MacdState.S2, MacdState.S3, MacdState.S6)

    /** Default bearish candidate states: Pullback Rollover (S5), Strong Downtrend (S7), Fading Bounce / Fade Short (S8). */
    val SELL_STATES: Set<MacdState> = setOf(MacdState.S5, MacdState.S7, MacdState.S8)

    fun applyEmaTrendGate(
        status: AlignmentStatus,
        emaGate: EmaTrendGateConfig = EmaTrendGateConfig(),
        emaTrend: EmaTrendSnapshot? = null,
    ): AlignmentStatus {
        val raw = status.rawAlignment
        if (!emaGate.enabled) {
            return status.copy(
                rawAlignment = raw,
                blockedByEmaGate = false,
                emaGateEnabled = false,
                emaTrend = emaTrend,
            )
        }
        if (status.alignment == UnanimousAlignment.NONE) {
            return status.copy(
                rawAlignment = raw,
                blockedByEmaGate = false,
                emaGateEnabled = true,
                emaTrend = emaTrend,
            )
        }
        val bias = emaTrend?.bias ?: MacroEmaBias.UNAVAILABLE
        val allowed = when (status.alignment) {
            UnanimousAlignment.ALL_BUY -> bias == MacroEmaBias.BULLISH
            UnanimousAlignment.ALL_SELL -> bias == MacroEmaBias.BEARISH
            UnanimousAlignment.NONE -> true
        }
        return if (allowed) {
            status.copy(
                rawAlignment = raw,
                blockedByEmaGate = false,
                emaGateEnabled = true,
                emaTrend = emaTrend,
            )
        } else {
            status.copy(
                alignment = UnanimousAlignment.NONE,
                rawAlignment = raw,
                blockedByEmaGate = true,
                emaGateEnabled = true,
                emaTrend = emaTrend,
            )
        }
    }

    fun evaluateAlignment(
        statesByTf: Map<Timeframe, MacdState>,
        candidates: AlignmentCandidates = AlignmentCandidates(),
        emaGate: EmaTrendGateConfig = EmaTrendGateConfig(),
        emaTrend: EmaTrendSnapshot? = null,
    ): AlignmentStatus {
        val ordered = candidates.orderedTimeframes.mapNotNull { tf ->
            statesByTf[tf]?.let { tf to it }
        }
        val total = candidates.orderedTimeframes.size
        val buys = ordered.count { (_, st) -> st in candidates.buyStates }
        val sells = ordered.count { (_, st) -> st in candidates.sellStates }
        val alignment = when {
            total > 0 && candidates.buyStates.isNotEmpty() && buys == total -> UnanimousAlignment.ALL_BUY
            total > 0 && candidates.sellStates.isNotEmpty() && sells == total -> UnanimousAlignment.ALL_SELL
            else -> UnanimousAlignment.NONE
        }
        val base = AlignmentStatus(
            alignment = alignment,
            buyCount = buys,
            sellCount = sells,
            totalCount = total,
            statesByTf = ordered,
            buyStates = candidates.buyStates,
            sellStates = candidates.sellStates,
            rawAlignment = alignment,
        )
        return applyEmaTrendGate(base, emaGate, emaTrend)
    }

    /** Count consecutive selected timeframes from narrowest, stopping at the first mismatch. */
    fun evaluateNarrowestAlignment(
        statesByTf: Map<Timeframe, MacdState>,
        candidates: AlignmentCandidates = AlignmentCandidates(),
        minimumMatches: Int = 1,
        emaGate: EmaTrendGateConfig = EmaTrendGateConfig(),
        emaTrend: EmaTrendSnapshot? = null,
    ): AlignmentStatus {
        val narrowest = candidates.orderedTimeframes.reversed()
        val first = statesByTf[narrowest.first()]
        val eligible = when {
            first == null -> emptySet()
            first in candidates.buyStates -> candidates.buyStates
            first in candidates.sellStates -> candidates.sellStates
            else -> emptySet()
        }
        val matching = narrowest.takeWhile { statesByTf[it] in eligible }
        if (matching.isEmpty()) {
            return applyEmaTrendGate(
                AlignmentStatus(
                    UnanimousAlignment.NONE, 0, 0, 0, emptyList(),
                    candidates.buyStates, candidates.sellStates,
                ),
                emaGate,
                emaTrend,
            )
        }
        val base = evaluateAlignment(statesByTf, candidates.copy(timeframes = matching.toSet()))
        val qualified = if (matching.size >= minimumMatches) base
        else base.copy(alignment = UnanimousAlignment.NONE, rawAlignment = UnanimousAlignment.NONE)
        return applyEmaTrendGate(qualified, emaGate, emaTrend)
    }

    fun evaluateFourTfAlignment(
        h4: MacdState,
        h1: MacdState,
        m15: MacdState,
        m5: MacdState,
        buyStates: Set<MacdState> = BUY_STATES,
        sellStates: Set<MacdState> = SELL_STATES,
    ): AlignmentStatus = evaluateAlignment(
        statesByTf = mapOf(
            Timeframe.H4 to h4,
            Timeframe.H1 to h1,
            Timeframe.M15 to m15,
            Timeframe.M5 to m5,
        ),
        candidates = AlignmentCandidates(
            timeframes = DEFAULT_ALIGNMENT_TIMEFRAMES,
            buyStates = buyStates,
            sellStates = sellStates,
        ),
    )

    /**
     * Evaluates causal multi-TF alignment across closed 5m candle boundaries since [lastChecked5mCloseMs]
     * using the user's selected [candidates] (timeframes, BUY states, and SELL states) and optional
     * causal 4H EMA(fast/slow) macro trend gate.
     *
     * Invariant: NEVER fires an alert for an already-broken past alignment. Only triggers when
     * the LATEST completed 5m candle is actively aligned AND passes the EMA gate (when enabled)
     * AND a fresh transition into that alignment occurred.
     */
    fun evaluateAlignmentWithCatchUp(
        seriesByTf: Map<Timeframe, List<MacdPoint>>,
        lastChecked5mCloseMs: Long,
        lastUnanimousAlignment: UnanimousAlignment,
        lastAlertedCandleMs: Long,
        candidates: AlignmentCandidates = AlignmentCandidates(),
        progressive: Boolean = false,
        lastAlignedCount: Int = 0,
        minimumMatches: Int = 1,
        h4Candles: List<Candle> = emptyList(),
        emaGate: EmaTrendGateConfig = EmaTrendGateConfig(),
    ): UnanimousCatchUpResult? {
        val s5 = seriesByTf[Timeframe.M5] ?: return null
        if (s5.size < 2) return null
        val selectedTfs = candidates.orderedTimeframes
        for (tf in selectedTfs) {
            if (!progressive && seriesByTf[tf].isNullOrEmpty()) return null
        }

        val completedH4Ema = if (h4Candles.isNotEmpty()) {
            MacdEngine.computeEmaTrendSeries(h4Candles, emaGate.sanitizedFast, emaGate.sanitizedSlow).dropLast(1)
        } else {
            emptyList()
        }

        val completed5m = s5.dropLast(1)
        val latest5m = completed5m.last()

        fun statusAt(m5: MacdPoint): AlignmentStatus? {
            val boundaryMs = m5.candle.closeTimeMs + 1L
            val stateMap = LinkedHashMap<Timeframe, MacdState>(selectedTfs.size)
            for (tf in selectedTfs) {
                val st = if (tf == Timeframe.M5) {
                    m5.state
                } else {
                    MacdEngine.latestClosedAt(seriesByTf[tf].orEmpty(), boundaryMs)?.state
                        ?: if (progressive) continue else return null
                }
                stateMap[tf] = st
            }
            val emaTrendAt = if (completedH4Ema.isNotEmpty()) {
                MacdEngine.latestEmaTrendAt(completedH4Ema, boundaryMs)
            } else {
                null
            }
            return if (progressive) {
                evaluateNarrowestAlignment(stateMap, candidates, minimumMatches, emaGate, emaTrendAt)
            } else {
                evaluateAlignment(stateMap, candidates, emaGate, emaTrendAt)
            }
        }

        val latestStatus = statusAt(latest5m) ?: return null
        val latestCloseMs = latest5m.candle.closeTimeMs
        val latestClosePrice = latest5m.candle.close

        // Hard invariant: never alert when the latest completed 5m candle is NOT currently aligned
        if (latestStatus.alignment == UnanimousAlignment.NONE || latestCloseMs <= lastAlertedCandleMs) {
            return UnanimousCatchUpResult(
                latest = latestStatus,
                latest5mCloseMs = latestCloseMs,
                latest5mClosePrice = latestClosePrice,
                triggeredStatus = null,
                triggeredCandleCloseMs = 0L,
                triggeredCandleClosePrice = 0.0,
            )
        }

        // First check after install/symbol/candidate reset or same closed candle after permission grant
        if (lastChecked5mCloseMs <= 0L) {
            val shouldTrigger = (latestStatus.alignment != lastUnanimousAlignment || (progressive && latestStatus.totalCount != lastAlignedCount))
            return UnanimousCatchUpResult(
                latest = latestStatus,
                latest5mCloseMs = latestCloseMs,
                latest5mClosePrice = latestClosePrice,
                triggeredStatus = if (shouldTrigger) latestStatus else null,
                triggeredCandleCloseMs = if (shouldTrigger) latestCloseMs else 0L,
                triggeredCandleClosePrice = if (shouldTrigger) latestClosePrice else 0.0,
            )
        }

        val unchecked = completed5m.filter { it.candle.closeTimeMs > lastChecked5mCloseMs }
        if (unchecked.isEmpty()) {
            val shouldTrigger = (latestStatus.alignment != lastUnanimousAlignment || (progressive && latestStatus.totalCount != lastAlignedCount))
            return UnanimousCatchUpResult(
                latest = latestStatus,
                latest5mCloseMs = latestCloseMs,
                latest5mClosePrice = latestClosePrice,
                triggeredStatus = if (shouldTrigger) latestStatus else null,
                triggeredCandleCloseMs = if (shouldTrigger) latestCloseMs else 0L,
                triggeredCandleClosePrice = if (shouldTrigger) latestClosePrice else 0.0,
            )
        }

        // Walk unchecked completed bars to detect if we transitioned into latestStatus.alignment
        // (even if Doze slept through a brief break-and-re-entry episode)
        var prevAlign = lastUnanimousAlignment
        var prevCount = lastAlignedCount
        var sawFreshEntryIntoLatest = false
        for (bar in unchecked) {
            val st = statusAt(bar) ?: continue
            if (st.alignment == latestStatus.alignment && st.totalCount == latestStatus.totalCount &&
                (prevAlign != latestStatus.alignment || (progressive && prevCount != latestStatus.totalCount))) {
                sawFreshEntryIntoLatest = true
            }
            prevAlign = st.alignment
            prevCount = st.totalCount
        }

        return UnanimousCatchUpResult(
            latest = latestStatus,
            latest5mCloseMs = latestCloseMs,
            latest5mClosePrice = latestClosePrice,
            triggeredStatus = if (sawFreshEntryIntoLatest) latestStatus else null,
            triggeredCandleCloseMs = if (sawFreshEntryIntoLatest) latestCloseMs else 0L,
            triggeredCandleClosePrice = if (sawFreshEntryIntoLatest) latestClosePrice else 0.0,
        )
    }

    fun getMacroRegime(d1: MacdPoint): MacroRegime = when {
        d1.hist > 0.0 && d1.deltaHist > 0.0 -> MacroRegime.LONG_ONLY
        d1.hist < 0.0 && d1.deltaHist < 0.0 -> MacroRegime.SHORT_ONLY
        else -> MacroRegime.TRANSITION
    }

    /**
     * Pure entry-signal evaluation (strictly independent of open position state).
     */
    fun evaluateEntrySignals(
        d1: MacdPoint,
        h1: MacdPoint,
        m15: MacdPoint,
        m5: MacdPoint,
        engineMode: EngineMode,
    ): EntrySignals {
        val regime = getMacroRegime(d1)
        return when (engineMode) {
            EngineMode.PLAYBOOK_5TF -> {
                val longGate = regime == MacroRegime.LONG_ONLY || (regime == MacroRegime.TRANSITION && h1.hist > 0.0)
                val shortGate = regime == MacroRegime.SHORT_ONLY || (regime == MacroRegime.TRANSITION && h1.hist < 0.0)
                EntrySignals(
                    regime = regime,
                    longEnter = longGate && (h1.hist > 0.0 || h1.deltaHist > 0.0) && m15.deltaHist > 0.0 && m5.histCrossUp,
                    shortEnter = shortGate && (h1.hist < 0.0 || h1.deltaHist < 0.0) && m15.deltaHist < 0.0 && m5.histCrossDown,
                )
            }
            EngineMode.SWING_1H_CROSS -> EntrySignals(
                regime = regime,
                longEnter = d1.hist > 0.0 && h1.histCrossUp,
                shortEnter = d1.hist < 0.0 && h1.histCrossDown,
            )
            EngineMode.SWING_1H_PULLBACK -> EntrySignals(
                regime = regime,
                longEnter = d1.hist > 0.0 && h1.pullbackTurnUp,
                shortEnter = d1.hist < 0.0 && h1.bounceTurnDown,
            )
        }
    }

    fun evaluatePositionAction(
        d1: MacdPoint,
        h4: MacdPoint,
        h1: MacdPoint,
        m15: MacdPoint,
        m5: MacdPoint,
        side: PositionSide,
        livePrice: Double,
        engineMode: EngineMode,
        invalidationHigh: Double? = null,
        supportLow: Double? = null,
    ): ActionDecision {
        val regime = getMacroRegime(d1)
        val signals = evaluateEntrySignals(d1, h1, m15, m5, engineMode)
        val alerts = mutableListOf<String>()
        if (invalidationHigh != null && livePrice >= invalidationHigh) {
            alerts.add("INVALIDATION >= ${formatPrice(invalidationHigh)}")
        }
        if (supportLow != null && livePrice <= supportLow) {
            alerts.add("SUPPORT <= ${formatPrice(supportLow)}")
        }

        // Swing 1D + 1H Engine modes
        if (engineMode != EngineMode.PLAYBOOK_5TF) {
            return evaluateSwing1h(d1, h4, h1, side, livePrice, engineMode, regime, signals, alerts, invalidationHigh, supportLow)
        }

        // --- 5-TF PLAYBOOK MODE ---
        return when (side) {
            PositionSide.FLAT -> when {
                signals.longEnter -> ActionDecision(
                    action = TradeAction.LONG_ENTER,
                    headline = "LONG ENTER CONFIRMED",
                    detail = "1D ${d1.state.name} (${regime.label}) · 4H ${h4.state.name} · 15m ΔH > 0 & 5m closed H > 0",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                signals.shortEnter -> ActionDecision(
                    action = TradeAction.SHORT_ENTER,
                    headline = "SHORT ENTER CONFIRMED",
                    detail = "1D ${d1.state.name} (${regime.label}) · 4H ${h4.state.name} · 15m ΔH < 0 & 5m closed H < 0",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                else -> ActionDecision(
                    action = TradeAction.WAIT,
                    headline = "WAIT — NO ENTRY TRIGGER",
                    detail = "1D ${regime.label} · 4H ${h4.state.name} · 15m ${m15.state.name} · 5m ${m5.state.name}",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
            }

            PositionSide.LONG -> when {
                supportLow != null && livePrice <= supportLow -> ActionDecision(
                    action = TradeAction.LONG_EXIT,
                    headline = "LONG EXIT — STOP HIT",
                    detail = "Live price ${formatPrice(livePrice)} <= stop ${formatPrice(supportLow)}",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                h1.histCrossDown || (h1.hist < 0.0 && h1.deltaHist < 0.0) -> ActionDecision(
                    action = TradeAction.LONG_EXIT,
                    headline = "LONG EXIT — 1H BREAKDOWN",
                    detail = "1H flipped bearish (${h1.state.name}, H ${formatSigned(h1.hist)})",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                regime == MacroRegime.SHORT_ONLY && m15.deltaHist < 0.0 && m5.hist < 0.0 -> ActionDecision(
                    action = TradeAction.LONG_EXIT,
                    headline = "LONG EXIT (COUNTER-TREND)",
                    detail = "1D SHORT-ONLY + 15m ΔH < 0 & 5m H < 0",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                m15.hist < 0.0 && m15.deltaHist < 0.0 && m5.hist < 0.0 -> ActionDecision(
                    action = TradeAction.LONG_EXIT,
                    headline = "LONG EXIT — WAVE REVERSED",
                    detail = "15m ${m15.state.name} (H < 0, ΔH < 0) + 5m H < 0",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                (regime == MacroRegime.SHORT_ONLY && m15.deltaHist < 0.0 && m5.deltaHist < 0.0) ||
                    (m15.hist > 0.0 && m15.deltaHist < 0.0 && m5.histCrossDown) -> ActionDecision(
                    action = TradeAction.LONG_DECREASE,
                    headline = "LONG DECREASE — TRIM PROFIT",
                    detail = "15m cooling (${m15.state.name}) + 5m crossed H < 0",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                regime == MacroRegime.LONG_ONLY && h1.hist > 0.0 && m15.deltaHist > 0.0 && (
                    (m15.histCrossUp && m5.hist > 0.0 && m5.deltaHist > 0.0) ||
                        (m15.hist > 0.0 && m5.histCrossUp)
                    ) -> ActionDecision(
                    action = TradeAction.LONG_INCREASE,
                    headline = "LONG INCREASE CONFIRMED",
                    detail = "1D LONG-ONLY + 1H bullish + 15m/5m S3 breakout confirm",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                else -> ActionDecision(
                    action = TradeAction.HOLD,
                    headline = "HOLD LONG",
                    detail = "1D ${d1.state.name} · 4H ${h4.state.name} · 1H ${h1.state.name} · 15m ${m15.state.name} · 5m ${m5.state.name}",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
            }

            PositionSide.SHORT -> when {
                invalidationHigh != null && livePrice >= invalidationHigh -> ActionDecision(
                    action = TradeAction.SHORT_EXIT,
                    headline = "SHORT EXIT — INVALIDATION HIT",
                    detail = "Live price ${formatPrice(livePrice)} >= invalidation ${formatPrice(invalidationHigh)}",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                h1.histCrossUp || (h1.hist > 0.0 && h1.deltaHist > 0.0) -> ActionDecision(
                    action = TradeAction.SHORT_EXIT,
                    headline = "SHORT EXIT — 1H BREAKOUT",
                    detail = "1H flipped bullish (${h1.state.name}, H ${formatSigned(h1.hist)})",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                regime == MacroRegime.LONG_ONLY && m15.deltaHist > 0.0 && m5.hist > 0.0 -> ActionDecision(
                    action = TradeAction.SHORT_EXIT,
                    headline = "SHORT EXIT CONFIRMED (CT)",
                    detail = "1D LONG-ONLY + 15m ΔH > 0 (${m15.state.name}) & 5m closed H > 0",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                m15.hist > 0.0 && m15.deltaHist > 0.0 && m5.hist > 0.0 -> ActionDecision(
                    action = TradeAction.SHORT_EXIT,
                    headline = "SHORT EXIT — WAVE REVERSED",
                    detail = "15m ${m15.state.name} (H > 0, ΔH > 0) + 5m H > 0",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                (regime == MacroRegime.LONG_ONLY && m15.deltaHist > 0.0 && m5.deltaHist > 0.0) ||
                    (m15.hist < 0.0 && m15.deltaHist > 0.0 && m5.histCrossUp) -> ActionDecision(
                    action = TradeAction.SHORT_DECREASE,
                    headline = "SHORT DECREASE — TRIM RISK",
                    detail = "15m exhausting (${m15.state.name}) + 5m turning up",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                regime == MacroRegime.SHORT_ONLY && h1.hist < 0.0 && m15.deltaHist < 0.0 && (
                    (m15.histCrossDown && m5.hist < 0.0 && m5.deltaHist < 0.0) ||
                        (m15.hist < 0.0 && m5.histCrossDown)
                    ) -> ActionDecision(
                    action = TradeAction.SHORT_INCREASE,
                    headline = "SHORT INCREASE CONFIRMED",
                    detail = "1D SHORT-ONLY + 1H bearish + 15m/5m breakdown confirm",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                else -> ActionDecision(
                    action = TradeAction.HOLD,
                    headline = if (regime == MacroRegime.LONG_ONLY) "HOLD SHORT (COUNTER-TREND — NO ADDS)" else "HOLD SHORT",
                    detail = "1D ${d1.state.name} · 4H ${h4.state.name} · 1H ${h1.state.name} · 15m ${m15.state.name} · 5m ${m5.state.name}",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
            }
        }
    }

    private fun evaluateSwing1h(
        d1: MacdPoint,
        h4: MacdPoint,
        h1: MacdPoint,
        side: PositionSide,
        livePrice: Double,
        engineMode: EngineMode,
        regime: MacroRegime,
        signals: EntrySignals,
        alerts: List<String>,
        invalidationHigh: Double?,
        supportLow: Double?,
    ): ActionDecision {
        val d1Bias = if (d1.hist > 0.0) "1D H > 0 (LONG bias)" else "1D H < 0 (SHORT bias)"
        return when (side) {
            PositionSide.FLAT -> when {
                signals.longEnter -> ActionDecision(
                    action = TradeAction.LONG_ENTER,
                    headline = "1H LONG ENTER (${engineMode.label})",
                    detail = "$d1Bias · 4H ${h4.state.name} · 1H ${h1.state.name} (H ${formatSigned(h1.hist)})",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                signals.shortEnter -> ActionDecision(
                    action = TradeAction.SHORT_ENTER,
                    headline = "1H SHORT ENTER (${engineMode.label})",
                    detail = "$d1Bias · 4H ${h4.state.name} · 1H ${h1.state.name} (H ${formatSigned(h1.hist)})",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                else -> ActionDecision(
                    action = TradeAction.WAIT,
                    headline = "WAIT (${engineMode.label})",
                    detail = "$d1Bias · 4H ${h4.state.name} · 1H ${h1.state.name} (H ${formatSigned(h1.hist)}, ΔH ${formatSigned(h1.deltaHist)})",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
            }
            PositionSide.LONG -> when {
                supportLow != null && livePrice <= supportLow -> ActionDecision(
                    action = TradeAction.LONG_EXIT,
                    headline = "LONG EXIT — STOP HIT",
                    detail = "Live price ${formatPrice(livePrice)} <= stop ${formatPrice(supportLow)}",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                h1.histCrossDown || h1.hist < 0.0 -> ActionDecision(
                    action = TradeAction.LONG_EXIT,
                    headline = "1H LONG EXIT — 1H H < 0",
                    detail = "1H histogram turned negative (${h1.state.name}, H ${formatSigned(h1.hist)})",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                else -> ActionDecision(
                    action = TradeAction.HOLD,
                    headline = "HOLD LONG (RIDE 1H WAVE)",
                    detail = "$d1Bias · 4H ${h4.state.name} · 1H H ${formatSigned(h1.hist)} (exit only when 1H H < 0)",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
            }
            PositionSide.SHORT -> when {
                invalidationHigh != null && livePrice >= invalidationHigh -> ActionDecision(
                    action = TradeAction.SHORT_EXIT,
                    headline = "SHORT EXIT — INVALIDATION HIT",
                    detail = "Live price ${formatPrice(livePrice)} >= invalidation ${formatPrice(invalidationHigh)}",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                h1.histCrossUp || h1.hist > 0.0 -> ActionDecision(
                    action = TradeAction.SHORT_EXIT,
                    headline = "1H SHORT EXIT — 1H H > 0",
                    detail = "1H histogram turned positive (${h1.state.name}, H ${formatSigned(h1.hist)})",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
                else -> ActionDecision(
                    action = TradeAction.HOLD,
                    headline = "HOLD SHORT (RIDE 1H WAVE)",
                    detail = "$d1Bias · 4H ${h4.state.name} · 1H H ${formatSigned(h1.hist)} (exit only when 1H H > 0)",
                    regime = regime, entrySignals = signals, priceAlerts = alerts,
                )
            }
        }
    }

    fun formatSigned(value: Double, decimals: Int = 1): String =
        (if (value >= 0.0) "+" else "") + String.format("%.${decimals}f", value)

    fun formatPrice(value: Double): String =
        if (value >= 1000.0) String.format("$%,.1f", value)
        else if (value >= 1.0) String.format("$%.3f", value)
        else String.format("$%.5f", value)
}
