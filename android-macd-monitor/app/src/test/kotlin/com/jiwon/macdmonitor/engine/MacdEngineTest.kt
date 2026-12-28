package com.jiwon.macdmonitor.engine

import com.jiwon.macdmonitor.data.MonitorConfig
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.sin

class MacdEngineTest {

    @Test
    fun weeklyMinimumWaitsForTheClosedWeekAndAllLowerSpans() {
        val cfg = MonitorConfig(minimumAlignmentSpan = Timeframe.W1)
        assertEquals(listOf(Timeframe.M5, Timeframe.M15, Timeframe.H1, Timeframe.H4, Timeframe.D1, Timeframe.W1),
            cfg.requiredAlignmentSpans)
        val fiveMinutes = 300_000L
        val week = 7 * 24 * 60 * 60_000L
        val boundary = 2 * week
        val lower = cfg.requiredAlignmentSpans.filter { it != Timeframe.W1 }.associateWith {
            listOf(makeTimedPoint(MacdState.S3, boundary - fiveMinutes, fiveMinutes))
        } + (Timeframe.M5 to List(2) { makeTimedPoint(MacdState.S3, boundary + it * fiveMinutes, fiveMinutes) })
        val forming = makeTimedPoint(MacdState.S7, boundary, week)
        val closed = makeTimedPoint(MacdState.S3, boundary - week, week)
        fun result(weekly: List<MacdPoint>, minimum: Int) = PlaybookRouter.evaluateAlignmentWithCatchUp(
            lower + (Timeframe.W1 to weekly), 0L, UnanimousAlignment.NONE, 0L,
            candidates = cfg.alignmentCandidates, progressive = true, minimumMatches = minimum,
        )!!
        assertEquals(null, result(emptyList(), 6).triggeredStatus)
        assertEquals(null, result(listOf(forming), 6).triggeredStatus)
        assertEquals(5, result(emptyList(), 5).triggeredStatus?.totalCount)
        val full = result(listOf(closed, forming), 6).triggeredStatus
        assertEquals(6, full?.totalCount)
        assertEquals(UnanimousAlignment.ALL_BUY, full?.alignment)
        assertEquals(MacdState.S3, full?.statesByTf?.toMap()?.get(Timeframe.W1))
    }

    @Test
    fun hourlyMinimumRequiresFiveMinuteFifteenMinuteAndHourlyAgreement() {
        val cfg = MonitorConfig(minimumAlignmentSpan = Timeframe.H1, alignmentTimeframes = setOf(Timeframe.H4))
        assertEquals(listOf(Timeframe.M5, Timeframe.M15, Timeframe.H1), cfg.requiredAlignmentSpans)
        assertEquals(PlaybookRouter.DEFAULT_ALIGNMENT_TIMEFRAMES, cfg.alignmentCandidates.timeframes)
        val allSell = cfg.alignmentCandidates.timeframes.associateWith { MacdState.S7 }
        fun alert(states: Map<Timeframe, MacdState>) = PlaybookRouter.evaluateNarrowestAlignment(
            states, cfg.alignmentCandidates, cfg.requiredAlignmentSpans.size,
        )
        val belowMinimum = alert(allSell + (Timeframe.H1 to MacdState.S3))
        assertEquals(2, belowMinimum.totalCount)
        assertEquals(UnanimousAlignment.NONE, belowMinimum.alignment)
        assertEquals(UnanimousAlignment.NONE, alert(allSell - Timeframe.M15).alignment)
        val qualifies = alert(allSell + (Timeframe.H4 to MacdState.S3))
        assertEquals(3, qualifies.totalCount)
        assertEquals(UnanimousAlignment.ALL_SELL, qualifies.alignment)
        assertEquals(4, alert(allSell).totalCount)
        assertEquals(UnanimousAlignment.ALL_BUY, alert(allSell.mapValues { MacdState.S3 }).alignment)
    }


    @Test
    fun parabolicForecastCanCrossZeroAndRejectsGaps() {
        val prior = makePoint(s = -4.0, h = -4.0, dh = 1.0).copy(
            candle = Candle(0L, 299_999L, 1.0, 1.0, 1.0, 1.0, 1.0), signalPrev = -5.0)
        val last = makePoint(s = -1.0, h = -1.0, dh = 3.0, dhPrev = 1.0).copy(
            candle = Candle(300_000L, 599_999L, 1.0, 1.0, 1.0, 1.0, 1.0), signalPrev = -4.0)
        val forecast = MacdEngine.predictParabolic(listOf(prior, last), 600_000L)!!
        assertEquals(3.0, forecast.signal, 0.0)
        assertEquals(3.0, forecast.hist, 0.0)
        assertEquals(MacdState.S3, forecast.state)
        val gap = last.copy(candle = last.candle.copy(openTimeMs = 300_001L))
        assertEquals(null, MacdEngine.predictParabolic(listOf(prior, gap), 600_000L))
        val invalid = last.copy(signal = Double.NaN)
        assertEquals(null, MacdEngine.predictParabolic(listOf(prior, invalid), 600_000L))
    }

