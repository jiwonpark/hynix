package com.jiwon.macdmonitor.engine

import kotlin.math.abs
import kotlin.math.max

enum class Timeframe(
    val label: String,
    val binanceInterval: String,
    val role: String,
) {
    W1("1W", "1w", "Week"),
    D1("1D", "1d", "Regime"),
    H4("4H", "4h", "Swing"),
    H1("1H", "1h", "Trend"),
    M15("15m", "15m", "Wave"),
    M5("5m", "5m", "Trigger"),
}

enum class MacdState(
    val id: Int,
    val code: String,
    val sSign: String,
    val hSign: String,
    val dhSign: String,
    val bullRank: Int,
    val title: String,
    val description: String,
    val biasLabel: String,
    val actionGuidance: String,
    val accentHex: Long,
    val badgeHex: Long,
    val tintHex: Long,
    val waveS: Float,
    val waveH: Float,
) {
    S1(
        id = 1, code = "--+", sSign = "-", hSign = "-", dhSign = "+", bullRank = 4,
        title = "Downtrend exhausting",
        description = "Selling slowing; earliest bottom warning (risky)",
        biasLabel = "Early Bottom",
        actionGuidance = "LONG: Watchlist (wait for 5m H > 0) · SHORT: Tighten / trim counter-trend",
        accentHex = 0xFF38BDF8, badgeHex = 0xFF0284C7, tintHex = 0x290EA5E9,
        waveS = -0.78f, waveH = -0.45f,
    ),
    S2(
        id = 2, code = "-++", sSign = "-", hSign = "+", dhSign = "+", bullRank = 2,
        title = "Early bullish reversal",
        description = "S curved up from negative; bull push expanding",
        biasLabel = "Bull Turn",
        actionGuidance = "LONG: Enter / Confirm Add · SHORT: Block new entries & adds",
        accentHex = 0xFF2DD4BF, badgeHex = 0xFF0D9488, tintHex = 0x2E14B8A6,
        waveS = -0.38f, waveH = 0.52f,
    ),
    S3(
        id = 3, code = "+++", sSign = "+", hSign = "+", dhSign = "+", bullRank = 1,
        title = "Strong confirmed uptrend",
        description = "Established uptrend accelerating (max bull)",
        biasLabel = "Max Bull",
        actionGuidance = "LONG: Hold / Pyramid on fresh cross · SHORT: Strictly blocked",
        accentHex = 0xFF34D399, badgeHex = 0xFF059669, tintHex = 0x3310B981,
        waveS = 0.55f, waveH = 0.88f,
    ),
    S4(
        id = 4, code = "++-", sSign = "+", hSign = "+", dhSign = "-", bullRank = 5,
        title = "Uptrend cooling / peaking",
        description = "Still up, momentum fading — stop chasing longs",
        biasLabel = "Bull Fade",
        actionGuidance = "LONG: Stop adding; trim on 5m H < 0 · SHORT: Early setup watch",
        accentHex = 0xFFFBBF24, badgeHex = 0xFFD97706, tintHex = 0x2EF59E0B,
        waveS = 0.86f, waveH = 0.36f,
    ),
    S5(
        id = 5, code = "+--", sSign = "+", hSign = "-", dhSign = "-", bullRank = 7,
        title = "Pullback inside uptrend",
        description = "Active dip against +S (dip forming or top start)",
        biasLabel = "Bear Push",
        actionGuidance = "LONG: Exit / Wait · SHORT: Hold (adds only if 1D Short-Only)",
        accentHex = 0xFFFB923C, badgeHex = 0xFFEA580C, tintHex = 0x2EF97316,
        waveS = 0.45f, waveH = -0.68f,
    ),
    S6(
        id = 6, code = "+-+", sSign = "+", hSign = "-", dhSign = "+", bullRank = 3,
        title = "Pullback exhausting",
        description = "Dip losing steam while S > 0 (dip-buy zone)",
        biasLabel = "Dip Setup",
        actionGuidance = "LONG: Prime dip setup (trigger 5m H > 0) · SHORT: Warning / Exit counter-trend",
        accentHex = 0xFFA3E635, badgeHex = 0xFF65A30D, tintHex = 0x2E84CC16,
        waveS = 0.25f, waveH = -0.28f,
    ),
    S7(
        id = 7, code = "---", sSign = "-", hSign = "-", dhSign = "-", bullRank = 8,
        title = "Strong confirmed downtrend",
        description = "Selling accelerating below 0 (worst for longs)",
        biasLabel = "Max Bear",
        actionGuidance = "LONG: Strictly blocked · SHORT: Hold / Pyramid on fresh cross",
        accentHex = 0xFFF87171, badgeHex = 0xFFDC2626, tintHex = 0x33EF4444,
        waveS = -0.68f, waveH = -0.88f,
    ),
    S8(
        id = 8, code = "-+-", sSign = "-", hSign = "+", dhSign = "-", bullRank = 6,
        title = "Fading bounce in downtrend",
        description = "Weak rally stalling < 0 (dead-cat / bear flag)",
        biasLabel = "Trap Risk",
        actionGuidance = "LONG: Trim / Avoid adding · SHORT: Bounce-rejection setup (if 1D allows)",
        accentHex = 0xFFFB7185, badgeHex = 0xFFE11D48, tintHex = 0x2EF43F5E,
        waveS = -0.28f, waveH = 0.32f,
    );

    companion object {
        fun classify(s: Double, h: Double, dh: Double): MacdState {
            val sPos = s >= 0.0
            val hPos = h >= 0.0
            val dhPos = dh >= 0.0
            return when {
                !sPos && !hPos && dhPos -> S1
                !sPos && hPos && dhPos -> S2
                sPos && hPos && dhPos -> S3
                sPos && hPos && !dhPos -> S4
                sPos && !hPos && !dhPos -> S5
                sPos && !hPos && dhPos -> S6
                !sPos && !hPos && !dhPos -> S7
                else -> S8
            }
        }
    }
}

