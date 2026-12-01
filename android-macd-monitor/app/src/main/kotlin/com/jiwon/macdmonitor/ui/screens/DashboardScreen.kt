package com.jiwon.macdmonitor.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.jiwon.macdmonitor.engine.ActionDecision
import com.jiwon.macdmonitor.engine.EngineMode
import com.jiwon.macdmonitor.engine.MacdState
import com.jiwon.macdmonitor.engine.PlaybookRouter
import com.jiwon.macdmonitor.engine.PositionSide
import com.jiwon.macdmonitor.engine.Timeframe
import com.jiwon.macdmonitor.engine.TimeframeSnapshot
import com.jiwon.macdmonitor.engine.TradeAction
import com.jiwon.macdmonitor.ui.MacdUiState
import com.jiwon.macdmonitor.ui.SortOrder
import com.jiwon.macdmonitor.ui.components.WaveCanvas
import com.jiwon.macdmonitor.ui.theme.BearBright
import com.jiwon.macdmonitor.ui.theme.BearRed
import com.jiwon.macdmonitor.ui.theme.BullBright
import com.jiwon.macdmonitor.ui.theme.BullGreen
import com.jiwon.macdmonitor.ui.theme.TerminalAccent
import com.jiwon.macdmonitor.ui.theme.TerminalBg
import com.jiwon.macdmonitor.ui.theme.TerminalBorder
import com.jiwon.macdmonitor.ui.theme.TerminalCard
import com.jiwon.macdmonitor.ui.theme.TerminalMuted
import com.jiwon.macdmonitor.ui.theme.TerminalSurface
import com.jiwon.macdmonitor.ui.theme.TerminalText
import com.jiwon.macdmonitor.ui.theme.WarnAmber
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private val KST_ZONE: ZoneId = ZoneId.of("Asia/Seoul")
private val KST_TIME_FMT: DateTimeFormatter = DateTimeFormatter.ofPattern("HH:mm:ss").withZone(KST_ZONE)
private val PRESET_SYMBOLS = listOf("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT")

@Composable
fun DashboardScreen(
    uiState: MacdUiState,
    onRefresh: () -> Unit,
    onSelectSymbol: (String) -> Unit,
    onSelectPosition: (PositionSide) -> Unit,
    onSelectEngine: (EngineMode) -> Unit,
    onSelectState: (MacdState) -> Unit,
    onSelectSort: (SortOrder) -> Unit,
) {
    val orderedStates = when (uiState.sortOrder) {
        SortOrder.CYCLE -> MacdState.entries.sortedBy { it.id }
        SortOrder.STRENGTH -> MacdState.entries.sortedBy { it.bullRank }
    }
    val livePinsByState: Map<MacdState, List<Timeframe>> = uiState.bundle?.let { b ->
        Timeframe.entries.groupBy { tf -> b.snapshots.getValue(tf).forming.state }
    } ?: emptyMap()

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(TerminalBg),
        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        // 1. Header: Symbol chips + live price + KST fetch status
        item {
            HeaderCard(
                uiState = uiState,
                onRefresh = onRefresh,
                onSelectSymbol = onSelectSymbol,
            )
        }

        // 2. Error banner (never hide failures as zeros)
        if (uiState.errorMessage != null) {
            item {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(10.dp))
                        .background(BearRed.copy(alpha = 0.22f))
                        .border(1.dp, BearBright, RoundedCornerShape(10.dp))
                        .padding(12.dp),
                ) {
                    Text(
                        text = "Data fetch failed: ${uiState.errorMessage} · Tap Refresh to retry",
                        color = BearBright,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
            }
        }

        // 3. Position & Engine Selector
        item {
            ControlStrip(
                positionSide = uiState.config.positionSide,
                engineMode = uiState.config.engineMode,
                onSelectPosition = onSelectPosition,
                onSelectEngine = onSelectEngine,
            )
        }

        // 4. Action Verdict Banner (Closed signal + Forming preview)
        item {
            ActionVerdictCard(
                closedDecision = uiState.closedDecision,
                formingDecision = uiState.formingDecision,
                isLoading = uiState.isLoading,
            )
        }

        // 5. 5-Timeframe Live Grid (1D, 4H, 1H, 15m, 5m)
        item {
            Text(
                text = "5-TIMEFRAME LIVE MACD(12, 26, 9)",
                color = TerminalMuted,
                fontSize = 11.sp,
                fontWeight = FontWeight.Bold,
                letterSpacing = 0.8.sp,
            )
            Spacer(Modifier.height(6.dp))
            val snapshots = uiState.bundle?.snapshots
            if (snapshots == null) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(84.dp)
                        .clip(RoundedCornerShape(10.dp))
                        .background(TerminalCard)
                        .border(1.dp, TerminalBorder, RoundedCornerShape(10.dp)),
                    contentAlignment = Alignment.Center,
                ) {
                    if (uiState.isLoading) {
                        CircularProgressIndicator(modifier = Modifier.size(24.dp), color = TerminalAccent, strokeWidth = 2.dp)
                    } else {
                        Text("No market data loaded", color = TerminalMuted, fontSize = 12.sp)
                    }
                }
            } else {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                        TimeframeCard(snapshots.getValue(Timeframe.D1), Modifier.weight(1f))
                        TimeframeCard(snapshots.getValue(Timeframe.H4), Modifier.weight(1f))
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                        TimeframeCard(snapshots.getValue(Timeframe.H1), Modifier.weight(1f))
                        TimeframeCard(snapshots.getValue(Timeframe.M15), Modifier.weight(1f))
                    }
                    TimeframeCard(snapshots.getValue(Timeframe.M5), Modifier.fillMaxWidth())
                }
            }
        }

        // 6. Interactive 8-State Wave Canvas + Sort Toggle + Color-Coded Table
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "8-STATE CYCLE (ΔS ≡ 0.25·H)",
                    color = TerminalMuted,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 0.8.sp,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    MiniTogglePill("Cycle 1→8", uiState.sortOrder == SortOrder.CYCLE) { onSelectSort(SortOrder.CYCLE) }
                    MiniTogglePill("Bull → Bear", uiState.sortOrder == SortOrder.STRENGTH) { onSelectSort(SortOrder.STRENGTH) }
                }
            }
            Spacer(Modifier.height(6.dp))
            WaveCanvas(
                orderedStates = orderedStates,
                selectedState = uiState.selectedState,
                livePinsByState = livePinsByState,
                onSelectState = onSelectState,
            )
            Spacer(Modifier.height(8.dp))
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(10.dp))
                    .border(1.dp, TerminalBorder, RoundedCornerShape(10.dp)),
            ) {
                orderedStates.forEach { st ->
                    StateRowItem(
                        state = st,
                        selected = st == uiState.selectedState,
                        livePins = livePinsByState[st].orEmpty(),
                        onClick = { onSelectState(st) },
                    )
                }
            }
            Spacer(Modifier.height(8.dp))
            SelectedStateDetailCard(
                state = uiState.selectedState,
                livePins = livePinsByState[uiState.selectedState].orEmpty(),
            )
        }
    }
}