    @Test
    fun parabolicForecastUsesClosedDerivativesAndIgnoresFormingValues() {
        val candles = syntheticCandles()
        val series = MacdEngine.computeSeries(candles)
        val boundary = candles.last().openTimeMs
        val forecast = MacdEngine.predictParabolic(series, boundary)!!
        val last = series[series.lastIndex - 1]
        val prior = series[series.lastIndex - 2]
        val expectedDs = last.deltaSignal + 0.5 * (last.deltaSignal - prior.deltaSignal)
        val expectedDh = last.deltaHist + 0.5 * (last.deltaHist - last.deltaHistPrev)
        assertEquals(last.signal + expectedDs, forecast.signal, 1e-12)
        assertEquals(last.hist + expectedDh, forecast.hist, 1e-12)
        assertEquals(MacdState.classify(forecast.signal, forecast.hist, expectedDh), forecast.state)
        assertEquals(boundary, forecast.sourceCloseTimeMs)
        assertEquals(boundary + 300_000L, forecast.targetCloseTimeMs)
        val changed = series.dropLast(1) + series.last().copy(signal = 1e9, hist = -1e9)
        assertEquals(forecast, MacdEngine.predictParabolic(changed, boundary))
        assertEquals(forecast, MacdEngine.predictParabolic(series.dropLast(1), boundary))
        assertEquals(null, MacdEngine.predictParabolic(listOf(last), boundary))
    }

    private fun syntheticCandles(n: Int = 150): List<Candle> {
        var price = 60000.0
        return List(n) { i ->
            val wave = sin(i / 6.0) * 450.0 + i * 8.0
            val close = price + wave
            Candle(
                openTimeMs = i * 300_000L,
                closeTimeMs = (i + 1) * 300_000L - 1L,
                open = close - 20.0,
                high = close + 60.0,
                low = close - 60.0,
                close = close,
                volume = 100.0,
            )
        }
    }

    private fun makePoint(
        s: Double,
        h: Double,
        dh: Double,
        hPrev: Double = h - dh,
        dhPrev: Double = dh,
        close: Double = 60500.0,
    ): MacdPoint {
        val c = Candle(0L, 299_999L, close, close + 50.0, close - 50.0, close, 100.0)
        return MacdPoint(
            candle = c,
            macd = s + h,
            signal = s,
            signalPrev = s - 0.25 * h,
            hist = h,
            histPrev = hPrev,
            deltaHist = dh,
            deltaHistPrev = dhPrev,
            atr14 = 100.0,
            state = MacdState.classify(s, h, dh),
        )
    }

    @Test
    fun macdExactDerivativeIdentitiesHold() {
        val pts = MacdEngine.computeSeries(syntheticCandles(180))
        assertTrue(pts.size > 100)
        // Skip first point where signalPrev came from SMA seed; check steady-state EMA recursion
        for (i in 2 until pts.size) {
            val p = pts[i]
            val prev = pts[i - 1]
            // Exact mathematical identity for EMA(9): dS == 0.25 * H and d2S == 0.25 * dH
            assertEquals(0.25 * p.hist, p.deltaSignal, 1e-9)
            assertEquals(0.25 * p.deltaHist, p.deltaSignal - prev.deltaSignal, 1e-9)
        }
    }

    @Test
    fun classifiesAllEightStatesAccurately() {
        assertEquals(MacdState.S1, MacdState.classify(-10.0, -5.0, +2.0))
        assertEquals(MacdState.S2, MacdState.classify(-10.0, +5.0, +2.0))
        assertEquals(MacdState.S3, MacdState.classify(+10.0, +5.0, +2.0))
        assertEquals(MacdState.S4, MacdState.classify(+10.0, +5.0, -2.0))
        assertEquals(MacdState.S5, MacdState.classify(+10.0, -5.0, -2.0))
        assertEquals(MacdState.S6, MacdState.classify(+10.0, -5.0, +2.0))
        assertEquals(MacdState.S7, MacdState.classify(-10.0, -5.0, -2.0))
        assertEquals(MacdState.S8, MacdState.classify(-10.0, +5.0, -2.0))
    }

