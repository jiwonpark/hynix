package com.jiwon.macdmonitor.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.jiwon.macdmonitor.engine.AlignmentCandidates
import com.jiwon.macdmonitor.engine.EmaTrendGateConfig
import com.jiwon.macdmonitor.engine.MacdState
import com.jiwon.macdmonitor.engine.MacroEmaBias
import com.jiwon.macdmonitor.engine.PlaybookRouter
import com.jiwon.macdmonitor.engine.Timeframe
import com.jiwon.macdmonitor.engine.TurnHistoryRow
import com.jiwon.macdmonitor.engine.UnanimousAlignment
import com.jiwon.macdmonitor.ui.MacdUiState
import com.jiwon.macdmonitor.ui.components.HtmlAccentCard
import com.jiwon.macdmonitor.ui.components.HtmlPill
import com.jiwon.macdmonitor.ui.theme.BearBright
import com.jiwon.macdmonitor.ui.theme.BullBright
import com.jiwon.macdmonitor.ui.theme.HtmlMonoFont
import com.jiwon.macdmonitor.ui.theme.HtmlSansFont
import com.jiwon.macdmonitor.ui.theme.TerminalAccent
import com.jiwon.macdmonitor.ui.theme.TerminalBg
import com.jiwon.macdmonitor.ui.theme.TerminalBorder
import com.jiwon.macdmonitor.ui.theme.TerminalCard
import com.jiwon.macdmonitor.ui.theme.TerminalMuted
import com.jiwon.macdmonitor.ui.theme.TerminalSurface
import com.jiwon.macdmonitor.ui.theme.TerminalText
import com.jiwon.macdmonitor.ui.theme.WarnGold
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private fun formatLocalHm(epochMs: Long): String =
    DateTimeFormatter.ofPattern("HH:mm z")
        .withZone(ZoneId.systemDefault())
        .format(Instant.ofEpochMilli(epochMs))

@Composable
fun HistoryScreen(uiState: MacdUiState) {
    val baseSym = uiState.config.symbol.removeSuffix("USDT")
    val candidates = uiState.config.alignmentCandidates
    val emaGate = uiState.config.emaTrendGate
    val tfSummary = candidates.orderedTimeframes.joinToString("·") { it.label }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(TerminalBg),
        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        item {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(TerminalCard)
                    .border(1.dp, TerminalBorder, RoundedCornerShape(14.dp))
                    .padding(12.dp),
            ) {
                Text(
                    text = "$baseSym/USDT · Completed 5m Turn Log (Last 2h)",
                    fontFamily = HtmlSansFont,
                    color = TerminalText,
                    fontSize = 15.5.sp,
                    fontWeight = FontWeight.Bold,
                )
                Spacer(Modifier.height(2.dp))
                Text(
                    text = "Strictly causal closed candles · Engine: ${uiState.config.engineMode.label}",
                    fontFamily = HtmlSansFont,
                    color = TerminalMuted,
                    fontSize = 11.5.sp,
                )
                Spacer(Modifier.height(2.dp))
                val emaTag = if (emaGate.enabled) {
                    val biasLbl = uiState.closedEmaTrend?.bias?.label ?: MacroEmaBias.UNAVAILABLE.label
                    " · ${emaGate.label} Gate: ON ($biasLbl)"
                } else {
                    " · ${emaGate.label} Gate: OFF"
                }
                Text(
                    text = "Alignment ($tfSummary): BUY ${candidates.buyStatesLabel} · SELL ${candidates.sellStatesLabel}$emaTag",
                    fontFamily = HtmlMonoFont,
                    color = TerminalAccent,
                    fontSize = 10.5.sp,
                    fontWeight = FontWeight.SemiBold,
                )
            }
        }

        if (uiState.historyRows.isEmpty()) {
            item {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(10.dp))
                        .background(TerminalCard)
                        .border(1.dp, TerminalBorder, RoundedCornerShape(10.dp))
                        .padding(20.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = "Loading completed 5m candle history...",
                        fontFamily = HtmlSansFont,
                        color = TerminalMuted,
                        fontSize = 12.sp,
                    )
                }
            }
        } else {
            items(uiState.historyRows, key = { it.closeTimeMs }) { row ->
                HistoryRowCard(row = row, candidates = candidates, emaGate = emaGate)
            }
        }
    }
}