@Composable
private fun HeaderCard(
    uiState: MacdUiState,
    onRefresh: () -> Unit,
    onSelectSymbol: (String) -> Unit,
) {
    val bundle = uiState.bundle
    val kstStr = bundle?.let { KST_TIME_FMT.format(Instant.ofEpochMilli(it.fetchedAtMs)) } ?: "--:--:--"
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(12.dp))
            .background(TerminalCard)
            .border(1.dp, TerminalBorder, RoundedCornerShape(12.dp))
            .padding(12.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "${uiState.config.symbol} · Binance Spot",
                    color = TerminalMuted,
                    fontSize = 12.sp,
                    fontWeight = FontWeight.SemiBold,
                )
                Text(
                    text = bundle?.let { PlaybookRouter.formatPrice(it.livePrice) } ?: "Loading...",
                    color = TerminalText,
                    fontSize = 26.sp,
                    fontWeight = FontWeight.ExtraBold,
                    fontFamily = FontFamily.Monospace,
                )
                Text(
                    text = "Updated $kstStr KST" +
                        (uiState.lastFetchDurationMs?.let { " (${it}ms)" } ?: "") +
                        (bundle?.let { " · ${it.sourceHost}" } ?: ""),
                    color = TerminalMuted,
                    fontSize = 11.sp,
                )
            }
            IconButton(onClick = onRefresh) {
                if (uiState.isLoading) {
                    CircularProgressIndicator(modifier = Modifier.size(20.dp), color = TerminalAccent, strokeWidth = 2.dp)
                } else {
                    Icon(Icons.Default.Refresh, contentDescription = "Refresh", tint = TerminalAccent)
                }
            }
        }
        Spacer(Modifier.height(8.dp))
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            PRESET_SYMBOLS.forEach { sym ->
                val active = sym == uiState.config.symbol
                FilterChip(
                    selected = active,
                    onClick = { onSelectSymbol(sym) },
                    label = {
                        Text(
                            text = sym.removeSuffix("USDT"),
                            fontSize = 12.sp,
                            fontWeight = FontWeight.Bold,
                        )
                    },
                    colors = FilterChipDefaults.filterChipColors(
                        containerColor = TerminalSurface,
                        labelColor = TerminalMuted,
                        selectedContainerColor = TerminalAccent,
                        selectedLabelColor = TerminalBg,
                    ),
                )
            }
        }
    }
}