    @Test
    fun flipOverPropertyMatchesCounterTrendShortExitAndLongEnter() {
        val d1 = makePoint(s = -4195.0, h = +431.0, dh = +131.0) // S2 LONG_ONLY
        val h4 = makePoint(s = -180.0, h = +110.0, dh = +60.0)   // S2
        val h1 = makePoint(s = +41.0, h = +205.0, dh = -4.0)     // S4 (H > 0)
        val m15 = makePoint(s = +294.0, h = -53.9, dh = +11.0)   // S6 (dH > 0)
        val m5 = makePoint(s = -0.2, h = +8.6, dh = +10.4, hPrev = -1.8) // S2 cross up

        val flatDecision = PlaybookRouter.evaluatePositionAction(
            d1, h4, h1, m15, m5, PositionSide.FLAT, 60585.0, EngineMode.PLAYBOOK_5TF,
        )
        val shortDecision = PlaybookRouter.evaluatePositionAction(
            d1, h4, h1, m15, m5, PositionSide.SHORT, 60585.0, EngineMode.PLAYBOOK_5TF,
        )

        assertEquals(MacroRegime.LONG_ONLY, flatDecision.regime)
        assertEquals(TradeAction.LONG_ENTER, flatDecision.action)
        assertEquals(TradeAction.SHORT_EXIT, shortDecision.action)
        // Entry signal stream invariant: identical regardless of open position!
        assertTrue(flatDecision.entrySignals.longEnter)
        assertTrue(shortDecision.entrySignals.longEnter)
        assertFalse(shortDecision.entrySignals.shortEnter)
    }

    @Test
    fun shortIncreaseBlockedIn1dLongOnly() {
        val d1 = makePoint(s = -4195.0, h = +431.0, dh = +131.0) // S2 LONG_ONLY
        val h4 = makePoint(s = -180.0, h = +110.0, dh = +60.0)
        val h1 = makePoint(s = -20.0, h = -15.0, dh = -5.0)
        val m15 = makePoint(s = +200.0, h = -10.0, dh = -5.0, hPrev = +2.0)
        val m5 = makePoint(s = +50.0, h = -5.0, dh = -6.0, hPrev = +1.0)

        val shortDec = PlaybookRouter.evaluatePositionAction(
            d1, h4, h1, m15, m5, PositionSide.SHORT, 60400.0, EngineMode.PLAYBOOK_5TF,
        )
        assertEquals(TradeAction.HOLD, shortDec.action)
    }

    @Test
    fun swing1hPullbackEngineEntersOnS1S6AndExitsOnCross() {
        val d1 = makePoint(s = -4000.0, h = +300.0, dh = +50.0)
        val h4 = makePoint(s = -100.0, h = +80.0, dh = +20.0)
        val h1Turn = makePoint(s = +50.0, h = -20.0, dh = +5.0, hPrev = -25.0, dhPrev = -3.0)
        val dummy = makePoint(s = 0.0, h = 0.0, dh = 0.0)

        val enterDec = PlaybookRouter.evaluatePositionAction(
            d1, h4, h1Turn, dummy, dummy, PositionSide.FLAT, 60500.0, EngineMode.SWING_1H_PULLBACK,
        )
        assertEquals(TradeAction.LONG_ENTER, enterDec.action)

        val h1CrossDown = makePoint(s = +50.0, h = -2.0, dh = -6.0, hPrev = +4.0)
        val exitDec = PlaybookRouter.evaluatePositionAction(
            d1, h4, h1CrossDown, dummy, dummy, PositionSide.LONG, 61000.0, EngineMode.SWING_1H_PULLBACK,
        )
        assertEquals(TradeAction.LONG_EXIT, exitDec.action)
    }

    @Test
    fun progressiveChimesCountOnlyConsecutiveNarrowestMatches() {
        val frames = listOf(Timeframe.M5, Timeframe.M15, Timeframe.H1, Timeframe.H4, Timeframe.D1)
        val candidates = AlignmentCandidates(timeframes = frames.toSet())
        for ((direction, state) in listOf(UnanimousAlignment.ALL_BUY to MacdState.S3,
                UnanimousAlignment.ALL_SELL to MacdState.S7)) {
            for (count in 1..5) {
                val states = frames.associateWith { if (frames.indexOf(it) < count) state else MacdState.S1 }
                val actual = PlaybookRouter.evaluateNarrowestAlignment(states, candidates)
                assertEquals(direction, actual.alignment)
                assertEquals(count, actual.totalCount)
            }
        }
        // A wider match beyond a gap cannot increase the chime tier.
        val gap = mapOf(Timeframe.M5 to MacdState.S3, Timeframe.M15 to MacdState.S1,
            Timeframe.H1 to MacdState.S3, Timeframe.H4 to MacdState.S3)
        assertEquals(1, PlaybookRouter.evaluateNarrowestAlignment(gap).totalCount)
        assertEquals(0, PlaybookRouter.evaluateNarrowestAlignment(gap - Timeframe.M5).totalCount)
        val subset = AlignmentCandidates(timeframes = setOf(Timeframe.M15, Timeframe.H1))
        assertEquals(2, PlaybookRouter.evaluateNarrowestAlignment(
            mapOf(Timeframe.M15 to MacdState.S7, Timeframe.H1 to MacdState.S5), subset).totalCount)
    }

