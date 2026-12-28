package com.jiwon.macdmonitor.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.jiwon.macdmonitor.engine.ActionDecision
import com.jiwon.macdmonitor.engine.AlignmentStatus
import com.jiwon.macdmonitor.engine.EmaTrendGateConfig
import com.jiwon.macdmonitor.engine.EmaTrendSnapshot
import com.jiwon.macdmonitor.engine.EngineMode
import com.jiwon.macdmonitor.engine.MacdState
import com.jiwon.macdmonitor.engine.MacdEngine
import com.jiwon.macdmonitor.engine.MacroEmaBias
import com.jiwon.macdmonitor.engine.PlaybookRouter
import com.jiwon.macdmonitor.engine.PositionSide
import com.jiwon.macdmonitor.engine.MacroRegime
import com.jiwon.macdmonitor.engine.Timeframe
import com.jiwon.macdmonitor.engine.TimeframeSnapshot
import com.jiwon.macdmonitor.engine.TradeAction
import com.jiwon.macdmonitor.engine.UnanimousAlignment
import com.jiwon.macdmonitor.ui.MacdUiState
import com.jiwon.macdmonitor.ui.SortOrder
import com.jiwon.macdmonitor.ui.components.HtmlAccentCard
import com.jiwon.macdmonitor.ui.components.HtmlButton
import com.jiwon.macdmonitor.ui.components.HtmlDetailsDrawer
import com.jiwon.macdmonitor.ui.components.HtmlPill
import com.jiwon.macdmonitor.ui.components.HtmlSignChip
import com.jiwon.macdmonitor.ui.components.HtmlToggleGroup
import com.jiwon.macdmonitor.ui.components.WaveCanvas
import com.jiwon.macdmonitor.ui.theme.BearBright
import com.jiwon.macdmonitor.ui.theme.BearRed
import com.jiwon.macdmonitor.ui.theme.BullBright
import com.jiwon.macdmonitor.ui.theme.BullGreen
import com.jiwon.macdmonitor.ui.theme.HtmlSansFont
import com.jiwon.macdmonitor.ui.theme.TerminalAccent
import com.jiwon.macdmonitor.ui.theme.TerminalBg
import com.jiwon.macdmonitor.ui.theme.TerminalBorder
import com.jiwon.macdmonitor.ui.theme.TerminalCard
import com.jiwon.macdmonitor.ui.theme.TerminalMuted
import com.jiwon.macdmonitor.ui.theme.TerminalRowDivider
import com.jiwon.macdmonitor.ui.theme.TerminalSurface
import com.jiwon.macdmonitor.ui.theme.TerminalText
import com.jiwon.macdmonitor.ui.theme.WarnAmber
import com.jiwon.macdmonitor.ui.theme.WarnGold
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

@Composable
private fun ParabolicForecastPanel(uiState: MacdUiState) {
    val bundle = uiState.bundle
    val kst = DateTimeFormatter.ofPattern("MM-dd HH:mm 'KST'").withZone(ZoneId.of("Asia/Seoul"))
    fun stamp(ms: Long) = kst.format(Instant.ofEpochMilli(ms))
    fun value(x: Double) = String.format(java.util.Locale.US, "%.4f", x)
    Text("Next-candle estimate: x̂ = x + Δx + ½Δ²x. Uses completed candles only. " +
        "Forecasts are provisional; alerts and playbook decisions use their existing actual-candle basis.",
        color = TerminalMuted, fontSize = 12.sp)
    if (bundle == null) {
        Text("Waiting for market data", color = TerminalMuted)
        return
    }
    Text("${bundle.symbol} · ${bundle.sourceHost} · fetched ${stamp(bundle.fetchedAtMs)}" +
        if (uiState.errorMessage != null) " · CACHED: refresh failed" else "",
        color = TerminalMuted, fontSize = 11.sp)
    Timeframe.entries.forEach { tf ->
        // Use the repository's confirmed closed boundary: a fetch crossing a candle
        // boundary must not promote a partially fetched forming candle to completed.
        val boundary = bundle.snapshots[tf]?.closed?.candle?.closeTimeMs?.plus(1L)
        val forecast = boundary?.let {
            MacdEngine.predictParabolic(bundle.seriesByTf[tf].orEmpty(), it)
        }
        if (forecast == null) {
            Text("${tf.label}: insufficient completed history", color = TerminalMuted)
        } else {
            HtmlAccentCard(accentColor = Color(forecast.state.accentHex), backgroundColor = TerminalSurface, cornerRadius = 9.dp) {
                Text("${tf.label} · Predicted S${forecast.state.id} · ${forecast.state.title}",
                    color = Color(forecast.state.accentHex), fontWeight = FontWeight.Bold, fontSize = 13.sp)
                Text("S ${value(forecast.signal)} · H ${value(forecast.hist)}\n" +
                    "ΔS ${value(forecast.deltaSignal)} · ΔH ${value(forecast.deltaHist)}",
                    color = TerminalText, fontSize = 12.sp)
                Text("Source close ${stamp(forecast.sourceCloseTimeMs)}\nTarget close ${stamp(forecast.targetCloseTimeMs)}",
                    color = TerminalMuted, fontSize = 11.sp)
                if (System.currentTimeMillis() >= forecast.targetCloseTimeMs) {
                    Text("STALE forecast window · refresh for the next candle", color = WarnGold, fontSize = 11.sp)
                }
            }
        }
    }
}

