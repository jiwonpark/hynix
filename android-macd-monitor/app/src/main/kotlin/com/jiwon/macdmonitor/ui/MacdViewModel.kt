package com.jiwon.macdmonitor.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.jiwon.macdmonitor.data.BinanceRepository
import com.jiwon.macdmonitor.data.MarketBundle
import com.jiwon.macdmonitor.data.MonitorConfig
import com.jiwon.macdmonitor.data.MonitorPrefs
import com.jiwon.macdmonitor.engine.ActionDecision
import com.jiwon.macdmonitor.engine.AlignmentStatus
import com.jiwon.macdmonitor.engine.EmaTrendGateConfig
import com.jiwon.macdmonitor.engine.EmaTrendSnapshot
import com.jiwon.macdmonitor.engine.EngineMode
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
    val closedAlignment: AlignmentStatus? = null,
    val formingAlignment: AlignmentStatus? = null,
    val closedEmaTrend: EmaTrendSnapshot? = null,
    val formingEmaTrend: EmaTrendSnapshot? = null,
    val historyRows: List<TurnHistoryRow> = emptyList(),
    val selectedState: MacdState = MacdState.S2,
    val sortOrder: SortOrder = SortOrder.CYCLE,
    val isLoading: Boolean = true,
    val isRunningManualBgCheck: Boolean = false,
    val errorMessage: String? = null,
    val lastFetchDurationMs: Long? = null,
    val notificationsAllowed: Boolean = true,
    val batteryUnrestricted: Boolean = false,
    val exactAlarmsAllowed: Boolean = false,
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
            exactAlarmsAllowed = SignalCheckWorker.canScheduleExactChecks(application),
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
            prefs.scheduledAlarmMs().takeIf { it > 0L }
        } else {
            null
        }
        _uiState.update {
            recomputeDecisions(
                it.copy(
                    config = freshCfg,
                    notificationsAllowed = allowed,
                    batteryUnrestricted = unrestricted,
                    exactAlarmsAllowed = SignalCheckWorker.canScheduleExactChecks(app),
                    nextAlarmMs = nextAlarm,
                ),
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
                val bundle = repo.fetchAllTimeframes(cfg.symbol, limit = 250, h4Limit = cfg.requiredH4Limit)
                val elapsed = System.currentTimeMillis() - startMs
                val updatedCfg = SignalCheckWorker.evaluateAndNotifyUnanimous(
                    context = app,
                    prefs = prefs,
                    bundle = bundle,
                )
                val allowed = SignalCheckWorker.canPostNotifications(app)
                val unrestricted = SignalCheckWorker.isBatteryUnrestricted(app)
                val nextAlarm = if (updatedCfg.isAnyBackgroundAlertEnabled && updatedCfg.shouldUseFiveMinuteAlarm) {
                    prefs.scheduledAlarmMs().takeIf { it > 0L }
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
                            exactAlarmsAllowed = SignalCheckWorker.canScheduleExactChecks(app),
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
            lastAlignedCount = 0,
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
            lastAlignedCount = if (enabled) 0 else current.lastAlignedCount,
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
        _uiState.update { recomputeDecisions(it.copy(config = next)) }
        if (enabled) {
            refresh(silent = true)
        }
    }

    fun setMinimumAlignmentSpan(tf: Timeframe) {
        val current = prefs.load()
        if (tf == current.minimumAlignmentSpan) return
        prefs.saveMinimumAlignmentSpan(tf)
        val next = prefs.load()
        _uiState.update { recomputeDecisions(it.copy(config = next)) }
    }

    private fun applyAlignmentCandidates(transform: (MonitorConfig) -> MonitorConfig) {
        val current = prefs.load()
        val changed = transform(current)
        if (changed == current) return
        val updated = changed.copy(
            lastUnanimousAlignment = UnanimousAlignment.NONE.name,
            lastAlignedCount = 0,
            lastChecked5mCloseMs = 0L,
            lastUnanimousCandleMs = 0L,
            lastFormingAlertMs = 0L,
        )
        prefs.save(updated)
        val app = getApplication<Application>()
        SignalCheckWorker.syncSchedules(app, updated)
        val existingBundle = _uiState.value.bundle
        val finalCfg = if (existingBundle != null) {
            SignalCheckWorker.evaluateAndNotifyUnanimous(
                context = app,
                prefs = prefs,
                bundle = existingBundle,
            )
        } else {
            updated
        }
        _uiState.update { recomputeDecisions(it.copy(config = finalCfg)) }
    }

    fun toggleAlignmentTimeframe(tf: Timeframe) {
        applyAlignmentCandidates { cur ->
            if (tf in cur.requiredAlignmentSpans) return@applyAlignmentCandidates cur
            val nextSet = cur.alignmentTimeframes.toMutableSet()
            if (tf in nextSet) {
                nextSet.remove(tf)
            } else {
                nextSet.add(tf)
            }
            cur.copy(alignmentTimeframes = nextSet)
        }
    }

    fun toggleAlignmentBuyState(state: MacdState) {
        applyAlignmentCandidates { cur ->
            val nextBuy = cur.alignmentBuyStates.toMutableSet()
            val nextSell = cur.alignmentSellStates.toMutableSet()
            if (state in nextBuy) {
                nextBuy.remove(state)
            } else {
                nextBuy.add(state)
                // Keep BUY & SELL candidate sets mutually exclusive
                nextSell.remove(state)
            }
            cur.copy(alignmentBuyStates = nextBuy, alignmentSellStates = nextSell)
        }
    }

    fun toggleAlignmentSellState(state: MacdState) {
        applyAlignmentCandidates { cur ->
            val nextBuy = cur.alignmentBuyStates.toMutableSet()
            val nextSell = cur.alignmentSellStates.toMutableSet()
            if (state in nextSell) {
                nextSell.remove(state)
            } else {
                nextSell.add(state)
                // Keep BUY & SELL candidate sets mutually exclusive
                nextBuy.remove(state)
            }
            cur.copy(alignmentBuyStates = nextBuy, alignmentSellStates = nextSell)
        }
    }

    fun setEmaTrendGateEnabled(enabled: Boolean) {
        applyAlignmentCandidates { cur ->
            cur.copy(emaTrendGateEnabled = enabled)
        }
        val cur = prefs.load()
        val existingH4 = _uiState.value.bundle?.h4Candles?.size ?: 0
        if (enabled && existingH4 < cur.requiredH4Limit) {
            refresh(silent = true)
        }
    }

    fun setEmaTrendPeriods(fastPeriod: Int, slowPeriod: Int) {
        val sanitized = EmaTrendGateConfig(
            enabled = true,
            fastPeriod = fastPeriod,
            slowPeriod = slowPeriod,
        )
        applyAlignmentCandidates { cur ->
            cur.copy(
                emaTrendFastPeriod = sanitized.sanitizedFast,
                emaTrendSlowPeriod = sanitized.sanitizedSlow,
            )
        }
        val cur = prefs.load()
        val existingH4 = _uiState.value.bundle?.h4Candles?.size ?: 0
        if (existingH4 < cur.requiredH4Limit) {
            refresh(silent = true)
        }
    }

    fun resetAlignmentCandidates() {
        setMinimumAlignmentSpan(Timeframe.M5)
        applyAlignmentCandidates { cur ->
            cur.copy(
                alignmentTimeframes = PlaybookRouter.DEFAULT_ALIGNMENT_TIMEFRAMES,
                alignmentBuyStates = PlaybookRouter.BUY_STATES,
                alignmentSellStates = PlaybookRouter.SELL_STATES,
                emaTrendGateEnabled = false,
                emaTrendFastPeriod = EmaTrendGateConfig.DEFAULT_FAST_PERIOD,
                emaTrendSlowPeriod = EmaTrendGateConfig.DEFAULT_SLOW_PERIOD,
            )
        }
    }

    private var buyToneTestCount = 0
    private var sellToneTestCount = 0

    fun sendTestAlignmentRingtone(isBuy: Boolean) {
        val app = getApplication<Application>()
        val st = _uiState.value
        val cfg = st.config
        val px = st.bundle?.livePrice ?: 60000.0
        val candidates = cfg.alignmentCandidates
        val selected = candidates.orderedTimeframes.reversed()
        val minimum = cfg.requiredAlignmentSpans.size
        val tierCount = selected.size - minimum + 1
        val count = if (isBuy) {
            val tier = buyToneTestCount % tierCount
            buyToneTestCount = (tier + 1) % tierCount
            minimum + tier
        } else {
            val tier = sellToneTestCount % tierCount
            sellToneTestCount = (tier + 1) % tierCount
            minimum + tier
        }
        val orderedTfs = selected.take(count)
        val samplePool = if (isBuy) {
            MacdState.entries.filter { it in candidates.buyStates }.ifEmpty { listOf(MacdState.S2, MacdState.S3, MacdState.S6) }
        } else {
            MacdState.entries.filter { it in candidates.sellStates }.ifEmpty { listOf(MacdState.S5, MacdState.S7, MacdState.S8) }
        }
        val samplePairs = orderedTfs.mapIndexed { idx, tf -> tf to samplePool[idx % samplePool.size] }
        val sampleStatus = AlignmentStatus(
            alignment = if (isBuy) UnanimousAlignment.ALL_BUY else UnanimousAlignment.ALL_SELL,
            buyCount = if (isBuy) samplePairs.size else 0,
            sellCount = if (isBuy) 0 else samplePairs.size,
            totalCount = samplePairs.size,
            statesByTf = samplePairs,
            buyStates = candidates.buyStates.ifEmpty { PlaybookRouter.BUY_STATES },
            sellStates = candidates.sellStates.ifEmpty { PlaybookRouter.SELL_STATES },
        )
        SignalCheckWorker.postUnanimousAlert(
            context = app,
            symbol = cfg.symbol,
            candleClosePrice = px,
            livePrice = px,
            status = sampleStatus,
            isTest = true,
        )
        val label = if (isBuy) "${sampleStatus.alignmentHeadline} ringtone" else "${sampleStatus.alignmentHeadline} ringtone"
        val next = prefs.load().copy(lastAlertSummary = "Test $label played for ${cfg.symbol}")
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
        val closedBoundaryMs = m5c.candle.closeTimeMs + 1L
        val (closedEma, formingEma) = MacdEngine.evaluateEmaTrend(
            candles = bundle.h4Candles,
            emaGate = cfg.emaTrendGate,
            closedBoundaryMs = closedBoundaryMs,
        )
        val closedStatesMap = bundle.snapshots.mapValues { (_, snap) -> snap.closed.state }
        val formingStatesMap = bundle.snapshots.mapValues { (_, snap) -> snap.forming.state }
        val closedAlignment = PlaybookRouter.evaluateAlignment(
            statesByTf = closedStatesMap,
            candidates = cfg.alignmentCandidates,
            emaGate = cfg.emaTrendGate,
            emaTrend = closedEma,
        )
        val formingAlignment = PlaybookRouter.evaluateAlignment(
            statesByTf = formingStatesMap,
            candidates = cfg.alignmentCandidates,
            emaGate = cfg.emaTrendGate,
            emaTrend = closedEma ?: formingEma,
        )
        val history = MacdEngine.buildCausal5mHistory(
            seriesByTf = bundle.seriesByTf,
            engineMode = cfg.engineMode,
            maxRows = 24,
            h4Candles = bundle.h4Candles,
            emaGate = cfg.emaTrendGate,
        )
        return state.copy(
            closedDecision = closedDecision,
            formingDecision = formingDecision,
            closedAlignment = closedAlignment,
            formingAlignment = formingAlignment,
            closedEmaTrend = closedEma,
            formingEmaTrend = formingEma,
            historyRows = history,
        )
    }
}