    @Test
    fun progressiveCatchUpNotifiesStageChangesOnceAndIgnoresForming() {
        val five = 300_000L
        val hour = 3_600_000L
        val boundary = 4 * hour
        val m5 = List(4) { makeTimedPoint(MacdState.S3, boundary + it * five, five) }
        val m15 = listOf(makeTimedPoint(MacdState.S1, boundary - 900_000L, 900_000L),
            makeTimedPoint(MacdState.S3, boundary, 900_000L),
            makeTimedPoint(MacdState.S3, boundary + 900_000L, 900_000L))
        val series = mapOf(
            Timeframe.M5 to m5, Timeframe.M15 to m15,
            Timeframe.H1 to listOf(makeTimedPoint(MacdState.S1, boundary - hour, hour)),
            Timeframe.H4 to listOf(makeTimedPoint(MacdState.S1, 0L, boundary)))
        val stamp = m5[2].candle.closeTimeMs
        fun result(priorCount: Int, alerted: Long = m5[1].candle.closeTimeMs, minimumMatches: Int = 1) =
            PlaybookRouter.evaluateAlignmentWithCatchUp(series, m5[1].candle.closeTimeMs,
                UnanimousAlignment.ALL_BUY, alerted, progressive = true, lastAlignedCount = priorCount,
                minimumMatches = minimumMatches)!!
        assertEquals(2, result(1).triggeredStatus?.totalCount)
        assertEquals(2, result(1, minimumMatches = 2).triggeredStatus?.totalCount)
        assertEquals(null, result(1, minimumMatches = 3).triggeredStatus)
        assertEquals(null, result(2).triggeredStatus)
        assertEquals(null, result(1, stamp).triggeredStatus)
        // Replacing the still-forming 15m value leaves the completed tier unchanged.
        val changed = series + (Timeframe.M15 to (m15.dropLast(1) + m15.last().copy(state = MacdState.S7)))
        val actual = PlaybookRouter.evaluateAlignmentWithCatchUp(changed, 0L,
            UnanimousAlignment.NONE, 0L, progressive = true)!!
        assertEquals(2, actual.latest.totalCount)
    }

    @Test
    fun unanimousFourTfAlignmentDetectsAllBuyAllSellAndMixed() {
        val allBuy = PlaybookRouter.evaluateFourTfAlignment(
            h4 = MacdState.S2,
            h1 = MacdState.S6,
            m15 = MacdState.S3,
            m5 = MacdState.S2,
        )
        assertEquals(UnanimousAlignment.ALL_BUY, allBuy.alignment)
        assertEquals(4, allBuy.buyCount)
        assertEquals(0, allBuy.sellCount)

        val allSell = PlaybookRouter.evaluateFourTfAlignment(
            h4 = MacdState.S8,
            h1 = MacdState.S5,
            m15 = MacdState.S7,
            m5 = MacdState.S5,
        )
        assertEquals(UnanimousAlignment.ALL_SELL, allSell.alignment)
        assertEquals(0, allSell.buyCount)
        assertEquals(4, allSell.sellCount)

        // Hold/cooling state S4 breaks unanimous buy
        val mixedBuy = PlaybookRouter.evaluateFourTfAlignment(
            h4 = MacdState.S4,
            h1 = MacdState.S6,
            m15 = MacdState.S2,
            m5 = MacdState.S3,
        )
        assertEquals(UnanimousAlignment.NONE, mixedBuy.alignment)
        assertEquals(3, mixedBuy.buyCount)
        assertEquals(0, mixedBuy.sellCount)

        // Early bottoming state S1 breaks unanimous sell
        val mixedSell = PlaybookRouter.evaluateFourTfAlignment(
            h4 = MacdState.S8,
            h1 = MacdState.S5,
            m15 = MacdState.S7,
            m5 = MacdState.S1,
        )
        assertEquals(UnanimousAlignment.NONE, mixedSell.alignment)
        assertEquals(0, mixedSell.buyCount)
        assertEquals(3, mixedSell.sellCount)
    }

    private fun makeTimedPoint(state: MacdState, openMs: Long, durationMs: Long): MacdPoint {
        val (s, h, dh) = when (state) {
            MacdState.S1 -> Triple(-10.0, -5.0, +2.0)
            MacdState.S2 -> Triple(-10.0, +5.0, +2.0)
            MacdState.S3 -> Triple(+10.0, +5.0, +2.0)
            MacdState.S4 -> Triple(+10.0, +5.0, -2.0)
            MacdState.S5 -> Triple(+10.0, -5.0, -2.0)
            MacdState.S6 -> Triple(+10.0, -5.0, +2.0)
            MacdState.S7 -> Triple(-10.0, -5.0, -2.0)
            MacdState.S8 -> Triple(-10.0, +5.0, -2.0)
        }
        val c = Candle(openMs, openMs + durationMs - 1L, 60000.0, 60050.0, 59950.0, 60000.0, 100.0)
        return MacdPoint(
            candle = c,
            macd = s + h,
            signal = s,
            signalPrev = s - 0.25 * h,
            hist = h,
            histPrev = h - dh,
            deltaHist = dh,
            deltaHistPrev = dh,
            atr14 = 100.0,
            state = state,
        )
    }

