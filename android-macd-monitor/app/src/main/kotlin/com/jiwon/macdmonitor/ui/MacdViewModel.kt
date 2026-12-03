package com.jiwon.macdmonitor.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.jiwon.macdmonitor.data.BinanceRepository
import com.jiwon.macdmonitor.data.MarketBundle
import com.jiwon.macdmonitor.data.MonitorConfig
import com.jiwon.macdmonitor.data.MonitorPrefs
import com.jiwon.macdmonitor.engine.ActionDecision
import com.jiwon.macdmonitor.engine.EngineMode
import com.jiwon.macdmonitor.engine.FourTfAlignmentStatus
import com.jiwon.macdmonitor.engine.MacdEngine
import com.jiwon.macdmonitor.engine.MacdState
import com.jiwon.macdmonitor.engine.PlaybookRouter
import com.jiwon.macdmonitor.engine.PositionSide
import com.jiwon.macdmonitor.engine.Timeframe
import com.jiwon.macdmonitor.engine.TurnHistoryRow
import com.jiwon.macdmonitor.engine.UnanimousAlignment
import com.jiwon.macdmonitor.monitor.SignalCheckWorker
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

enum class SortOrder { CYCLE, STRENGTH }

data class MacdUiState(
    val config: MonitorConfig = MonitorConfig(),
    val bundle: MarketBundle? = null,
    val closedDecision: ActionDecision? = null,
    val formingDecision: ActionDecision? = null,
    val closedAlignment: FourTfAlignmentStatus? = null,
    val formingAlignment: FourTfAlignmentStatus? = null,
    val historyRows: List<TurnHistoryRow> = emptyList(),
    val selectedState: MacdState = MacdState.S2,
    val sortOrder: SortOrder = SortOrder.CYCLE,
    val isLoading: Boolean = true,
    val isRunningManualBgCheck: Boolean = false,
    val errorMessage: String? = null,
    val lastFetchDurationMs: Long? = null,
    val notificationsAllowed: Boolean = true,
    val batteryUnrestricted: Boolean = false,
    val nextAlarmMs: Long? = null,
)

class MacdViewModel(application: Application) : AndroidViewModel(application) {
    private val prefs = MonitorPrefs(application)
    private val repo = BinanceRepository()

    private val _uiState = MutableStateFlow(
        MacdUiState(
            config = prefs.load(),
            notificationsAllowed = SignalCheckWorker.canPostNotifications(application),
            batteryUnrestricted = SignalCheckWorker.isBatteryUnrestricted(application),
        ),
    )
    val uiState: StateFlow<MacdUiState> = _uiState.asStateFlow()

    init {
        val cfg = _uiState.value.config
        SignalCheckWorker.syncSchedules(application, cfg)
        refreshDeviceHealth()
        refresh()
        viewModelScope.launch {
            while (isActive) {
                delay(15_000L)
                refresh(silent = true)
            }
        }
    }

    fun refreshDeviceHealth() {
        val app = getApplication<Application>()
        val freshCfg = prefs.load()
        val allowed = SignalCheckWorker.canPostNotifications(app)
        val unrestricted = SignalCheckWorker.isBatteryUnrestricted(app)
        val nextAlarm = if (freshCfg.isAnyBackgroundAlertEnabled && freshCfg.shouldUseFiveMinuteAlarm) {
            SignalCheckWorker.nextFiveMinuteTriggerMs()
        } else {
            null
        }
        _uiState.update {
            it.copy(
                config = freshCfg,
                notificationsAllowed = allowed,
                batteryUnrestricted = unrestricted,
                nextAlarmMs = nextAlarm,
            )
        }
    }

    fun onNotificationPermissionUpdated() {
        val app = getApplication<Application>()
        val cfg = prefs.load()
        SignalCheckWorker.syncSchedules(app, cfg)
        refreshDeviceHealth()
        if (SignalCheckWorker.canPostNotifications(app)) {
            refresh(silent = true)
        }
    }