@Composable
private fun ControlStrip(
    positionSide: PositionSide,
    engineMode: EngineMode,
    onSelectPosition: (PositionSide) -> Unit,
    onSelectEngine: (EngineMode) -> Unit,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(TerminalCard)
            .border(1.dp, TerminalBorder, RoundedCornerShape(10.dp))
            .padding(10.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text("My Position", color = TerminalMuted, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                PositionSide.entries.forEach { side ->
                    val active = side == positionSide
                    val bg = when {
                        !active -> TerminalSurface
                        side == PositionSide.LONG -> BullGreen
                        side == PositionSide.SHORT -> BearRed
                        else -> TerminalAccent
                    }
                    val fg = if (active && side == PositionSide.FLAT) TerminalBg else Color.White
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(6.dp))
                            .background(bg)
                            .clickable { onSelectPosition(side) }
                            .padding(horizontal = 12.dp, vertical = 6.dp),
                    ) {
                        Text(side.label, color = if (active) fg else TerminalMuted, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                    }
                }
            }
        }
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("Engine:", color = TerminalMuted, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
            EngineMode.entries.forEach { mode ->
                MiniTogglePill(mode.label, mode == engineMode) { onSelectEngine(mode) }
            }
        }
        Text(engineMode.subtitle, color = TerminalMuted, fontSize = 11.sp)
    }
}

@Composable
private fun ActionVerdictCard(
    closedDecision: ActionDecision?,
    formingDecision: ActionDecision?,
    isLoading: Boolean,
) {
    if (closedDecision == null) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(10.dp))
                .background(TerminalSurface)
                .border(1.dp, TerminalBorder, RoundedCornerShape(10.dp))
                .padding(12.dp),
        ) {
            Text(
                text = if (isLoading) "Evaluating completed candles..." else "Awaiting market snapshot",
                color = TerminalMuted,
                fontSize = 12.sp,
            )
        }
        return
    }

    val accent = when (closedDecision.action) {
        TradeAction.LONG_ENTER, TradeAction.LONG_INCREASE -> BullBright
        TradeAction.SHORT_EXIT, TradeAction.LONG_EXIT -> BearBright
        TradeAction.LONG_DECREASE, TradeAction.SHORT_DECREASE -> WarnAmber
        TradeAction.SHORT_ENTER, TradeAction.SHORT_INCREASE -> BearBright
        else -> TerminalAccent
    }
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(accent.copy(alpha = 0.14f))
            .border(1.5.dp, accent, RoundedCornerShape(10.dp))
            .padding(12.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = closedDecision.headline,
                color = accent,
                fontSize = 14.sp,
                fontWeight = FontWeight.ExtraBold,
            )
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(5.dp))
                    .background(TerminalCard)
                    .padding(horizontal = 7.dp, vertical = 2.dp),
            ) {
                Text("1D ${closedDecision.regime.label}", color = TerminalText, fontSize = 11.sp, fontWeight = FontWeight.Bold)
            }
        }
        Spacer(Modifier.height(4.dp))
        Text(text = "Closed bar: ${closedDecision.detail}", color = TerminalText, fontSize = 12.sp)
        if (formingDecision != null && formingDecision.action != closedDecision.action) {
            Spacer(Modifier.height(4.dp))
            Text(
                text = "Forming bar preview: ${formingDecision.headline}",
                color = WarnAmber,
                fontSize = 12.sp,
                fontWeight = FontWeight.SemiBold,
            )
        }
        if (closedDecision.priceAlerts.isNotEmpty()) {
            Spacer(Modifier.height(4.dp))
            Text(
                text = "Price alert: ${closedDecision.priceAlerts.joinToString(" · ")}",
                color = BearBright,
                fontSize = 12.sp,
                fontWeight = FontWeight.Bold,
            )
        }
    }
}