    @Test
    fun catchUpEvaluatorNeverAlertsOnBrokenAlignmentAndCatchesFreshActiveReEntry() {
        val m5Ms = 300_000L
        val base = 1_700_000_000_000L - (1_700_000_000_000L % (4 * 3600_000L))
        // Higher TFs all closed in SELL states (S5 / S7 / S7) across the window
        val h4 = listOf(makeTimedPoint(MacdState.S5, base, 4 * 3600_000L), makeTimedPoint(MacdState.S5, base + 4 * 3600_000L, 4 * 3600_000L))
        val h1 = listOf(makeTimedPoint(MacdState.S7, base + 3 * 3600_000L, 3600_000L), makeTimedPoint(MacdState.S7, base + 4 * 3600_000L, 3600_000L))
        val m15 = listOf(makeTimedPoint(MacdState.S7, base + 4 * 3600_000L - 900_000L, 900_000L), makeTimedPoint(MacdState.S7, base + 4 * 3600_000L, 900_000L))

        val t0 = base + 4 * 3600_000L
        // Closed 5m bars: bar0=S1 (none), bar1=S7 (ALL_SELL), bar2=S2 (BROKEN!), plus forming bar3
        val m5Broken = listOf(
            makeTimedPoint(MacdState.S1, t0 + 0 * m5Ms, m5Ms),
            makeTimedPoint(MacdState.S7, t0 + 1 * m5Ms, m5Ms),
            makeTimedPoint(MacdState.S2, t0 + 2 * m5Ms, m5Ms),
            makeTimedPoint(MacdState.S2, t0 + 3 * m5Ms, m5Ms), // forming
        )
        val series = mapOf(
            Timeframe.H4 to h4,
            Timeframe.H1 to h1,
            Timeframe.M15 to m15,
            Timeframe.M5 to m5Broken,
        )

        // 1. Fresh install (lastChecked=0): ignores historical bar1 since latest closed bar2 is NONE
        val fresh = PlaybookRouter.evaluateAlignmentWithCatchUp(
            seriesByTf = series,
            lastChecked5mCloseMs = 0L,
            lastUnanimousAlignment = UnanimousAlignment.NONE,
            lastAlertedCandleMs = 0L,
        )!!
        assertEquals(UnanimousAlignment.NONE, fresh.latest.alignment)
        assertEquals(null, fresh.triggeredStatus)

        // 2. Wake-up AFTER bar1 broke into bar2=S2: MUST NOT fire a stale/false ALL_SELL alert!
        val broken = PlaybookRouter.evaluateAlignmentWithCatchUp(
            seriesByTf = series,
            lastChecked5mCloseMs = m5Broken[0].candle.closeTimeMs,
            lastUnanimousAlignment = UnanimousAlignment.NONE,
            lastAlertedCandleMs = 0L,
        )!!
        assertEquals(UnanimousAlignment.NONE, broken.latest.alignment)
        assertEquals(null, broken.triggeredStatus)

        // 3. Active alignment: bar1 & bar2 both ALL_SELL -> fires on latest active closed bar2!
        val m5Live = listOf(
            makeTimedPoint(MacdState.S1, t0 + 0 * m5Ms, m5Ms),
            makeTimedPoint(MacdState.S7, t0 + 1 * m5Ms, m5Ms),
            makeTimedPoint(MacdState.S7, t0 + 2 * m5Ms, m5Ms),
            makeTimedPoint(MacdState.S7, t0 + 3 * m5Ms, m5Ms), // forming
        )
        val liveRes = PlaybookRouter.evaluateAlignmentWithCatchUp(
            seriesByTf = series + (Timeframe.M5 to m5Live),
            lastChecked5mCloseMs = m5Live[0].candle.closeTimeMs,
            lastUnanimousAlignment = UnanimousAlignment.NONE,
            lastAlertedCandleMs = 0L,
        )!!
        assertEquals(UnanimousAlignment.ALL_SELL, liveRes.triggeredStatus?.alignment)
        assertEquals(m5Live[2].candle.closeTimeMs, liveRes.triggeredCandleCloseMs)
        assertEquals(m5Live[2].candle.close, liveRes.triggeredCandleClosePrice, 1e-6)

        // 4. Staying ALL_SELL across next candle does NOT re-alert
        val contRes = PlaybookRouter.evaluateAlignmentWithCatchUp(
            seriesByTf = series + (Timeframe.M5 to m5Live),
            lastChecked5mCloseMs = m5Live[1].candle.closeTimeMs,
            lastUnanimousAlignment = UnanimousAlignment.ALL_SELL,
            lastAlertedCandleMs = m5Live[1].candle.closeTimeMs,
        )!!
        assertEquals(null, contRes.triggeredStatus)

        // 5. Break-and-re-entry while asleep: bar0=ALL_SELL (already alerted), bar1=S1 (broke), bar2=S7 (re-entered!) -> fires fresh alert!
        val m5ReEntry = listOf(
            makeTimedPoint(MacdState.S7, t0 + 0 * m5Ms, m5Ms),
            makeTimedPoint(MacdState.S1, t0 + 1 * m5Ms, m5Ms),
            makeTimedPoint(MacdState.S7, t0 + 2 * m5Ms, m5Ms),
            makeTimedPoint(MacdState.S7, t0 + 3 * m5Ms, m5Ms), // forming
        )
        val reEntryRes = PlaybookRouter.evaluateAlignmentWithCatchUp(
            seriesByTf = series + (Timeframe.M5 to m5ReEntry),
            lastChecked5mCloseMs = m5ReEntry[0].candle.closeTimeMs,
            lastUnanimousAlignment = UnanimousAlignment.ALL_SELL,
            lastAlertedCandleMs = m5ReEntry[0].candle.closeTimeMs,
        )!!
        assertEquals(UnanimousAlignment.ALL_SELL, reEntryRes.triggeredStatus?.alignment)
        assertEquals(m5ReEntry[2].candle.closeTimeMs, reEntryRes.triggeredCandleCloseMs)
    }

