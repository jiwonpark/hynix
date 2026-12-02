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
import com.jiwon.macdmonitor.engine.MacdEngine
import com.jiwon.macdmonitor.engine.MacdState
import com.jiwon.macdmonitor.engine.PlaybookRouter
import com.jiwon.macdmonitor.engine.PositionSide
import com.jiwon.macdmonitor.engine.Timeframe
import com.jiwon.macdmonitor.engine.TurnHistoryRow
import com.jiwon.macdmonitor.monitor.SignalCheckWorker
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

enum class SortOrder { CYCLE, STRENGTH }

data class MacdUiState(
    val config: MonitorConfig = MonitorConfig(),
    val bundle: MarketBundle? = null,
    val closedDecision: ActionDecision? = null,
    val formingDecision: ActionDecision? = null,
    val historyRows: List<TurnHistoryRow> = emptyList(),
    val selectedState: MacdState = MacdState.S2,
    val sortOrder: SortOrder = SortOrder.CYCLE,
    val isLoading: Boolean = true,
    val errorMessage: String? = null,
    val lastFetchDurationMs: Long? = null,
)

class MacdViewModel(application: Application) : AndroidViewModel(application) {
    private val prefs = MonitorPrefs(application)
    private val repo = BinanceRepository()

    private val _uiState = MutableStateFlow(MacdUiState(config = prefs.load()))
    val uiState: StateFlow<MacdUiState> = _uiState.asStateFlow()

    init {
        refresh()
        viewModelScope.launch {
            while (isActive) {
                delay(15_000L)
                refresh(silent = true)
            }
        }
    }

    fun refresh(silent: Boolean = false) {
        viewModelScope.launch {
            if (!silent) {
                _uiState.update { it.copy(isLoading = true, errorMessage = null) }
            }
            val startMs = System.currentTimeMillis()
            val cfg = _uiState.value.config
            try {
                val bundle = repo.fetchAllTimeframes(cfg.symbol, limit = 250)
                val elapsed = System.currentTimeMillis() - startMs
                _uiState.update { cur ->
                    recomputeDecisions(
                        cur.copy(
                            bundle = bundle,
                            isLoading = false,
                            errorMessage = null,
                            lastFetchDurationMs = elapsed,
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

    fun setSymbol(symbol: String) {
        val clean = symbol.trim().uppercase()
        if (clean.isEmpty() || clean == _uiState.value.config.symbol) return
        val next = _uiState.value.config.copy(symbol = clean, lastAlertedCandleMs = 0L)
        prefs.save(next)
        _uiState.update { it.copy(config = next, bundle = null, isLoading = true, errorMessage = null) }
        refresh()
    }

    fun setPositionSide(side: PositionSide) {
        val next = _uiState.value.config.copy(positionSide = side)
        prefs.save(next)
        _uiState.update { recomputeDecisions(it.copy(config = next)) }
    }

    fun setEngineMode(mode: EngineMode) {
        val next = _uiState.value.config.copy(engineMode = mode)
        prefs.save(next)
        _uiState.update { recomputeDecisions(it.copy(config = next)) }
    }

    fun setPriceLevels(invalidationHigh: Double?, supportLow: Double?) {
        val next = _uiState.value.config.copy(
            invalidationHigh = invalidationHigh,
            supportLow = supportLow,
        )
        prefs.save(next)
        _uiState.update { recomputeDecisions(it.copy(config = next)) }
    }

    fun setBackgroundMonitor(enabled: Boolean) {
        val next = _uiState.value.config.copy(backgroundEnabled = enabled)
        prefs.save(next)
        _uiState.update { it.copy(config = next) }
        val app = getApplication<Application>()
        if (enabled) {
            SignalCheckWorker.schedule(app, next.backgroundIntervalMinutes)
        } else {
            SignalCheckWorker.cancel(app)
        }
    }

    fun setBackgroundInterval(minutes: Int) {
        val bounded = if (minutes >= 60) 60 else 15
        val next = _uiState.value.config.copy(backgroundIntervalMinutes = bounded)
        prefs.save(next)
        _uiState.update { it.copy(config = next) }
        if (next.backgroundEnabled) {
            SignalCheckWorker.schedule(getApplication(), bounded)
        }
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
        val next = st.config.copy(lastAlertSummary = "Test alert sent for ${st.config.symbol} ($px)")
        prefs.save(next)
        _uiState.update { it.copy(config = next) }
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
        val history = MacdEngine.buildCausal5mHistory(bundle.seriesByTf, cfg.engineMode, maxRows = 24)
        return state.copy(
            closedDecision = closedDecision,
            formingDecision = formingDecision,
            historyRows = history,
        )
    }
}
