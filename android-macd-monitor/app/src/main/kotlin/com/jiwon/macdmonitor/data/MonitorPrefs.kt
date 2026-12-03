package com.jiwon.macdmonitor.data

import android.content.Context
import com.jiwon.macdmonitor.engine.EngineMode
import com.jiwon.macdmonitor.engine.PositionSide

data class MonitorConfig(
    val symbol: String = "BTCUSDT",
    val positionSide: PositionSide = PositionSide.FLAT,
    val engineMode: EngineMode = EngineMode.PLAYBOOK_5TF,
    val invalidationHigh: Double? = null,
    val supportLow: Double? = null,
    val backgroundEnabled: Boolean = true,
    val backgroundIntervalMinutes: Int = 5,
    val unanimousAlertEnabled: Boolean = true,
    val unanimousIncludeForming: Boolean = false,
    val lastUnanimousAlignment: String = "NONE",
    val lastChecked5mCloseMs: Long = 0L,
    val lastUnanimousCandleMs: Long = 0L,
    val lastFormingAlertMs: Long = 0L,
    val lastAlertedCandleMs: Long = 0L,
    val lastAlertSummary: String = "No alerts sent yet",
    val lastBgCheckMs: Long = 0L,
    val lastBgCheckSource: String = "",
    val lastBgError: String? = null,
) {
    val isAnyBackgroundAlertEnabled: Boolean
        get() = unanimousAlertEnabled || backgroundEnabled

    val shouldUseFiveMinuteAlarm: Boolean
        get() = unanimousAlertEnabled || (backgroundEnabled && backgroundIntervalMinutes <= 5)
}

class MonitorPrefs(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences("macd_8state_prefs", Context.MODE_PRIVATE)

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
        .putBoolean("bg_enabled", config.backgroundEnabled)
        .putInt("bg_interval_min", config.backgroundIntervalMinutes)
        .putBoolean("unanimous_alert_enabled", config.unanimousAlertEnabled)
        .putBoolean("unanimous_include_forming", config.unanimousIncludeForming)
        .putString("last_unanimous_align", config.lastUnanimousAlignment)
        .putLong("last_checked_5m_ms", config.lastChecked5mCloseMs)
        .putLong("last_unanimous_candle_ms", config.lastUnanimousCandleMs)
        .putLong("last_forming_alert_ms", config.lastFormingAlertMs)
        .putLong("last_alert_ms", config.lastAlertedCandleMs)
        .putString("last_alert_summary", config.lastAlertSummary)
        .putLong("last_bg_check_ms", config.lastBgCheckMs)
        .putString("last_bg_check_source", config.lastBgCheckSource)
        .putString("last_bg_error", config.lastBgError)

    fun save(config: MonitorConfig) {
        populateEditor(config).apply()
    }

    fun saveSync(config: MonitorConfig) {
        populateEditor(config).commit()
    }
}