data class Candle(
    val openTimeMs: Long,
    val closeTimeMs: Long,
    val open: Double,
    val high: Double,
    val low: Double,
    val close: Double,
    val volume: Double,
)

data class MacdPoint(
    val candle: Candle,
    val macd: Double,
    val signal: Double,
    val signalPrev: Double,
    val hist: Double,
    val histPrev: Double,
    val deltaHist: Double,
    val deltaHistPrev: Double,
    val atr14: Double,
    val state: MacdState,
) {
    val deltaSignal: Double get() = signal - signalPrev
    val histCrossUp: Boolean get() = histPrev <= 0.0 && hist > 0.0
    val histCrossDown: Boolean get() = histPrev >= 0.0 && hist < 0.0
    val pullbackTurnUp: Boolean get() = deltaHistPrev <= 0.0 && deltaHist > 0.0 && hist < 0.0
    val bounceTurnDown: Boolean get() = deltaHistPrev >= 0.0 && deltaHist < 0.0 && hist > 0.0
}

data class MacdForecast(
    val sourceCloseTimeMs: Long,
    val targetCloseTimeMs: Long,
    val signal: Double,
    val hist: Double,
    val deltaSignal: Double,
    val deltaHist: Double,
    val state: MacdState,
)

enum class MacroEmaBias(val label: String) {
    BULLISH("LONG-ONLY"),
    BEARISH("SHORT-ONLY"),
    UNAVAILABLE("UNAVAILABLE"),
}

data class EmaTrendGateConfig(
    val enabled: Boolean = false,
    val fastPeriod: Int = DEFAULT_FAST_PERIOD,
    val slowPeriod: Int = DEFAULT_SLOW_PERIOD,
) {
    val sanitizedFast: Int get() = fastPeriod.coerceIn(MIN_FAST_PERIOD, MAX_FAST_PERIOD)
    val sanitizedSlow: Int get() = slowPeriod.coerceIn(sanitizedFast + 1, MAX_SLOW_PERIOD)

    val label: String get() = "4H EMA($sanitizedFast/$sanitizedSlow)"

    companion object {
        const val DEFAULT_FAST_PERIOD = 50
        const val DEFAULT_SLOW_PERIOD = 200
        const val MIN_FAST_PERIOD = 5
        const val MAX_FAST_PERIOD = 399
        const val MAX_SLOW_PERIOD = 400
    }
}

