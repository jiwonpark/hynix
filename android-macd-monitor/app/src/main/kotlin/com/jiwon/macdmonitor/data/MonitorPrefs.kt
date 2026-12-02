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
    val backgroundEnabled: Boolean = false,
    val backgroundIntervalMinutes: Int = 15,
    val unanimousAlertEnabled: Boolean = true,
    val lastUnanimousAlignment: String = "NONE",
    val lastAlertedCandleMs: Long = 0L,
    val lastAlertSummary: String = "No alerts sent yet",
)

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
        backgroundEnabled = prefs.getBoolean("bg_enabled", false),
        backgroundIntervalMinutes = prefs.getInt("bg_interval_min", 15).let { if (it >= 60) 60 else 15 },
        unanimousAlertEnabled = prefs.getBoolean("unanimous_alert_enabled", true),
        lastUnanimousAlignment = prefs.getString("last_unanimous_align", "NONE") ?: "NONE",
        lastAlertedCandleMs = prefs.getLong("last_alert_ms", 0L),
        lastAlertSummary = prefs.getString("last_alert_summary", "No alerts sent yet") ?: "No alerts sent yet",
    )

    fun save(config: MonitorConfig) {
        prefs.edit()
            .putString("symbol", config.symbol)
            .putString("position_side", config.positionSide.name)
            .putString("engine_mode", config.engineMode.name)
            .putString("invalidation_high", config.invalidationHigh?.toString())
            .putString("support_low", config.supportLow?.toString())
            .putBoolean("bg_enabled", config.backgroundEnabled)
            .putInt("bg_interval_min", config.backgroundIntervalMinutes)
            .putBoolean("unanimous_alert_enabled", config.unanimousAlertEnabled)
            .putString("last_unanimous_align", config.lastUnanimousAlignment)
            .putLong("last_alert_ms", config.lastAlertedCandleMs)
            .putString("last_alert_summary", config.lastAlertSummary)
            .apply()
    }
}