@Composable
private fun TimeframeCard(
    snapshot: TimeframeSnapshot,
    modifier: Modifier = Modifier,
) {
    val forming = snapshot.forming
    val closed = snapshot.closed
    val st = forming.state
    val accent = Color(st.accentHex)
    Column(
        modifier = modifier
            .clip(RoundedCornerShape(9.dp))
            .background(Color(st.tintHex))
            .border(1.dp, accent.copy(alpha = 0.7f), RoundedCornerShape(9.dp))
            .padding(horizontal = 10.dp, vertical = 8.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "${snapshot.tf.label} ${snapshot.tf.role}",
                color = TerminalText,
                fontSize = 13.sp,
                fontWeight = FontWeight.Bold,
            )
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(5.dp))
                    .background(Color(st.badgeHex))
                    .padding(horizontal = 6.dp, vertical = 2.dp),
            ) {
                Text("${st.name} ${st.code}", color = Color.White, fontSize = 11.sp, fontWeight = FontWeight.Bold)
            }
        }
        Spacer(Modifier.height(3.dp))
        Text(
            text = "Now: S ${String.format("%.1f", forming.signal)} · H ${PlaybookRouter.formatSigned(forming.hist)} · ΔH ${PlaybookRouter.formatSigned(forming.deltaHist)}",
            color = TerminalText,
            fontSize = 11.sp,
            fontFamily = FontFamily.Monospace,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Text(
            text = "Closed: ${closed.state.name} · H ${PlaybookRouter.formatSigned(closed.hist)} · ΔH ${PlaybookRouter.formatSigned(closed.deltaHist)}",
            color = TerminalMuted,
            fontSize = 11.sp,
            fontFamily = FontFamily.Monospace,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun StateRowItem(
    state: MacdState,
    selected: Boolean,
    livePins: List<Timeframe>,
    onClick: () -> Unit,
) {
    val accent = Color(state.accentHex)
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .background(if (selected) accent.copy(alpha = 0.24f) else Color(state.tintHex))
            .clickable(onClick = onClick)
            .padding(horizontal = 8.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = Modifier
                .width(34.dp)
                .clip(RoundedCornerShape(5.dp))
                .background(Color(state.badgeHex))
                .padding(vertical = 3.dp),
            contentAlignment = Alignment.Center,
        ) {
            Text("S${state.id}", color = Color.White, fontSize = 11.sp, fontWeight = FontWeight.Bold)
        }
        Spacer(Modifier.width(6.dp))
        SignChip(state.sSign)
        Spacer(Modifier.width(3.dp))
        SignChip(state.hSign)
        Spacer(Modifier.width(3.dp))
        SignChip(state.dhSign)
        Spacer(Modifier.width(8.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(state.title, color = TerminalText, fontSize = 12.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(state.description, color = TerminalMuted, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Spacer(Modifier.width(6.dp))
        if (livePins.isNotEmpty()) {
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(5.dp))
                    .background(Color(state.badgeHex))
                    .padding(horizontal = 6.dp, vertical = 3.dp),
            ) {
                Text(
                    text = livePins.joinToString("·") { it.label },
                    color = Color.White,
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Bold,
                )
            }
        } else {
            Text(state.biasLabel, color = accent, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
        }
    }
}

@Composable
private fun SignChip(sign: String) {
    Box(
        modifier = Modifier
            .size(width = 20.dp, height = 20.dp)
            .clip(RoundedCornerShape(4.dp))
            .background(if (sign == "+") BullGreen else BearRed),
        contentAlignment = Alignment.Center,
    ) {
        Text(sign, color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.ExtraBold)
    }
}

@Composable
private fun SelectedStateDetailCard(
    state: MacdState,
    livePins: List<Timeframe>,
) {
    val accent = Color(state.accentHex)
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(9.dp))
            .background(TerminalSurface)
            .border(1.dp, accent.copy(alpha = 0.7f), RoundedCornerShape(9.dp))
            .padding(10.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "S${state.id} (${state.code}) · ${state.title}",
                color = accent,
                fontSize = 13.sp,
                fontWeight = FontWeight.Bold,
            )
            if (livePins.isNotEmpty()) {
                Text(
                    text = "LIVE: ${livePins.joinToString(", ") { it.label }}",
                    color = Color.White,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier
                        .clip(RoundedCornerShape(4.dp))
                        .background(Color(state.badgeHex))
                        .padding(horizontal = 6.dp, vertical = 2.dp),
                )
            }
        }
        Spacer(Modifier.height(4.dp))
        Text(state.actionGuidance, color = TerminalText, fontSize = 12.sp)
    }
}

@Composable
fun MiniTogglePill(label: String, active: Boolean, onClick: () -> Unit) {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(6.dp))
            .background(if (active) TerminalAccent else TerminalSurface)
            .clickable(onClick = onClick)
            .padding(horizontal = 9.dp, vertical = 5.dp),
    ) {
        Text(
            text = label,
            color = if (active) TerminalBg else TerminalMuted,
            fontSize = 11.sp,
            fontWeight = FontWeight.Bold,
        )
    }
}