private fun formatLocalTime(epochMs: Long): String =
    DateTimeFormatter.ofPattern("HH:mm:ss z")
        .withZone(ZoneId.systemDefault())
        .format(Instant.ofEpochMilli(epochMs))
private val PRESET_SYMBOLS = listOf("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT")

private enum class DashboardSubView(val label: String) {
    STATES("8 States"),
    PLAYBOOK("Long / Short Rules"),
}

@Composable
fun DashboardScreen(
    uiState: MacdUiState,
    onRefresh: () -> Unit,
    onSelectSymbol: (String) -> Unit,
    onSelectPosition: (PositionSide) -> Unit,
    onSelectEngine: (EngineMode) -> Unit,
    onSelectState: (MacdState) -> Unit,
    onSelectSort: (SortOrder) -> Unit,
    onEnableNotifications: () -> Unit,
) {
    var subView by remember { mutableStateOf(DashboardSubView.STATES) }
    var mathDrawerOpen by remember { mutableStateOf(false) }
    var playbookDrawerOpen by remember { mutableStateOf(false) }
    var predictionOpen by remember { mutableStateOf(false) }

    val orderedStates = when (uiState.sortOrder) {
        SortOrder.CYCLE -> MacdState.entries.sortedBy { it.id }
        SortOrder.STRENGTH -> MacdState.entries.sortedBy { it.bullRank }
    }
    val livePinsByState: Map<MacdState, List<Timeframe>> = uiState.bundle?.let { b ->
        Timeframe.entries.filter { it in b.snapshots }.groupBy { tf -> b.snapshots.getValue(tf).forming.state }
    } ?: emptyMap()

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(TerminalBg),
        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 8.dp),
    ) {
        item {
            // Single cohesive .card wrapper matching macd_8_states.html
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(TerminalCard)
                    .border(1.dp, TerminalBorder, RoundedCornerShape(14.dp))
                    .padding(12.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                // 1. HTML .header (title, live KST subtitle, segmented controls, refresh button)
                HtmlHeaderSection(
                    uiState = uiState,
                    subView = subView,
                    onSelectSubView = { subView = it },
                    onSelectSort = onSelectSort,
                    onSelectSymbol = onSelectSymbol,
                    onSelectPosition = onSelectPosition,
                    onSelectEngine = onSelectEngine,
                    onRefresh = onRefresh,
                )

                // 1b. Explicit notification permission banner (never drop alerts silently)
                if (!uiState.notificationsAllowed && uiState.config.isAnyBackgroundAlertEnabled) {
                    HtmlAccentCard(
                        accentColor = WarnAmber,
                        backgroundColor = WarnAmber.copy(alpha = 0.14f),
                        cornerRadius = 9.dp,
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = "Notifications are off. Allow them to hear alignment chimes.",
                                fontFamily = HtmlSansFont,
                                fontSize = 11.5.sp,
                                fontWeight = FontWeight.SemiBold,
                                color = WarnGold,
                                modifier = Modifier.weight(1f),
                            )
                            Spacer(Modifier.width(8.dp))
                            HtmlButton(
                                label = "Allow",
                                backgroundColor = WarnAmber,
                                textColor = TerminalCard,
                                onClick = onEnableNotifications,
                            )
                        }
                    }
                }

                // 2. Explicit fetch error banner (never mask failures as zeros)
                if (uiState.errorMessage != null) {
                    HtmlAccentCard(
                        accentColor = BearBright,
                        backgroundColor = BearRed.copy(alpha = 0.20f),
                        cornerRadius = 9.dp,
                    ) {
                        Text(
                            text = "Data fetch failed: ${uiState.errorMessage} · Tap ↻ Refresh to retry",
                            fontFamily = HtmlSansFont,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.SemiBold,
                            color = BearBright,
                        )
                    }
                }

                // Timeframe cards
                val snapshots = uiState.bundle?.snapshots
                if (snapshots == null) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(78.dp)
                            .clip(RoundedCornerShape(9.dp))
                            .background(TerminalSurface)
                            .border(1.dp, TerminalBorder, RoundedCornerShape(9.dp)),
                        contentAlignment = Alignment.Center,
                    ) {
                        if (uiState.isLoading) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(22.dp),
                                color = TerminalAccent,
                                strokeWidth = 2.dp,
                            )
                        } else {
                            Text(
                                text = "No market data loaded",
                                fontFamily = HtmlSansFont,
                                fontSize = 12.sp,
                                color = TerminalMuted,
                            )
                        }
                    }
                } else {
                    Column(verticalArrangement = Arrangement.spacedBy(7.dp)) {
                        Row(horizontalArrangement = Arrangement.spacedBy(7.dp), modifier = Modifier.fillMaxWidth()) {
                            val weekly = snapshots[Timeframe.W1]
                            if (weekly != null) {
                                HtmlTfCard(weekly, Modifier.weight(1f))
                            } else {
                                Text("1W · data unavailable", Modifier.weight(1f), color = TerminalMuted, fontSize = 12.sp)
                            }
                            HtmlTfCard(snapshots.getValue(Timeframe.D1), Modifier.weight(1f))
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(7.dp), modifier = Modifier.fillMaxWidth()) {
                            HtmlTfCard(snapshots.getValue(Timeframe.H4), Modifier.weight(1f))
                            HtmlTfCard(snapshots.getValue(Timeframe.H1), Modifier.weight(1f))
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(7.dp), modifier = Modifier.fillMaxWidth()) {
                            HtmlTfCard(snapshots.getValue(Timeframe.M15), Modifier.weight(1f))
                            HtmlTfCard(snapshots.getValue(Timeframe.M5), Modifier.weight(1f))
                        }
                    }
                }

                HtmlDetailsDrawer(
                    title = "Predict · Parabolic Taylor",
                    hint = "Next candle · 1W through 5m",
                    expanded = predictionOpen,
                    onToggle = { predictionOpen = !predictionOpen },
                ) {
                    ParabolicForecastPanel(uiState)
                }

                // 4. HTML .verdict bar (REGIME + action verdict + 4-TF alignment + 4H EMA gate + live price)
                HtmlVerdictBar(
                    symbol = uiState.config.symbol,
                    livePrice = uiState.bundle?.livePrice,
                    closedDecision = uiState.closedDecision,
                    formingDecision = uiState.formingDecision,
                    closedAlignment = uiState.closedAlignment,
                    formingAlignment = uiState.formingAlignment,
                    emaGate = uiState.config.emaTrendGate,
                    closedEmaTrend = uiState.closedEmaTrend,
                    isLoading = uiState.isLoading,
                )

                // 5. Main view: 8 States (Wave Canvas + Color-Coded Table + Footer) OR Long / Short Rules
                if (subView == DashboardSubView.STATES) {
                    WaveCanvas(
                        orderedStates = orderedStates,
                        selectedState = uiState.selectedState,
                        livePinsByState = livePinsByState,
                        onSelectState = onSelectState,
                    )

                    // Exact HTML <table> with thead + 8 color-coded rows with 4dp left stripe + selected cyan outline
                    HtmlEightStateTable(
                        orderedStates = orderedStates,
                        selectedState = uiState.selectedState,
                        livePinsByState = livePinsByState,
                        onSelectState = onSelectState,
                    )

                    // Exact HTML .footer bar
                    HtmlStateFooter(
                        state = uiState.selectedState,
                        livePins = livePinsByState[uiState.selectedState].orEmpty(),
                    )
                } else {
                    HtmlPlaybookContent()
                }

                // 6. Collapsible HTML <details class="guide"> drawers at bottom of card
                HtmlDetailsDrawer(
                    title = "Framework Explanation: Math of S, H, ΔS, ΔH & Practical Takeaways",
                    hint = "Tap to expand",
                    expanded = mathDrawerOpen,
                    onToggle = { mathDrawerOpen = !mathDrawerOpen },
                ) {
                    HtmlFrameworkMathContent()
                }

                if (subView == DashboardSubView.STATES) {
                    HtmlDetailsDrawer(
                        title = "Enter / Increase / Decrease / Exit Algorithm (Layer 0 + LONG & SHORT)",
                        hint = "Tap to expand",
                        expanded = playbookDrawerOpen,
                        onToggle = { playbookDrawerOpen = !playbookDrawerOpen },
                    ) {
                        HtmlPlaybookContent()
                    }
                }
            }
        }
    }
}