@Composable
private fun HistoryRowCard(
    row: TurnHistoryRow,
    candidates: AlignmentCandidates,
    emaGate: EmaTrendGateConfig,
) {
    val timeStr = formatLocalHm(row.closeTimeMs)
    val rowStatesMap = buildMap {
        row.w1?.let { put(Timeframe.W1, it.state) }
        put(Timeframe.D1, row.d1.state)
        put(Timeframe.H4, row.h4.state)
        put(Timeframe.H1, row.h1.state)
        put(Timeframe.M15, row.m15.state)
        put(Timeframe.M5, row.m5.state)
    }
    val alignStatus = PlaybookRouter.evaluateAlignment(
        statesByTf = rowStatesMap,
        candidates = candidates,
        emaGate = emaGate,
        emaTrend = row.h4EmaTrend,
    )
    val hasAlign = alignStatus.alignment != UnanimousAlignment.NONE
    val isBlocked = alignStatus.blockedByEmaGate
    val hasEntry = row.entryLabel != "—"

    val accent = when {
        alignStatus.alignment == UnanimousAlignment.ALL_BUY -> BullBright
        alignStatus.alignment == UnanimousAlignment.ALL_SELL -> BearBright
        isBlocked -> WarnGold
        row.entryLabel == "LONG_ENTER" -> BullBright
        row.entryLabel == "SHORT_ENTER" -> BearBright
        else -> Color(row.m5.state.accentHex)
    }
    val cardBg = when {
        alignStatus.alignment == UnanimousAlignment.ALL_BUY -> BullBright.copy(alpha = 0.14f)
        alignStatus.alignment == UnanimousAlignment.ALL_SELL -> BearBright.copy(alpha = 0.14f)
        isBlocked -> WarnGold.copy(alpha = 0.10f)
        row.entryLabel == "LONG_ENTER" -> BullBright.copy(alpha = 0.10f)
        row.entryLabel == "SHORT_ENTER" -> BearBright.copy(alpha = 0.10f)
        else -> TerminalCard
    }

    HtmlAccentCard(
        accentColor = accent,
        backgroundColor = cardBg,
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
                text = "$timeStr  ·  ${PlaybookRouter.formatPrice(row.closePrice)}",
                fontFamily = HtmlMonoFont,
                color = TerminalText,
                fontSize = 12.5.sp,
                fontWeight = FontWeight.Bold,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
                if (hasAlign) {
                    HtmlPill(
                        text = alignStatus.alignmentHeadline,
                        backgroundColor = if (alignStatus.alignment == UnanimousAlignment.ALL_BUY) Color(0xFF059669) else Color(0xFFDC2626),
                    )
                } else if (isBlocked) {
                    HtmlPill(
                        text = "${alignStatus.rawAlignmentHeadline} BLOCKED",
                        backgroundColor = Color(0xFFD97706),
                    )
                }
                if (hasEntry) {
                    HtmlPill(
                        text = row.entryLabel,
                        backgroundColor = if (row.entryLabel == "LONG_ENTER") Color(0xFF0D9488) else Color(0xFFE11D48),
                    )
                }
                if (!hasAlign && !isBlocked && !hasEntry) {
                    Text(
                        text = "${alignStatus.buyCount}/${alignStatus.totalCount}B · ${alignStatus.sellCount}/${alignStatus.totalCount}S",
                        fontFamily = HtmlMonoFont,
                        color = TerminalMuted,
                        fontSize = 10.5.sp,
                    )
                }
            }
        }

        Spacer(Modifier.height(6.dp))

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            TinyStateBadge("1W", row.w1?.state, active = Timeframe.W1 in candidates.timeframes)
            TinyStateBadge("1D", row.d1.state, active = Timeframe.D1 in candidates.timeframes)
            TinyStateBadge("4H", row.h4.state, active = Timeframe.H4 in candidates.timeframes)
            TinyStateBadge("1H", row.h1.state, active = Timeframe.H1 in candidates.timeframes)
            TinyStateBadge("15m", row.m15.state, active = Timeframe.M15 in candidates.timeframes)
            TinyStateBadge("5m", row.m5.state, active = Timeframe.M5 in candidates.timeframes)
        }

        Spacer(Modifier.height(5.dp))

        Text(
            text = "15m H ${PlaybookRouter.formatSigned(row.m15.hist)} (Δ ${PlaybookRouter.formatSigned(row.m15.deltaHist)})  ·  5m H ${PlaybookRouter.formatSigned(row.m5.hist)} (Δ ${PlaybookRouter.formatSigned(row.m5.deltaHist)})",
            fontFamily = HtmlMonoFont,
            color = TerminalMuted,
            fontSize = 10.5.sp,
        )

        Spacer(Modifier.height(5.dp))

        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(6.dp))
                .background(TerminalSurface)
                .padding(horizontal = 8.dp, vertical = 4.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = "If SHORT: ${row.ifShortAction}",
                fontFamily = HtmlSansFont,
                color = actionColor(row.ifShortAction),
                fontSize = 11.sp,
                fontWeight = FontWeight.SemiBold,
            )
            Text(
                text = "If LONG: ${row.ifLongAction}",
                fontFamily = HtmlSansFont,
                color = actionColor(row.ifLongAction),
                fontSize = 11.sp,
                fontWeight = FontWeight.SemiBold,
            )
        }
    }
}

@Composable
private fun TinyStateBadge(
    tfLabel: String,
    state: MacdState?,
    active: Boolean = true,
) {
    Box(
        modifier = Modifier
            .alpha(if (active) 1f else 0.45f)
            .clip(RoundedCornerShape(5.dp))
            .background(state?.let { Color(it.badgeHex) } ?: TerminalSurface)
            .padding(horizontal = 6.dp, vertical = 2.dp),
    ) {
        Text(
            text = "$tfLabel:${state?.name ?: "—"}",
            fontFamily = HtmlSansFont,
            color = Color.White,
            fontSize = 10.sp,
            fontWeight = FontWeight.Bold,
        )
    }
}

private fun actionColor(code: String): Color = when {
    code.contains("EXIT") -> BearBright
    code.contains("DECREASE") -> WarnGold
    code.contains("INCREASE") || code.contains("ENTER") -> BullBright
    else -> TerminalAccent
}