    @Test
    fun customAlignmentCandidatesSupportSubsetTimeframesAndCustomStates() {
        val stateMap = mapOf(
            Timeframe.D1 to MacdState.S2,
            Timeframe.H4 to MacdState.S7,
            Timeframe.H1 to MacdState.S1,
            Timeframe.M15 to MacdState.S2,
            Timeframe.M5 to MacdState.S3,
        )

        // Default 4-TF (4H·1H·15m·5m) with BUY={S2,S3,S6} is MIXED (2/4 BUY)
        val defaultStatus = PlaybookRouter.evaluateAlignment(stateMap)
        assertEquals(UnanimousAlignment.NONE, defaultStatus.alignment)
        assertEquals(2, defaultStatus.buyCount)
        assertEquals(4, defaultStatus.totalCount)

        // Selecting 1H·15m·5m + adding S1 to BUY candidates -> ALL-3 BUY!
        val intradayCandidates = AlignmentCandidates(
            timeframes = setOf(Timeframe.H1, Timeframe.M15, Timeframe.M5),
            buyStates = setOf(MacdState.S1, MacdState.S2, MacdState.S3, MacdState.S6),
            sellStates = setOf(MacdState.S5, MacdState.S7),
        )
        val customStatus = PlaybookRouter.evaluateAlignment(stateMap, intradayCandidates)
        assertEquals(UnanimousAlignment.ALL_BUY, customStatus.alignment)
        assertEquals("ALL-3 BUY", customStatus.alignmentHeadline)
        assertEquals("1H:S1 · 15m:S2 · 5m:S3", customStatus.summaryLine)
        assertEquals(3, customStatus.buyCount)
        assertEquals(3, customStatus.totalCount)

        // Clearing BUY states disables BUY alignment cleanly without false matches
        val sellOnlyCandidates = AlignmentCandidates(
            timeframes = setOf(Timeframe.M15, Timeframe.M5),
            buyStates = emptySet(),
            sellStates = setOf(MacdState.S7),
        )
        val sellOnlyStatus = PlaybookRouter.evaluateAlignment(stateMap, sellOnlyCandidates)
        assertEquals(UnanimousAlignment.NONE, sellOnlyStatus.alignment)
        assertEquals(0, sellOnlyStatus.buyCount)
    }

    @Test
    fun nextFiveMinuteAlarmAlwaysAlignsFiveSecondsAfterBoundary() {
        val m5 = 300_000L
        val base = 1_700_000_000_000L - (1_700_000_000_000L % m5)
        assertEquals(
            base + m5 + 5_000L,
            com.jiwon.macdmonitor.monitor.SignalCheckWorker.nextFiveMinuteTriggerMs(base + 1_000L),
        )
        assertEquals(
            base + m5 + 5_000L,
            com.jiwon.macdmonitor.monitor.SignalCheckWorker.nextFiveMinuteTriggerMs(base + 299_000L),
        )
        assertEquals(
            base + 2 * m5 + 5_000L,
            com.jiwon.macdmonitor.monitor.SignalCheckWorker.nextFiveMinuteTriggerMs(base + m5 + 5_000L),
        )
    }