@Composable
private fun HtmlHeaderSection(
    uiState: MacdUiState,
    subView: DashboardSubView,
    onSelectSubView: (DashboardSubView) -> Unit,
    onSelectSort: (SortOrder) -> Unit,
    onSelectSymbol: (String) -> Unit,
    onSelectPosition: (PositionSide) -> Unit,
    onSelectEngine: (EngineMode) -> Unit,
    onRefresh: () -> Unit,
) {
    val bundle = uiState.bundle
    val timeStr = bundle?.let { formatLocalTime(it.fetchedAtMs) } ?: "--:--:--"
    val baseSym = uiState.config.symbol.removeSuffix("USDT")

    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        // Title + Refresh .btn
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.Top,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "$baseSym/USDT MACD(12, 26, 9)",
                    fontFamily = HtmlSansFont,
                    fontSize = 16.sp,
                    fontWeight = FontWeight.Bold,
                    color = TerminalText,
                )
                Spacer(Modifier.height(2.dp))
                Text(
                    text = "ΔS ≡ 0.25·H · Δ²S ≡ 0.25·ΔH · $timeStr" +
                        (uiState.lastFetchDurationMs?.let { " (${it}ms)" } ?: ""),
                    fontFamily = HtmlSansFont,
                    fontSize = 11.sp,
                    color = TerminalMuted,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            Spacer(Modifier.width(8.dp))
            HtmlButton(
                label = if (uiState.isLoading) "↻ ..." else "↻ Refresh",
                onClick = onRefresh,
            )
        }

        // Row 1 of HTML .controls: [8 States | Long / Short Rules] + [Cycle 1→8 | Bull → Bear]
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            HtmlToggleGroup(
                options = DashboardSubView.entries,
                selected = subView,
                labelOf = { it.label },
                onSelect = onSelectSubView,
            )
            if (subView == DashboardSubView.STATES) {
                HtmlToggleGroup(
                    options = SortOrder.entries,
                    selected = uiState.sortOrder,
                    labelOf = { if (it == SortOrder.CYCLE) "Cycle 1→8" else "Bull → Bear" },
                    onSelect = onSelectSort,
                )
            }
        }

        // Row 2 of compact HTML .toggle controls: Symbol + Position + Engine
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            HtmlToggleGroup(
                options = PRESET_SYMBOLS,
                selected = uiState.config.symbol,
                labelOf = { it.removeSuffix("USDT") },
                onSelect = onSelectSymbol,
            )
            HtmlToggleGroup(
                options = PositionSide.entries,
                selected = uiState.config.positionSide,
                labelOf = { it.label },
                onSelect = onSelectPosition,
                activeContainerColor = { side ->
                    when (side) {
                        PositionSide.LONG -> BullGreen
                        PositionSide.SHORT -> BearRed
                        PositionSide.FLAT -> TerminalAccent
                    }
                },
                activeContentColor = { side ->
                    if (side == PositionSide.FLAT) TerminalCard else Color.White
                },
            )
            HtmlToggleGroup(
                options = EngineMode.entries,
                selected = uiState.config.engineMode,
                labelOf = {
                    when (it) {
                        EngineMode.PLAYBOOK_5TF -> "5-TF"
                        EngineMode.SWING_1H_CROSS -> "1H Cross"
                        EngineMode.SWING_1H_PULLBACK -> "1H Pull"
                    }
                },
                onSelect = onSelectEngine,
            )
        }

        // .header bottom divider
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(1.dp)
                .background(TerminalBorder),
        )
    }
}

