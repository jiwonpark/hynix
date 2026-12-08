package com.jiwon.macdmonitor.engine

import java.util.Locale

private const val HOUR_MS = 3_600_000L

data class ShortTrendSettings(
    val enabled: Boolean = true,
    val fastHours: Int = DEFAULT_FAST_HOURS,
    val slowHours: Int = DEFAULT_SLOW_HOURS,
) {
    init {
        require(fastHours in 1 until slowHours && slowHours <= 168)
    }

    fun evaluate(hourly: List<MacdPoint>, boundaryMs: Long): ShortTrendCheck {
        if (!enabled) return ShortTrendCheck.OFF
        val hourCloseMs = boundaryMs - boundaryMs % HOUR_MS
        fun closeAt(timeMs: Long): Double? {
            val point = MacdEngine.latestClosedAt(hourly, timeMs) ?: return null
            return point.candle.close.takeIf {
                point.candle.closeTimeMs + 1L == timeMs && it.isFinite() && it > 0.0
            }
        }
        val latest = closeAt(hourCloseMs)
        val fast = closeAt(hourCloseMs - fastHours * HOUR_MS)
        val slow = closeAt(hourCloseMs - slowHours * HOUR_MS)
        if (latest == null || fast == null || slow == null) {
            return ShortTrendCheck(false, "WAITING · completed 1H price history unavailable")
        }
        val changes = String.format(
            Locale.US, "%dh %+.2f%% · %dh %+.2f%%",
            fastHours, (latest / fast - 1) * 100,
            slowHours, (latest / slow - 1) * 100,
        )
        val allowsShort = latest <= fast && latest <= slow
        val status = if (allowsShort) "PASS" else "BLOCKED · rising price"
        return ShortTrendCheck(allowsShort, "$status · $changes", hourCloseMs)
    }

    companion object {
        const val DEFAULT_FAST_HOURS = 4
        const val DEFAULT_SLOW_HOURS = 48
    }
}

data class ShortTrendCheck(
    val allowsShort: Boolean,
    val detail: String,
    val sourceCloseMs: Long? = null,
) {
    companion object {
        val OFF = ShortTrendCheck(true, "OFF")
    }
}
