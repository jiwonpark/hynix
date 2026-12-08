package com.jiwon.macdmonitor.data

import android.content.Context
import com.jiwon.macdmonitor.engine.AlignmentCandidates
import com.jiwon.macdmonitor.engine.EngineMode
import com.jiwon.macdmonitor.engine.MacdState
import com.jiwon.macdmonitor.engine.PlaybookRouter
import com.jiwon.macdmonitor.engine.PositionSide
import com.jiwon.macdmonitor.engine.ShortTrendSettings
import com.jiwon.macdmonitor.engine.Timeframe

data class MonitorConfig(
    val symbol: String = "BTCUSDT",
    val positionSide: PositionSide = PositionSide.FLAT,
    val engineMode: EngineMode = EngineMode.PLAYBOOK_5TF,
    val invalidationHigh: Double? = null,
    val supportLow: Double? = null,
    val shortTrendSettings: ShortTrendSettings = ShortTrendSettings(),
    val backgroundEnabled: Boolean = true,
    val backgroundIntervalMinutes: Int = 5,
    val unanimousAlertEnabled: Boolean = true,
    val unanimousIncludeForming: Boolean = false,
    val alignmentTimeframes: Set<Timeframe> = PlaybookRouter.DEFAULT_ALIGNMENT_TIMEFRAMES,
    val alignmentBuyStates: Set<MacdState> = PlaybookRouter.BUY_STATES,
    val alignmentSellStates: Set<MacdState> = PlaybookRouter.SELL_STATES,
    val lastUnanimousAlignment: String = "NONE",
    val lastAlignedCount: Int = 0,
    val lastChecked5mCloseMs: Long = 0L,
    val lastUnanimousCandleMs: Long = 0L,
    val lastFormingAlertMs: Long = 0L,
    val lastAlertedCandleMs: Long = 0L,
    val lastAlertSummary: String = "No alerts sent yet",
    val lastBgCheckMs: Long = 0L,
    val lastBgCheckSource: String = "",
    val lastBgError: String? = null,
) {
    val alignmentCandidates: AlignmentCandidates
        get() = AlignmentCandidates(
            timeframes = alignmentTimeframes,
            buyStates = alignmentBuyStates,
            sellStates = alignmentSellStates,
        )

    val isAnyBackgroundAlertEnabled: Boolean
        get() = unanimousAlertEnabled || backgroundEnabled

    val shouldUseFiveMinuteAlarm: Boolean
        get() = unanimousAlertEnabled || (backgroundEnabled && backgroundIntervalMinutes <= 5)
}