    fun refresh(silent: Boolean = false) {
        viewModelScope.launch {
            if (!silent) {
                _uiState.update { it.copy(isLoading = true, errorMessage = null) }
            }
            val startMs = System.currentTimeMillis()
            val app = getApplication<Application>()
            val cfg = prefs.load()
            try {
                val bundle = repo.fetchAllTimeframes(cfg.symbol, limit = 250)
                val elapsed = System.currentTimeMillis() - startMs
                val updatedCfg = SignalCheckWorker.evaluateAndNotifyUnanimous(
                    context = app,
                    prefs = prefs,
                    bundle = bundle,
                )
                val allowed = SignalCheckWorker.canPostNotifications(app)
                val unrestricted = SignalCheckWorker.isBatteryUnrestricted(app)
                val nextAlarm = if (updatedCfg.isAnyBackgroundAlertEnabled && updatedCfg.shouldUseFiveMinuteAlarm) {
                    SignalCheckWorker.nextFiveMinuteTriggerMs()
                } else {
                    null
                }
                _uiState.update { cur ->
                    recomputeDecisions(
                        cur.copy(
                            config = updatedCfg,
                            bundle = bundle,
                            isLoading = false,
                            errorMessage = null,
                            lastFetchDurationMs = elapsed,
                            notificationsAllowed = allowed,
                            batteryUnrestricted = unrestricted,
                            nextAlarmMs = nextAlarm,
                        ),
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        isLoading = false,
                        errorMessage = e.message ?: "Network error fetching market data",
                    )
                }
            }
        }
    }

    fun runManualBackgroundCheck() {
        viewModelScope.launch {
            _uiState.update { it.copy(isRunningManualBgCheck = true) }
            val app = getApplication<Application>()
            withContext(Dispatchers.IO) {
                SignalCheckWorker.runBackgroundCheck(app, source = "manual-check")
            }
            refreshDeviceHealth()
            _uiState.update { it.copy(isRunningManualBgCheck = false) }
        }
    }

    fun setSymbol(symbol: String) {
        val clean = symbol.trim().uppercase()
        val current = prefs.load()
        if (clean.isEmpty() || clean == current.symbol) return
        val next = current.copy(
            symbol = clean,
            lastAlertedCandleMs = 0L,
            lastUnanimousAlignment = UnanimousAlignment.NONE.name,
            lastChecked5mCloseMs = 0L,
            lastUnanimousCandleMs = 0L,
            lastFormingAlertMs = 0L,
        )
        prefs.save(next)
        SignalCheckWorker.syncSchedules(getApplication(), next)
        _uiState.update { it.copy(config = next, bundle = null, isLoading = true, errorMessage = null) }
        refresh()
    }

    fun setPositionSide(side: PositionSide) {
        val next = prefs.load().copy(positionSide = side)
        prefs.save(next)
        _uiState.update { recomputeDecisions(it.copy(config = next)) }
    }

    fun setEngineMode(mode: EngineMode) {
        val next = prefs.load().copy(engineMode = mode)
        prefs.save(next)
        _uiState.update { recomputeDecisions(it.copy(config = next)) }
    }

    fun setPriceLevels(invalidationHigh: Double?, supportLow: Double?) {
        val next = prefs.load().copy(
            invalidationHigh = invalidationHigh,
            supportLow = supportLow,
        )
        prefs.save(next)
        _uiState.update { recomputeDecisions(it.copy(config = next)) }
    }

    fun setUnanimousAlertEnabled(enabled: Boolean) {
        val current = prefs.load()
        val next = current.copy(
            unanimousAlertEnabled = enabled,
            lastUnanimousAlignment = if (enabled) UnanimousAlignment.NONE.name else current.lastUnanimousAlignment,
            lastChecked5mCloseMs = if (enabled) 0L else current.lastChecked5mCloseMs,
            lastUnanimousCandleMs = if (enabled) 0L else current.lastUnanimousCandleMs,
        )
        prefs.save(next)
        SignalCheckWorker.syncSchedules(getApplication(), next)
        refreshDeviceHealth()
        if (enabled) {
            refresh(silent = true)
        }
    }

    fun setUnanimousIncludeForming(enabled: Boolean) {
        val current = prefs.load()
        val next = current.copy(
            unanimousIncludeForming = enabled,
            lastFormingAlertMs = if (enabled) 0L else current.lastFormingAlertMs,
        )
        prefs.save(next)
        _uiState.update { it.copy(config = next) }
        if (enabled) {
            refresh(silent = true)
        }
    }

    fun sendTestAlignmentRingtone(isBuy: Boolean) {
        val app = getApplication<Application>()
        val st = _uiState.value
        val px = st.bundle?.livePrice ?: 60000.0
        val sampleStatus = if (isBuy) {
            FourTfAlignmentStatus(
                alignment = UnanimousAlignment.ALL_BUY,
                buyCount = 4,
                sellCount = 0,
                h4 = MacdState.S2,
                h1 = MacdState.S6,
                m15 = MacdState.S2,
                m5 = MacdState.S3,
            )
        } else {
            FourTfAlignmentStatus(
                alignment = UnanimousAlignment.ALL_SELL,
                buyCount = 0,
                sellCount = 4,
                h4 = MacdState.S8,
                h1 = MacdState.S5,
                m15 = MacdState.S7,
                m5 = MacdState.S7,
            )
        }
        SignalCheckWorker.postUnanimousAlert(
            context = app,
            symbol = st.config.symbol,
            livePrice = px,
            status = sampleStatus,
            isTest = true,
        )
        val label = if (isBuy) "ALL-4 BUY ringtone" else "ALL-4 SELL ringtone"
        val next = prefs.load().copy(lastAlertSummary = "Test $label played for ${st.config.symbol}")
        prefs.save(next)
        refreshDeviceHealth()
    }