data class EmaTrendSnapshot(
    val fastPeriod: Int,
    val slowPeriod: Int,
    val emaFast: Double,
    val emaSlow: Double,
    val closePrice: Double,
    val candleCloseTimeMs: Long,
    val isForming: Boolean = false,
) {
    val bias: MacroEmaBias
        get() = when {
            !emaFast.isFinite() || !emaSlow.isFinite() -> MacroEmaBias.UNAVAILABLE
            emaFast > emaSlow -> MacroEmaBias.BULLISH
            emaFast < emaSlow -> MacroEmaBias.BEARISH
            else -> MacroEmaBias.UNAVAILABLE
        }

    val spreadPct: Double
        get() = if (emaSlow != 0.0 && emaFast.isFinite() && emaSlow.isFinite()) {
            ((emaFast - emaSlow) / emaSlow) * 100.0
        } else {
            0.0
        }
}

data class TimeframeSnapshot(
    val tf: Timeframe,
    val closed: MacdPoint,
    val forming: MacdPoint,
)

data class TurnHistoryRow(
    val closeTimeMs: Long,
    val closePrice: Double,
    val highPrice: Double,
    val lowPrice: Double,
    val d1: MacdPoint,
    val h4: MacdPoint,
    val h1: MacdPoint,
    val m15: MacdPoint,
    val m5: MacdPoint,
    val entryLabel: String,
    val ifShortAction: String,
    val ifLongAction: String,
    val w1: MacdPoint? = null,
    val h4EmaTrend: EmaTrendSnapshot? = null,
)

object MacdEngine {

    /** Forecast the next candle using completed points only; never read its forming values. */
    fun predictParabolic(series: List<MacdPoint>, boundaryMs: Long): MacdForecast? {
        val completed = series.filter { it.candle.closeTimeMs < boundaryMs }
        if (completed.size < 2) return null
        val last = completed.last()
        val prior = completed[completed.lastIndex - 1]
        val duration = last.candle.closeTimeMs - last.candle.openTimeMs + 1L
        if (duration <= 0L || prior.candle.closeTimeMs + 1L != last.candle.openTimeMs) return null
        val ds = last.deltaSignal + 0.5 * (last.deltaSignal - prior.deltaSignal)
        val dh = last.deltaHist + 0.5 * (last.deltaHist - last.deltaHistPrev)
        val signal = last.signal + ds
        val hist = last.hist + dh
        if (!listOf(signal, hist, ds, dh).all { it.isFinite() }) return null
        return MacdForecast(
            sourceCloseTimeMs = last.candle.closeTimeMs + 1L,
            targetCloseTimeMs = last.candle.closeTimeMs + 1L + duration,
            signal = signal, hist = hist, deltaSignal = ds, deltaHist = dh,
            state = MacdState.classify(signal, hist, dh),
        )
    }

    fun emaSeries(values: List<Double>, period: Int): List<Double?> {
        val out = MutableList<Double?>(values.size) { null }
        if (values.size < period || period <= 0) return out
        val k = 2.0 / (period + 1.0)
        var prev = 0.0
        for (i in 0 until period) prev += values[i]
        prev /= period.toDouble()
        out[period - 1] = prev
        for (i in period until values.size) {
            prev = values[i] * k + prev * (1.0 - k)
            out[i] = prev
        }
        return out
    }

    fun atrSeries(candles: List<Candle>, period: Int = 14): List<Double> {
        if (candles.isEmpty()) return emptyList()
        val trs = DoubleArray(candles.size)
        trs[0] = candles[0].high - candles[0].low
        for (i in 1 until candles.size) {
            val prevClose = candles[i - 1].close
            trs[i] = max(
                candles[i].high - candles[i].low,
                max(abs(candles[i].high - prevClose), abs(candles[i].low - prevClose)),
            )
        }
        val out = MutableList(candles.size) { trs[it] }
        if (candles.size < period) return out
        var prev = 0.0
        for (i in 0 until period) prev += trs[i]
        prev /= period.toDouble()
        out[period - 1] = prev
        for (i in period until candles.size) {
            prev = (prev * (period - 1) + trs[i]) / period.toDouble()
            out[i] = prev
        }
        return out
    }

