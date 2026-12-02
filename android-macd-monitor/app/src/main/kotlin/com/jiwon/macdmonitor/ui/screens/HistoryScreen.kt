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
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.jiwon.macdmonitor.engine.MacdState
import com.jiwon.macdmonitor.engine.PlaybookRouter
import com.jiwon.macdmonitor.engine.TurnHistoryRow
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
                    text = "Strictly causal · Engine: ${uiState.config.engineMode.label} · Closed candles only (local time)",
                    fontFamily = HtmlSansFont,
                    color = TerminalMuted,
                    fontSize = 11.5.sp,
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
                HistoryRowCard(row)
            }
        }
    }
}

@Composable
private fun HistoryRowCard(row: TurnHistoryRow) {
    val timeStr = formatLocalHm(row.closeTimeMs)
    val hasEntry = row.entryLabel != "—"
    val accent = when (row.entryLabel) {
        "LONG_ENTER" -> BullBright
        "SHORT_ENTER" -> BearBright
        else -> Color(row.m5.state.accentHex)
    }
    val cardBg = when (row.entryLabel) {
        "LONG_ENTER" -> BullBright.copy(alpha = 0.12f)
        "SHORT_ENTER" -> BearBright.copy(alpha = 0.12f)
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
            if (hasEntry) {
                HtmlPill(
                    text = row.entryLabel,
                    backgroundColor = if (row.entryLabel == "LONG_ENTER") Color(0xFF059669) else Color(0xFFE11D48),
                )
            } else {
                Text(
                    text = "No fresh cross",
                    fontFamily = HtmlSansFont,
                    color = TerminalMuted,
                    fontSize = 11.sp,
                )
            }
        }

        Spacer(Modifier.height(6.dp))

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
private fun TinyStateBadge(tfLabel: String, state: MacdState) {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(5.dp))
            .background(Color(state.badgeHex))
            .padding(horizontal = 6.dp, vertical = 2.dp),
    ) {
        Text(
            text = "$tfLabel:${state.name}",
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