@Composable
private fun HtmlTfCard(
    snapshot: TimeframeSnapshot,
    modifier: Modifier = Modifier,
) {
    val forming = snapshot.forming
    val closed = snapshot.closed
    val st = forming.state
    val accent = Color(st.accentHex)

    HtmlAccentCard(
        accentColor = accent,
        backgroundColor = Color(st.tintHex),
        modifier = modifier,
        accentWidth = 4.dp,
        cornerRadius = 9.dp,
        contentPaddingHorizontal = 9.dp,
        contentPaddingVertical = 8.dp,
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "${snapshot.tf.label} ${snapshot.tf.role}",
                fontFamily = HtmlSansFont,
                fontSize = 12.5.sp,
                fontWeight = FontWeight.Bold,
                color = TerminalText,
                maxLines = 1,
            )
            Text(
                text = "Live S${st.id} (${st.code})",
                fontFamily = HtmlSansFont,
                fontSize = 12.sp,
                fontWeight = FontWeight.Bold,
                color = accent,
                maxLines = 1,
            )
        }
        Spacer(Modifier.height(3.dp))
        Text(
            text = "S ${String.format("%.1f", forming.signal)} · H ${PlaybookRouter.formatSigned(forming.hist)} · ΔH ${PlaybookRouter.formatSigned(forming.deltaHist)}",
            fontFamily = HtmlSansFont,
            fontSize = 11.sp,
            color = TerminalMuted,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Text(
            text = "Closed ${closed.state.name} (${closed.state.code}) · H ${PlaybookRouter.formatSigned(closed.hist)} · ΔH ${PlaybookRouter.formatSigned(closed.deltaHist)}",
            fontFamily = HtmlSansFont,
            fontSize = 10.5.sp,
            fontWeight = FontWeight.SemiBold,
            color = Color(closed.state.accentHex).copy(alpha = 0.92f),
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun HtmlVerdictBar(
    symbol: String,
    livePrice: Double?,
    closedDecision: ActionDecision?,
    formingDecision: ActionDecision?,
    closedAlignment: AlignmentStatus?,
    formingAlignment: AlignmentStatus?,
    emaGate: EmaTrendGateConfig,
    closedEmaTrend: EmaTrendSnapshot?,
    isLoading: Boolean,
) {
    val baseSym = symbol.removeSuffix("USDT")
    if (closedDecision == null) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(9.dp))
                .background(TerminalSurface)
                .border(1.dp, TerminalBorder, RoundedCornerShape(9.dp))
                .padding(horizontal = 11.dp, vertical = 9.dp),
        ) {
            Text(
                text = if (isLoading) "Evaluating completed candles..." else "Awaiting market snapshot",
                fontFamily = HtmlSansFont,
                fontSize = 12.sp,
                color = TerminalMuted,
            )
        }
        return
    }

    val regimeColor = when (closedDecision.regime) {
        MacroRegime.LONG_ONLY -> BullBright
        MacroRegime.SHORT_ONLY -> BearBright
        MacroRegime.TRANSITION -> WarnGold
    }
    val actionAccent = when {
        closedAlignment?.alignment == UnanimousAlignment.ALL_BUY -> BullBright
        closedAlignment?.alignment == UnanimousAlignment.ALL_SELL -> BearBright
        closedAlignment?.blockedByEmaGate == true -> WarnGold
        closedDecision.action in setOf(TradeAction.LONG_ENTER, TradeAction.LONG_INCREASE) -> BullBright
        closedDecision.action in setOf(
            TradeAction.SHORT_EXIT, TradeAction.LONG_EXIT,
            TradeAction.SHORT_ENTER, TradeAction.SHORT_INCREASE,
        ) -> BearBright
        closedDecision.action in setOf(TradeAction.LONG_DECREASE, TradeAction.SHORT_DECREASE) -> WarnAmber
        else -> TerminalAccent
    }

    HtmlAccentCard(
        accentColor = actionAccent,
        backgroundColor = TerminalSurface,
        accentWidth = 4.dp,
        cornerRadius = 9.dp,
        contentPaddingHorizontal = 10.dp,
        contentPaddingVertical = 9.dp,
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = buildAnnotatedString {
                    withStyle(SpanStyle(color = regimeColor, fontWeight = FontWeight.Bold)) {
                        append("REGIME: ${closedDecision.regime.label}")
                    }
                    append("  ·  ")
                    withStyle(SpanStyle(color = actionAccent, fontWeight = FontWeight.Bold)) {
                        append(closedDecision.headline)
                    }
                },
                fontFamily = HtmlSansFont,
                fontSize = 12.sp,
                modifier = Modifier.weight(1f),
            )
            if (livePrice != null) {
                Spacer(Modifier.width(8.dp))
                Text(
                    text = "$baseSym/USDT ${PlaybookRouter.formatPrice(livePrice)}",
                    fontFamily = HtmlSansFont,
                    fontSize = 12.5.sp,
                    fontWeight = FontWeight.Bold,
                    color = TerminalText,
                )
            }
        }
        Spacer(Modifier.height(3.dp))
        Text(
            text = "Closed: ${closedDecision.detail}",
            fontFamily = HtmlSansFont,
            fontSize = 11.5.sp,
            color = TerminalMuted,
        )
        if (closedEmaTrend != null) {
            Spacer(Modifier.height(3.dp))
            val emaBiasColor = when (closedEmaTrend.bias) {
                MacroEmaBias.BULLISH -> BullBright
                MacroEmaBias.BEARISH -> BearBright
                MacroEmaBias.UNAVAILABLE -> WarnGold
            }
            val gateMode = if (emaGate.enabled) "GATE ON" else "GATE OFF"
            val spreadStr = PlaybookRouter.formatSigned(closedEmaTrend.spreadPct, decimals = 2)
            Text(
                text = "${emaGate.label}: ${closedEmaTrend.bias.label} ($spreadStr% · ${PlaybookRouter.formatPrice(closedEmaTrend.emaFast)} vs ${PlaybookRouter.formatPrice(closedEmaTrend.emaSlow)}) [$gateMode]",
                fontFamily = HtmlSansFont,
                fontSize = 11.sp,
                fontWeight = if (emaGate.enabled) FontWeight.Bold else FontWeight.Medium,
                color = if (emaGate.enabled) emaBiasColor else TerminalMuted,
            )
        }
        if (closedAlignment != null) {
            Spacer(Modifier.height(3.dp))
            val n = closedAlignment.totalCount
            val alignText = when {
                closedAlignment.alignment == UnanimousAlignment.ALL_BUY ->
                    "${n}-TF ALIGNMENT: ${closedAlignment.alignmentHeadline} (${closedAlignment.summaryLine})" +
                        if (closedAlignment.emaGateEnabled) " · ${emaGate.label} PASS ✓" else ""
                closedAlignment.alignment == UnanimousAlignment.ALL_SELL ->
                    "${n}-TF ALIGNMENT: ${closedAlignment.alignmentHeadline} (${closedAlignment.summaryLine})" +
                        if (closedAlignment.emaGateEnabled) " · ${emaGate.label} PASS ✓" else ""
                closedAlignment.blockedByEmaGate -> {
                    val biasLbl = closedEmaTrend?.bias?.label ?: MacroEmaBias.UNAVAILABLE.label
                    "${n}-TF ALIGNMENT: ${closedAlignment.rawAlignmentHeadline} BLOCKED by ${emaGate.label} $biasLbl (${closedAlignment.summaryLine})"
                }
                else -> {
                    val formingNote = when {
                        formingAlignment?.blockedByEmaGate == true -> " · Forming ${formingAlignment.rawAlignmentHeadline} (blocked)"
                        formingAlignment?.alignment == UnanimousAlignment.ALL_BUY -> " · Forming ${formingAlignment.alignmentHeadline}!"
                        formingAlignment?.alignment == UnanimousAlignment.ALL_SELL -> " · Forming ${formingAlignment.alignmentHeadline}!"
                        else -> ""
                    }
                    "${n}-TF Alignment: ${closedAlignment.buyCount}/$n BUY · ${closedAlignment.sellCount}/$n SELL (${closedAlignment.summaryLine})$formingNote"
                }
            }
            val alignColor = when {
                closedAlignment.alignment == UnanimousAlignment.ALL_BUY -> BullBright
                closedAlignment.alignment == UnanimousAlignment.ALL_SELL -> BearBright
                closedAlignment.blockedByEmaGate -> WarnGold
                formingAlignment?.alignment == UnanimousAlignment.ALL_BUY -> BullBright
                formingAlignment?.alignment == UnanimousAlignment.ALL_SELL -> BearBright
                else -> TerminalMuted
            }
            Text(
                text = alignText,
                fontFamily = HtmlSansFont,
                fontSize = 11.sp,
                fontWeight = if (closedAlignment.alignment != UnanimousAlignment.NONE ||
                    closedAlignment.blockedByEmaGate ||
                    formingAlignment?.alignment != UnanimousAlignment.NONE
                ) {
                    FontWeight.Bold
                } else {
                    FontWeight.Medium
                },
                color = alignColor,
            )
        }
        if (formingDecision != null && formingDecision.action != closedDecision.action) {
            Spacer(Modifier.height(2.dp))
            Text(
                text = "Forming bar preview: ${formingDecision.headline}",
                fontFamily = HtmlSansFont,
                fontSize = 11.5.sp,
                fontWeight = FontWeight.SemiBold,
                color = WarnGold,
            )
        }
        if (closedDecision.priceAlerts.isNotEmpty()) {
            Spacer(Modifier.height(2.dp))
            Text(
                text = "Price alert: ${closedDecision.priceAlerts.joinToString(" · ")}",
                fontFamily = HtmlSansFont,
                fontSize = 11.5.sp,
                fontWeight = FontWeight.Bold,
                color = BearBright,
            )
        }
    }
}