    fun computeSeries(candles: List<Candle>): List<MacdPoint> {
        if (candles.size < 40) return emptyList()
        val closes = candles.map { it.close }
        val fast = emaSeries(closes, 12)
        val slow = emaSeries(closes, 26)
        val macdLine = List(candles.size) { i ->
            val f = fast[i]
            val s = slow[i]
            if (f != null && s != null) f - s else null
        }
        val firstValid = macdLine.indexOfFirst { it != null }
        if (firstValid < 0) return emptyList()

        val validMacd = macdLine.subList(firstValid, macdLine.size).map { it!! }
        val sigValid = emaSeries(validMacd, 9)
        val signalLine = List<Double?>(firstValid) { null } + sigValid
        val histLine = List(candles.size) { i ->
            val m = macdLine[i]
            val s = signalLine[i]
            if (m != null && s != null) m - s else null
        }
        val atrs = atrSeries(candles, 14)

        val points = ArrayList<MacdPoint>(candles.size)
        for (i in 2 until candles.size) {
            val m = macdLine[i] ?: continue
            val s = signalLine[i] ?: continue
            val sPrev = signalLine[i - 1] ?: continue
            val h = histLine[i] ?: continue
            val hPrev = histLine[i - 1] ?: continue
            val hPrev2 = histLine[i - 2] ?: continue
            val dh = h - hPrev
            val dhPrev = hPrev - hPrev2
            points.add(
                MacdPoint(
                    candle = candles[i],
                    macd = m,
                    signal = s,
                    signalPrev = sPrev,
                    hist = h,
                    histPrev = hPrev,
                    deltaHist = dh,
                    deltaHistPrev = dhPrev,
                    atr14 = atrs[i],
                    state = MacdState.classify(s, h, dh),
                ),
            )
        }
        return points
    }

    fun buildSnapshot(tf: Timeframe, candles: List<Candle>): TimeframeSnapshot {
        val pts = computeSeries(candles)
        require(pts.size >= 2) { "Insufficient klines for ${tf.label} MACD(12,26,9)" }
        return TimeframeSnapshot(
            tf = tf,
            closed = pts[pts.size - 2],
            forming = pts[pts.size - 1],
        )
    }

    fun latestClosedAt(series: List<MacdPoint>, closeBoundaryMs: Long): MacdPoint? {
        var latest: MacdPoint? = null
        for (p in series) {
            if (p.candle.closeTimeMs + 1 <= closeBoundaryMs) {
                latest = p
            } else {
                break
            }
        }
        return latest
    }

    /**
     * Computes EMA(fast) vs EMA(slow) across [candles] (typically 4H candles).
     * The final candle is marked [EmaTrendSnapshot.isForming] = true.
     */
    fun computeEmaTrendSeries(
        candles: List<Candle>,
        fastPeriod: Int = EmaTrendGateConfig.DEFAULT_FAST_PERIOD,
        slowPeriod: Int = EmaTrendGateConfig.DEFAULT_SLOW_PERIOD,
    ): List<EmaTrendSnapshot> {
        val gate = EmaTrendGateConfig(enabled = true, fastPeriod = fastPeriod, slowPeriod = slowPeriod)
        val fastP = gate.sanitizedFast
        val slowP = gate.sanitizedSlow
        if (candles.size < slowP) return emptyList()
        val closes = candles.map { it.close }
        val fastSeries = emaSeries(closes, fastP)
        val slowSeries = emaSeries(closes, slowP)
        val out = ArrayList<EmaTrendSnapshot>(candles.size)
        val lastIdx = candles.lastIndex
        for (i in candles.indices) {
            val f = fastSeries[i] ?: continue
            val s = slowSeries[i] ?: continue
            val c = candles[i]
            out.add(
                EmaTrendSnapshot(
                    fastPeriod = fastP,
                    slowPeriod = slowP,
                    emaFast = f,
                    emaSlow = s,
                    closePrice = c.close,
                    candleCloseTimeMs = c.closeTimeMs,
                    isForming = (i == lastIdx),
                ),
            )
        }
        return out
    }

    fun latestEmaTrendAt(series: List<EmaTrendSnapshot>, closeBoundaryMs: Long): EmaTrendSnapshot? {
        var latest: EmaTrendSnapshot? = null
        for (p in series) {
            if (p.candleCloseTimeMs + 1L <= closeBoundaryMs) {
                latest = p
            } else {
                break
            }
        }
        return latest
    }