    fun setBackgroundMonitor(enabled: Boolean) {
        val next = prefs.load().copy(backgroundEnabled = enabled)
        prefs.save(next)
        SignalCheckWorker.syncSchedules(getApplication(), next)
        refreshDeviceHealth()
    }

    fun setBackgroundInterval(minutes: Int) {
        val bounded = when {
            minutes >= 60 -> 60
            minutes >= 15 -> 15
            else -> 5
        }
        val next = prefs.load().copy(backgroundIntervalMinutes = bounded)
        prefs.save(next)
        SignalCheckWorker.syncSchedules(getApplication(), next)
        refreshDeviceHealth()
    }

    fun sendTestNotification() {
        val app = getApplication<Application>()
        val st = _uiState.value
        val px = st.bundle?.livePrice?.let { PlaybookRouter.formatPrice(it) } ?: "Live"
        val headline = st.closedDecision?.headline ?: "MACD 8-State Monitor Ready"
        SignalCheckWorker.postSignalAlert(
            context = app,
            title = "Test Alert · ${st.config.symbol} ($px)",
            body = "$headline · ${st.config.engineMode.label}",
        )
        val next = prefs.load().copy(lastAlertSummary = "Test alert sent for ${st.config.symbol} ($px)")
        prefs.save(next)
        refreshDeviceHealth()
    }

    fun selectState(state: MacdState) {
        _uiState.update { it.copy(selectedState = state) }
    }

    fun setSortOrder(order: SortOrder) {
        _uiState.update { it.copy(sortOrder = order) }
    }

    private fun recomputeDecisions(state: MacdUiState): MacdUiState {
        val bundle = state.bundle ?: return state
        val cfg = state.config
        val d1c = bundle.snapshots.getValue(Timeframe.D1).closed
        val h4c = bundle.snapshots.getValue(Timeframe.H4).closed
        val h1c = bundle.snapshots.getValue(Timeframe.H1).closed
        val m15c = bundle.snapshots.getValue(Timeframe.M15).closed
        val m5c = bundle.snapshots.getValue(Timeframe.M5).closed

        val d1f = bundle.snapshots.getValue(Timeframe.D1).forming
        val h4f = bundle.snapshots.getValue(Timeframe.H4).forming
        val h1f = bundle.snapshots.getValue(Timeframe.H1).forming
        val m15f = bundle.snapshots.getValue(Timeframe.M15).forming
        val m5f = bundle.snapshots.getValue(Timeframe.M5).forming

        val closedDecision = PlaybookRouter.evaluatePositionAction(
            d1 = d1c, h4 = h4c, h1 = h1c, m15 = m15c, m5 = m5c,
            side = cfg.positionSide,
            livePrice = bundle.livePrice,
            engineMode = cfg.engineMode,
            invalidationHigh = cfg.invalidationHigh,
            supportLow = cfg.supportLow,
        )
        val formingDecision = PlaybookRouter.evaluatePositionAction(
            d1 = d1f, h4 = h4f, h1 = h1f, m15 = m15f, m5 = m5f,
            side = cfg.positionSide,
            livePrice = bundle.livePrice,
            engineMode = cfg.engineMode,
            invalidationHigh = cfg.invalidationHigh,
            supportLow = cfg.supportLow,
        )
        val closedAlignment = PlaybookRouter.evaluateFourTfAlignment(
            h4 = h4c.state,
            h1 = h1c.state,
            m15 = m15c.state,
            m5 = m5c.state,
        )
        val formingAlignment = PlaybookRouter.evaluateFourTfAlignment(
            h4 = h4f.state,
            h1 = h1f.state,
            m15 = m15f.state,
            m5 = m5f.state,
        )
        val history = MacdEngine.buildCausal5mHistory(bundle.seriesByTf, cfg.engineMode, maxRows = 24)
        return state.copy(
            closedDecision = closedDecision,
            formingDecision = formingDecision,
            closedAlignment = closedAlignment,
            formingAlignment = formingAlignment,
            historyRows = history,
        )
    }
}