    private fun linearCandles(
        count: Int,
        startPrice: Double,
        stepPerBar: Double,
        startMs: Long = 0L,
        durationMs: Long = 4 * 3_600_000L,
    ): List<Candle> = List(count) { i ->
        val px = startPrice + i * stepPerBar
        Candle(
            openTimeMs = startMs + i * durationMs,
            closeTimeMs = startMs + (i + 1) * durationMs - 1L,
            open = px,
            high = px + 10.0,
            low = px - 10.0,
            close = px,
            volume = 100.0,
        )
    }

    @Test
    fun emaTrendGateBlocksCounterTrendAndAllowsWithTrend() {
        val bullCandles = linearCandles(count = 260, startPrice = 40000.0, stepPerBar = 50.0)
        val bearCandles = linearCandles(count = 260, startPrice = 80000.0, stepPerBar = -50.0)
        val gateOn = EmaTrendGateConfig(enabled = true, fastPeriod = 50, slowPeriod = 200)
        val gateOff = EmaTrendGateConfig(enabled = false, fastPeriod = 50, slowPeriod = 200)

        val (bullClosed, _) = MacdEngine.evaluateEmaTrend(bullCandles, gateOn)
        val (bearClosed, _) = MacdEngine.evaluateEmaTrend(bearCandles, gateOn)
        assertTrue(bullClosed != null && bullClosed.bias == MacroEmaBias.BULLISH && bullClosed.emaFast > bullClosed.emaSlow)
        assertTrue(bearClosed != null && bearClosed.bias == MacroEmaBias.BEARISH && bearClosed.emaFast < bearClosed.emaSlow)

        val allBuyStates = mapOf(
            Timeframe.H4 to MacdState.S3,
            Timeframe.H1 to MacdState.S2,
            Timeframe.M15 to MacdState.S6,
            Timeframe.M5 to MacdState.S3,
        )
        val allSellStates = allBuyStates.mapValues { MacdState.S7 }

        // Gate ON + Bullish 4H EMA(50/200): BUY passes, SELL blocked
        val buyPass = PlaybookRouter.evaluateAlignment(allBuyStates, emaGate = gateOn, emaTrend = bullClosed)
        assertEquals(UnanimousAlignment.ALL_BUY, buyPass.alignment)
        assertFalse(buyPass.blockedByEmaGate)

        val sellBlocked = PlaybookRouter.evaluateAlignment(allSellStates, emaGate = gateOn, emaTrend = bullClosed)
        assertEquals(UnanimousAlignment.NONE, sellBlocked.alignment)
        assertEquals(UnanimousAlignment.ALL_SELL, sellBlocked.rawAlignment)
        assertTrue(sellBlocked.blockedByEmaGate)

        // Gate ON + Bearish 4H EMA(50/200): SELL passes, BUY blocked
        val sellPass = PlaybookRouter.evaluateAlignment(allSellStates, emaGate = gateOn, emaTrend = bearClosed)
        assertEquals(UnanimousAlignment.ALL_SELL, sellPass.alignment)
        assertFalse(sellPass.blockedByEmaGate)

        val buyBlocked = PlaybookRouter.evaluateAlignment(allBuyStates, emaGate = gateOn, emaTrend = bearClosed)
        assertEquals(UnanimousAlignment.NONE, buyBlocked.alignment)
        assertEquals(UnanimousAlignment.ALL_BUY, buyBlocked.rawAlignment)
        assertTrue(buyBlocked.blockedByEmaGate)

        // Gate ON + unavailable EMA data: fail-safe block
        val noDataBlocked = PlaybookRouter.evaluateAlignment(allBuyStates, emaGate = gateOn, emaTrend = null)
        assertEquals(UnanimousAlignment.NONE, noDataBlocked.alignment)
        assertTrue(noDataBlocked.blockedByEmaGate)

        // Gate OFF: counter-trend still passes while preserving EMA telemetry
        val offPass = PlaybookRouter.evaluateAlignment(allBuyStates, emaGate = gateOff, emaTrend = bearClosed)
        assertEquals(UnanimousAlignment.ALL_BUY, offPass.alignment)
        assertFalse(offPass.blockedByEmaGate)
        assertEquals(MacroEmaBias.BEARISH, offPass.emaTrend?.bias)
    }