    /**
     * Returns `(closedSnapshot, formingSnapshot)` for the configured EMA periods.
     * When [closedBoundaryMs] is supplied, the closed snapshot is causally anchored to that boundary.
     */
    fun evaluateEmaTrend(
        candles: List<Candle>,
        emaGate: EmaTrendGateConfig = EmaTrendGateConfig(),
        closedBoundaryMs: Long? = null,
    ): Pair<EmaTrendSnapshot?, EmaTrendSnapshot?> {
        val series = computeEmaTrendSeries(candles, emaGate.sanitizedFast, emaGate.sanitizedSlow)
        if (series.isEmpty()) return Pair(null, null)
        val forming = series.last()
        val completed = series.dropLast(1)
        val closed = when {
            completed.isEmpty() -> null
            closedBoundaryMs != null -> latestEmaTrendAt(completed, closedBoundaryMs)
            else -> completed.last()
        }
        return Pair(closed, forming)
    }

    fun buildCausal5mHistory(
        seriesByTf: Map<Timeframe, List<MacdPoint>>,
        engineMode: EngineMode,
        maxRows: Int = 24,
        h4Candles: List<Candle> = emptyList(),
        emaGate: EmaTrendGateConfig = EmaTrendGateConfig(),
    ): List<TurnHistoryRow> {
        val s1d = seriesByTf[Timeframe.D1] ?: return emptyList()
        val s4h = seriesByTf[Timeframe.H4] ?: return emptyList()
        val s1h = seriesByTf[Timeframe.H1] ?: return emptyList()
        val s15 = seriesByTf[Timeframe.M15] ?: return emptyList()
        val s5 = seriesByTf[Timeframe.M5] ?: return emptyList()
        val sw = seriesByTf[Timeframe.W1].orEmpty()
        if (s5.size < 2) return emptyList()

        val h4EmaSeries = if (h4Candles.isNotEmpty()) {
            computeEmaTrendSeries(h4Candles, emaGate.sanitizedFast, emaGate.sanitizedSlow).dropLast(1)
        } else {
            emptyList()
        }

        // Completed 5m candles only (exclude forming last bar)
        val completed5m = s5.dropLast(1).takeLast(maxRows)
        val out = ArrayList<TurnHistoryRow>(completed5m.size)
        for (m5 in completed5m) {
            val tMs = m5.candle.closeTimeMs + 1
            val d1 = latestClosedAt(s1d, tMs) ?: continue
            val h4 = latestClosedAt(s4h, tMs) ?: continue
            val h1 = latestClosedAt(s1h, tMs) ?: continue
            val m15 = latestClosedAt(s15, tMs) ?: continue

            val signals = PlaybookRouter.evaluateEntrySignals(d1, h1, m15, m5, engineMode)
            val entryLbl = when {
                signals.longEnter -> "LONG_ENTER"
                signals.shortEnter -> "SHORT_ENTER"
                else -> "—"
            }
            val ifShort = PlaybookRouter.evaluatePositionAction(
                d1 = d1, h4 = h4, h1 = h1, m15 = m15, m5 = m5,
                side = PositionSide.SHORT,
                livePrice = m5.candle.close,
                engineMode = engineMode,
            ).action.shortCode
            val ifLong = PlaybookRouter.evaluatePositionAction(
                d1 = d1, h4 = h4, h1 = h1, m15 = m15, m5 = m5,
                side = PositionSide.LONG,
                livePrice = m5.candle.close,
                engineMode = engineMode,
            ).action.shortCode

            out.add(
                TurnHistoryRow(
                    closeTimeMs = tMs,
                    closePrice = m5.candle.close,
                    highPrice = m5.candle.high,
                    lowPrice = m5.candle.low,
                    d1 = d1,
                    h4 = h4,
                    h1 = h1,
                    m15 = m15,
                    m5 = m5,
                    entryLabel = entryLbl,
                    ifShortAction = ifShort,
                    ifLongAction = ifLong,
                    w1 = latestClosedAt(sw, tMs),
                    h4EmaTrend = latestEmaTrendAt(h4EmaSeries, tMs),
                ),
            )
        }
        return out.reversed() // newest first for mobile ergonomics
    }
}
