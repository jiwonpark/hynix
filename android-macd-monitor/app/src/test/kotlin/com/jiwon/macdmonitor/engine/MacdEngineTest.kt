package com.jiwon.macdmonitor.engine

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.sin

class MacdEngineTest {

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
}
