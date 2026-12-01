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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.jiwon.macdmonitor.engine.MacdState
import com.jiwon.macdmonitor.engine.PlaybookRouter
import com.jiwon.macdmonitor.engine.TurnHistoryRow
import com.jiwon.macdmonitor.ui.MacdUiState
import com.jiwon.macdmonitor.ui.theme.BearBright
import com.jiwon.macdmonitor.ui.theme.BullBright
import com.jiwon.macdmonitor.ui.theme.TerminalAccent
import com.jiwon.macdmonitor.ui.theme.TerminalBg
import com.jiwon.macdmonitor.ui.theme.TerminalBorder
import com.jiwon.macdmonitor.ui.theme.TerminalCard
import com.jiwon.macdmonitor.ui.theme.TerminalMuted
import com.jiwon.macdmonitor.ui.theme.TerminalText
import com.jiwon.macdmonitor.ui.theme.WarnAmber
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private val KST_HM: DateTimeFormatter = DateTimeFormatter.ofPattern("HH:mm").withZone(ZoneId.of("Asia/Seoul"))

@Composable
fun HistoryScreen(uiState: MacdUiState) {
    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(TerminalBg),
        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        item {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(10.dp))
                    .background(TerminalCard)
                    .border(1.dp, TerminalBorder, RoundedCornerShape(10.dp))
                    .padding(12.dp),
            ) {
                Text(
                    text = "${uiState.config.symbol} · Completed 5m Turn Log (Last 2h)",
                    color = TerminalText,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.Bold,
                )
                Spacer(Modifier.height(3.dp))
                Text(
                    text = "Strictly causal · Engine: ${uiState.config.engineMode.label} · Uses only candles closed at or before each 5m close (KST)",
                    color = TerminalMuted,
                    fontSize = 12.sp,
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
                        .padding(20.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text("Loading completed 5m candle history...", color = TerminalMuted, fontSize = 12.sp)
                }
            }
        } else {
            items(uiState.historyRows, key = { it.closeTimeMs }) { row ->
                HistoryRowCard(row)
            }
        }
    }
}

@Composable
private fun HistoryRowCard(row: TurnHistoryRow) {
    val timeStr = KST_HM.format(Instant.ofEpochMilli(row.closeTimeMs))
    val hasEntry = row.entryLabel != "—"
    val borderColor = when {
        row.entryLabel == "LONG_ENTER" -> BullBright
        row.entryLabel == "SHORT_ENTER" -> BearBright
        else -> TerminalBorder
    }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(if (hasEntry) borderColor.copy(alpha = 0.12f) else TerminalCard)
            .border(if (hasEntry) 1.5.dp else 1.dp, borderColor, RoundedCornerShape(10.dp))
            .padding(10.dp),
        verticalArrangement = Arrangement.spacedBy(5.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "$timeStr KST  ·  ${PlaybookRouter.formatPrice(row.closePrice)}",
                color = TerminalText,
                fontSize = 13.sp,
                fontWeight = FontWeight.Bold,
                fontFamily = FontFamily.Monospace,
            )
            if (hasEntry) {
                Text(
                    text = row.entryLabel,
                    color = borderColor,
                    fontSize = 11.sp,
                    fontWeight = FontWeight.ExtraBold,
                )
            } else {
                Text("No fresh cross", color = TerminalMuted, fontSize = 11.sp)
            }
        }

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            TinyStateBadge("1D", row.d1.state)
            TinyStateBadge("4H", row.h4.state)
            TinyStateBadge("1H", row.h1.state)
            TinyStateBadge("15m", row.m15.state)
            TinyStateBadge("5m", row.m5.state)
        }

        Text(
            text = "15m H ${PlaybookRouter.formatSigned(row.m15.hist)} (Δ ${PlaybookRouter.formatSigned(row.m15.deltaHist)})  ·  5m H ${PlaybookRouter.formatSigned(row.m5.hist)} (Δ ${PlaybookRouter.formatSigned(row.m5.deltaHist)})",
            color = TerminalMuted,
            fontSize = 11.sp,
            fontFamily = FontFamily.Monospace,
        )

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = "If SHORT: ${row.ifShortAction}",
                color = actionColor(row.ifShortAction),
                fontSize = 11.sp,
                fontWeight = FontWeight.SemiBold,
            )
            Text(
                text = "If LONG: ${row.ifLongAction}",
                color = actionColor(row.ifLongAction),
                fontSize = 11.sp,
                fontWeight = FontWeight.SemiBold,
            )
        }
    }
}

@Composable
private fun TinyStateBadge(tfLabel: String, state: MacdState) {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(4.dp))
            .background(Color(state.badgeHex))
            .padding(horizontal = 6.dp, vertical = 2.dp),
    ) {
        Text(
            text = "$tfLabel:${state.name}",
            color = Color.White,
            fontSize = 10.sp,
            fontWeight = FontWeight.Bold,
        )
    }
}

private fun actionColor(code: String): Color = when {
    code.contains("EXIT") -> BearBright
    code.contains("DECREASE") -> WarnAmber
    code.contains("INCREASE") || code.contains("ENTER") -> BullBright
    else -> TerminalAccent
}