@Composable
private fun HtmlEightStateTable(
    orderedStates: List<MacdState>,
    selectedState: MacdState,
    livePinsByState: Map<MacdState, List<Timeframe>>,
    onSelectState: (MacdState) -> Unit,
) {
    Column(modifier = Modifier.fillMaxWidth()) {
        // Exact HTML <thead> row
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = 10.dp, end = 8.dp, top = 2.dp, bottom = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "State",
                fontFamily = HtmlSansFont,
                fontSize = 10.5.sp,
                fontWeight = FontWeight.SemiBold,
                color = TerminalMuted,
                modifier = Modifier.width(34.dp),
            )
            Spacer(Modifier.width(5.dp))
            Text(
                text = "S",
                fontFamily = HtmlSansFont,
                fontSize = 10.5.sp,
                fontWeight = FontWeight.SemiBold,
                color = TerminalMuted,
                modifier = Modifier.width(21.dp),
                textAlign = TextAlign.Center,
            )
            Spacer(Modifier.width(3.dp))
            Text(
                text = "H",
                fontFamily = HtmlSansFont,
                fontSize = 10.5.sp,
                fontWeight = FontWeight.SemiBold,
                color = TerminalMuted,
                modifier = Modifier.width(21.dp),
                textAlign = TextAlign.Center,
            )
            Spacer(Modifier.width(3.dp))
            Text(
                text = "ΔH",
                fontFamily = HtmlSansFont,
                fontSize = 10.5.sp,
                fontWeight = FontWeight.SemiBold,
                color = TerminalMuted,
                modifier = Modifier.width(21.dp),
                textAlign = TextAlign.Center,
            )
            Spacer(Modifier.width(8.dp))
            Text(
                text = "Trend / Cycle Meaning",
                fontFamily = HtmlSansFont,
                fontSize = 10.5.sp,
                fontWeight = FontWeight.SemiBold,
                color = TerminalMuted,
                modifier = Modifier.weight(1f),
            )
            Text(
                text = "Live / Bias",
                fontFamily = HtmlSansFont,
                fontSize = 10.5.sp,
                fontWeight = FontWeight.SemiBold,
                color = TerminalMuted,
                textAlign = TextAlign.End,
            )
        }
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(1.dp)
                .background(TerminalBorder),
        )

        // Exact HTML <tbody> rows with 4dp left accent bar & state-colored selection outline matching WaveCanvas
        Column(modifier = Modifier.fillMaxWidth()) {
            orderedStates.forEachIndexed { idx, st ->
                HtmlStateRow(
                    state = st,
                    selected = st == selectedState,
                    livePins = livePinsByState[st].orEmpty(),
                    onClick = { onSelectState(st) },
                )
                if (idx < orderedStates.lastIndex) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(1.dp)
                            .background(TerminalRowDivider),
                    )
                }
            }
        }
    }
}