    @Test
    fun emaTrendGateInCatchUpRespectsClosed4hBoundaryAndIgnoresForming4hBar() {
        val h4Ms = 4 * 3_600_000L
        val m5Ms = 300_000L
        // 240 declining closed 4H candles (EMA50 < EMA200 -> BEARISH), plus a huge forming 4H spike
        val closedBear = linearCandles(count = 240, startPrice = 80000.0, stepPerBar = -40.0, startMs = 0L, durationMs = h4Ms)
        val lastClosedCloseMs = closedBear.last().closeTimeMs
        val formingStartMs = lastClosedCloseMs + 1L
        val formingHugeSpike = Candle(
            openTimeMs = formingStartMs,
            closeTimeMs = formingStartMs + h4Ms - 1L,
            open = 70000.0,
            high = 500000.0,
            low = 70000.0,
            close = 500000.0,
            volume = 100.0,
        )
        val h4Candles = closedBear + formingHugeSpike

        val series = mapOf(
            Timeframe.H4 to listOf(makeTimedPoint(MacdState.S3, lastClosedCloseMs - h4Ms + 1L, h4Ms), makeTimedPoint(MacdState.S3, formingStartMs, h4Ms)),
            Timeframe.H1 to listOf(makeTimedPoint(MacdState.S3, formingStartMs - 3_600_000L, 3_600_000L), makeTimedPoint(MacdState.S3, formingStartMs, 3_600_000L)),
            Timeframe.M15 to listOf(makeTimedPoint(MacdState.S3, formingStartMs - 900_000L, 900_000L), makeTimedPoint(MacdState.S3, formingStartMs, 900_000L)),
            Timeframe.M5 to listOf(
                makeTimedPoint(MacdState.S1, formingStartMs, m5Ms),
                makeTimedPoint(MacdState.S3, formingStartMs + m5Ms, m5Ms),
                makeTimedPoint(MacdState.S3, formingStartMs + 2 * m5Ms, m5Ms), // forming 5m
            ),
        )

        val gateOn = EmaTrendGateConfig(enabled = true, fastPeriod = 50, slowPeriod = 200)
        // Even though forming 4H spiked to 500k, the CLOSED 4H EMA(50/200) is still BEARISH -> BUY MUST be blocked!
        val resBlocked = PlaybookRouter.evaluateAlignmentWithCatchUp(
            seriesByTf = series,
            lastChecked5mCloseMs = formingStartMs + m5Ms - 1L,
            lastUnanimousAlignment = UnanimousAlignment.NONE,
            lastAlertedCandleMs = 0L,
            progressive = true,
            minimumMatches = 4,
            h4Candles = h4Candles,
            emaGate = gateOn,
        )!!
        assertEquals(UnanimousAlignment.NONE, resBlocked.latest.alignment)
        assertTrue(resBlocked.latest.blockedByEmaGate)
        assertEquals(null, resBlocked.triggeredStatus)

        // When SELL aligns under BEARISH closed 4H EMA(50/200), catch-up triggers normally
        val sellSeries = series.mapValues { (tf, pts) ->
            if (tf == Timeframe.M5) {
                listOf(
                    makeTimedPoint(MacdState.S1, formingStartMs, m5Ms),
                    makeTimedPoint(MacdState.S7, formingStartMs + m5Ms, m5Ms),
                    makeTimedPoint(MacdState.S7, formingStartMs + 2 * m5Ms, m5Ms),
                )
            } else {
                pts.map { it.copy(state = MacdState.S7) }
            }
        }
        val resAllowed = PlaybookRouter.evaluateAlignmentWithCatchUp(
            seriesByTf = sellSeries,
            lastChecked5mCloseMs = formingStartMs + m5Ms - 1L,
            lastUnanimousAlignment = UnanimousAlignment.NONE,
            lastAlertedCandleMs = 0L,
            progressive = true,
            minimumMatches = 4,
            h4Candles = h4Candles,
            emaGate = gateOn,
        )!!
        assertEquals(UnanimousAlignment.ALL_SELL, resAllowed.triggeredStatus?.alignment)
        assertFalse(resAllowed.latest.blockedByEmaGate)
        assertEquals(MacroEmaBias.BEARISH, resAllowed.latest.emaTrend?.bias)
    }

    @Test
    fun emaGateSupportsCustomPeriodsAndSanitizesBounds() {
        val cfg = EmaTrendGateConfig(enabled = true, fastPeriod = 100, slowPeriod = 50)
        assertEquals(100, cfg.sanitizedFast)
        assertEquals(101, cfg.sanitizedSlow)

        val candles = linearCandles(count = 80, startPrice = 100.0, stepPerBar = 1.0)
        val (closed20_50, _) = MacdEngine.evaluateEmaTrend(
            candles = candles,
            emaGate = EmaTrendGateConfig(enabled = true, fastPeriod = 20, slowPeriod = 50),
        )
        assertTrue(closed20_50 != null && closed20_50.bias == MacroEmaBias.BULLISH)
        assertEquals(20, closed20_50!!.fastPeriod)
        assertEquals(50, closed20_50.slowPeriod)
    }
}