class MonitorPrefs(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences("macd_8state_prefs", Context.MODE_PRIVATE)

    private fun parseTimeframes(raw: String?): Set<Timeframe> {
        if (raw == null) return PlaybookRouter.DEFAULT_ALIGNMENT_TIMEFRAMES
        val parsed = raw.split(",")
            .mapNotNull { token -> runCatching { Timeframe.valueOf(token.trim()) }.getOrNull() }
            .toSet()
        return parsed.ifEmpty { PlaybookRouter.DEFAULT_ALIGNMENT_TIMEFRAMES }
    }

    private fun parseStates(raw: String?, defaultSet: Set<MacdState>): Set<MacdState> {
        if (raw == null) return defaultSet
        if (raw.isBlank()) return emptySet()
        return raw.split(",")
            .mapNotNull { token -> runCatching { MacdState.valueOf(token.trim()) }.getOrNull() }
            .toSet()
    }

    fun load(): MonitorConfig = MonitorConfig(
        symbol = prefs.getString("symbol", "BTCUSDT") ?: "BTCUSDT",
        positionSide = runCatching {
            PositionSide.valueOf(prefs.getString("position_side", PositionSide.FLAT.name) ?: PositionSide.FLAT.name)
        }.getOrDefault(PositionSide.FLAT),
        engineMode = runCatching {
            EngineMode.valueOf(prefs.getString("engine_mode", EngineMode.PLAYBOOK_5TF.name) ?: EngineMode.PLAYBOOK_5TF.name)
        }.getOrDefault(EngineMode.PLAYBOOK_5TF),
        invalidationHigh = prefs.getString("invalidation_high", null)?.toDoubleOrNull(),
        supportLow = prefs.getString("support_low", null)?.toDoubleOrNull(),
        shortTrendSettings = runCatching {
            ShortTrendSettings(
                enabled = prefs.getBoolean("short_trend_enabled", true),
                fastHours = prefs.getInt("short_trend_fast_hours", ShortTrendSettings.DEFAULT_FAST_HOURS),
                slowHours = prefs.getInt("short_trend_slow_hours", ShortTrendSettings.DEFAULT_SLOW_HOURS),
            )
        }.getOrDefault(ShortTrendSettings()),
        backgroundEnabled = prefs.getBoolean("bg_enabled", true),
        backgroundIntervalMinutes = prefs.getInt("bg_interval_min", 5).let {
            when {
                it >= 60 -> 60
                it >= 15 -> 15
                else -> 5
            }
        },
        unanimousAlertEnabled = prefs.getBoolean("unanimous_alert_enabled", true),
        unanimousIncludeForming = prefs.getBoolean("unanimous_include_forming", false),
        alignmentTimeframes = parseTimeframes(prefs.getString("align_timeframes", null)),
        alignmentBuyStates = parseStates(prefs.getString("align_buy_states", null), PlaybookRouter.BUY_STATES),
        alignmentSellStates = parseStates(prefs.getString("align_sell_states", null), PlaybookRouter.SELL_STATES),
        lastAlignedCount = prefs.getInt("last_aligned_count", 0),
        lastUnanimousAlignment = prefs.getString("last_unanimous_align", "NONE") ?: "NONE",
        lastChecked5mCloseMs = prefs.getLong("last_checked_5m_ms", 0L),
        lastUnanimousCandleMs = prefs.getLong("last_unanimous_candle_ms", 0L),
        lastFormingAlertMs = prefs.getLong("last_forming_alert_ms", 0L),
        lastAlertedCandleMs = prefs.getLong("last_alert_ms", 0L),
        lastAlertSummary = prefs.getString("last_alert_summary", "No alerts sent yet") ?: "No alerts sent yet",
        lastBgCheckMs = prefs.getLong("last_bg_check_ms", 0L),
        lastBgCheckSource = prefs.getString("last_bg_check_source", "") ?: "",
        lastBgError = prefs.getString("last_bg_error", null),
    )

    private fun populateEditor(config: MonitorConfig) = prefs.edit()
        .putString("symbol", config.symbol)
        .putString("position_side", config.positionSide.name)
        .putString("engine_mode", config.engineMode.name)
        .putString("invalidation_high", config.invalidationHigh?.toString())
        .putString("support_low", config.supportLow?.toString())
        .putBoolean("short_trend_enabled", config.shortTrendSettings.enabled)
        .putInt("short_trend_fast_hours", config.shortTrendSettings.fastHours)
        .putInt("short_trend_slow_hours", config.shortTrendSettings.slowHours)
        .putBoolean("bg_enabled", config.backgroundEnabled)
        .putInt("bg_interval_min", config.backgroundIntervalMinutes)
        .putBoolean("unanimous_alert_enabled", config.unanimousAlertEnabled)
        .putBoolean("unanimous_include_forming", config.unanimousIncludeForming)
        .putString(
            "align_timeframes",
            Timeframe.entries.filter { it in config.alignmentTimeframes }.joinToString(",") { it.name },
        )
        .putString(
            "align_buy_states",
            MacdState.entries.filter { it in config.alignmentBuyStates }.joinToString(",") { it.name },
        )
        .putString(
            "align_sell_states",
            MacdState.entries.filter { it in config.alignmentSellStates }.joinToString(",") { it.name },
        )
        .putString("last_unanimous_align", config.lastUnanimousAlignment)
        .putInt("last_aligned_count", config.lastAlignedCount)
        .putLong("last_checked_5m_ms", config.lastChecked5mCloseMs)
        .putLong("last_unanimous_candle_ms", config.lastUnanimousCandleMs)
        .putLong("last_forming_alert_ms", config.lastFormingAlertMs)
        .putLong("last_alert_ms", config.lastAlertedCandleMs)
        .putString("last_alert_summary", config.lastAlertSummary)
        .putLong("last_bg_check_ms", config.lastBgCheckMs)
        .putString("last_bg_check_source", config.lastBgCheckSource)
        .putString("last_bg_error", config.lastBgError)

    fun scheduledAlarmMs(): Long = prefs.getLong("scheduled_alarm_ms", 0L)

    fun recordScheduledAlarm(timeMs: Long) {
        prefs.edit().putLong("scheduled_alarm_ms", timeMs).apply()
    }

    fun save(config: MonitorConfig) {
        populateEditor(config).apply()
    }

    fun saveSync(config: MonitorConfig) {
        populateEditor(config).commit()
    }
}