@Composable
private fun HtmlStateRow(
    state: MacdState,
    selected: Boolean,
    livePins: List<Timeframe>,
    onClick: () -> Unit,
) {
    val accent = Color(state.accentHex)
    val rowBg = if (selected) accent.copy(alpha = 0.22f) else Color(state.tintHex)
    val rowModifier = Modifier
        .fillMaxWidth()
        .height(IntrinsicSize.Min)
        .background(rowBg)
        .then(if (selected) Modifier.border(2.dp, accent) else Modifier)
        .clickable(onClick = onClick)

    Row(modifier = rowModifier) {
        // 4dp colored left stripe (border-left: 4px solid st.accent)
        Box(
            modifier = Modifier
                .fillMaxHeight()
                .width(4.dp)
                .background(accent),
        )
        Row(
            modifier = Modifier
                .weight(1f)
                .padding(horizontal = 6.dp, vertical = 7.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                modifier = Modifier
                    .width(32.dp)
                    .clip(RoundedCornerShape(5.dp))
                    .background(Color(state.badgeHex))
                    .padding(vertical = 2.5.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = "S${state.id}",
                    fontFamily = HtmlSansFont,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                    color = Color.White,
                )
            }
            Spacer(Modifier.width(5.dp))
            HtmlSignChip(state.sSign)
            Spacer(Modifier.width(3.dp))
            HtmlSignChip(state.hSign)
            Spacer(Modifier.width(3.dp))
            HtmlSignChip(state.dhSign)
            Spacer(Modifier.width(7.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = state.title,
                    fontFamily = HtmlSansFont,
                    fontSize = 12.sp,
                    fontWeight = FontWeight.Bold,
                    color = TerminalText,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = state.description,
                    fontFamily = HtmlSansFont,
                    fontSize = 10.5.sp,
                    color = TerminalMuted,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            Spacer(Modifier.width(6.dp))
            if (livePins.isNotEmpty()) {
                HtmlPill(
                    text = "LIVE: ${livePins.joinToString("·") { it.label }}",
                    backgroundColor = Color(state.badgeHex),
                )
            } else {
                Text(
                    text = state.biasLabel,
                    fontFamily = HtmlSansFont,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = accent,
                    maxLines = 1,
                )
            }
        }
    }
}

@Composable
private fun HtmlStateFooter(
    state: MacdState,
    livePins: List<Timeframe>,
) {
    val accent = Color(state.accentHex)
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(9.dp))
            .background(TerminalSurface)
            .border(1.dp, TerminalBorder, RoundedCornerShape(9.dp))
            .padding(horizontal = 11.dp, vertical = 9.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = buildAnnotatedString {
                withStyle(SpanStyle(color = accent, fontWeight = FontWeight.Bold)) {
                    append("S${state.id} (${state.code}) · ${state.title}: ")
                }
                withStyle(SpanStyle(color = TerminalText)) {
                    append(state.actionGuidance)
                }
            },
            fontFamily = HtmlSansFont,
            fontSize = 12.sp,
            lineHeight = 16.sp,
            modifier = Modifier.weight(1f),
        )
        Spacer(Modifier.width(8.dp))
        HtmlPill(
            text = if (livePins.isNotEmpty()) "LIVE: ${livePins.joinToString(", ") { it.label }}" else state.biasLabel,
            backgroundColor = Color(state.badgeHex),
        )
    }
}
