package com.jiwon.macdmonitor.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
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
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.jiwon.macdmonitor.engine.MacdState
import com.jiwon.macdmonitor.ui.theme.BearBright
import com.jiwon.macdmonitor.ui.theme.BullBright
import com.jiwon.macdmonitor.ui.theme.TerminalAccent
import com.jiwon.macdmonitor.ui.theme.TerminalBg
import com.jiwon.macdmonitor.ui.theme.TerminalBorder
import com.jiwon.macdmonitor.ui.theme.TerminalCard
import com.jiwon.macdmonitor.ui.theme.TerminalMuted
import com.jiwon.macdmonitor.ui.theme.TerminalSurface
import com.jiwon.macdmonitor.ui.theme.TerminalText
import com.jiwon.macdmonitor.ui.theme.WarnAmber

@Composable
fun GuideScreen() {
    var mathExpanded by remember { mutableStateOf(true) }
    var playbookExpanded by remember { mutableStateOf(true) }
    var backtestExpanded by remember { mutableStateOf(false) }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(TerminalBg),
        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item {
            CollapsibleSection(
                title = "Enter / Increase / Decrease / Exit Playbook",
                subtitle = "Layer 0 (1D Gate) + LONG & SHORT 4-action rules",
                expanded = playbookExpanded,
                onToggle = { playbookExpanded = !playbookExpanded },
            ) {
                RuleCard("Layer 0 — 1D Macro Regime Gate", TerminalAccent) {
                    RuleLine("LONG-ONLY (S2, S3)", "1D H > 0 AND 1D ΔH > 0 → Long Enter/Add ON · Short Enter/Add OFF")
                    RuleLine("SHORT-ONLY (S5, S7)", "1D H < 0 AND 1D ΔH < 0 → Short Enter/Add ON · Long Enter/Add OFF")
                    RuleLine("TRANSITION (S1, S4, S6, S8)", "H & ΔH opposite → Reduced size only in direction of 1H H (or stay flat)")
                }
                Spacer(Modifier.height(8.dp))
                RuleCard("LONG Playbook", BullBright) {
                    RuleLine("1. ENTER", "1D LONG-ONLY (or Trans w/ 1H H > 0) · 1H H > 0 or ΔH > 0 · 15m ΔH > 0 · 5m H crosses > 0")
                    RuleLine("2. INCREASE", "Strict 1D LONG-ONLY · 1H H > 0 · 15m crosses H > 0 (or stays H > 0 on dip) + 5m H > 0 & ΔH > 0")
                    RuleLine("3. DECREASE", "15m S4/S8 (H > 0, ΔH < 0) + 5m crosses H < 0 (partial profit trim)")
                    RuleLine("4. EXIT 100%", "15m S5/S7 (H < 0, ΔH < 0) + 5m H < 0 · OR 1H crosses H < 0 · OR hard stop below swing low")
                }
                Spacer(Modifier.height(8.dp))
                RuleCard("SHORT Playbook (Exact Mirror)", BearBright) {
                    RuleLine("1. ENTER", "1D SHORT-ONLY (or Trans w/ 1H H < 0) · 1H H < 0 or ΔH < 0 · 15m ΔH < 0 · 5m H crosses < 0")
                    RuleLine("2. INCREASE", "Strict 1D SHORT-ONLY · 1H H < 0 · 15m crosses H < 0 (or stays H < 0 on bounce) + 5m H < 0 & ΔH < 0")
                    RuleLine("3. DECREASE", "15m S6/S1 (H < 0, ΔH > 0) + 5m crosses H > 0 (or 5m ΔH > 0 if counter-trend to 1D)")
                    RuleLine("4. EXIT 100%", "With-trend: 15m S2/S3 + 5m H > 0 · Counter-trend vs 1D Long-Only: 15m ΔH > 0 + 5m H > 0 · OR 1H H > 0")
                }
                Spacer(Modifier.height(8.dp))
                RuleCard("Clean Flip-Over Property", Color(0xFFA3E635)) {
                    Text(
                        text = "When 1D = LONG-ONLY, the exact completed bar that triggers Counter-Trend SHORT EXIT (15m ΔH > 0 + 5m closed H > 0) is the exact same bar that triggers LONG ENTER.",
                        color = TerminalText,
                        fontSize = 12.sp,
                    )
                }
            }
        }

        item {
            CollapsibleSection(
                title = "Framework Math: S, H, ΔS, ΔH & 8 States",
                subtitle = "Exact MACD(12, 26, 9) derivative identities",
                expanded = mathExpanded,
                onToggle = { mathExpanded = !mathExpanded },
            ) {
                Text(
                    text = "Because S is a 9-period EMA of MACD (α = 0.2) and H = MACD − S:",
                    color = TerminalMuted,
                    fontSize = 12.sp,
                )
                Spacer(Modifier.height(6.dp))
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(8.dp))
                        .background(TerminalCard)
                        .border(1.dp, TerminalBorder, RoundedCornerShape(8.dp))
                        .padding(10.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Text("ΔSₜ = Sₜ − Sₜ₋₁ = (α / (1 − α))·Hₜ = 0.25·Hₜ", color = TerminalAccent, fontFamily = FontFamily.Monospace, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                    Text("Δ²Sₜ = 0.25·ΔHₜ", color = TerminalAccent, fontFamily = FontFamily.Monospace, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                }
                Spacer(Modifier.height(8.dp))
                RuleCard("3 Independent Derivatives", TerminalAccent) {
                    RuleLine("S (Velocity)", "Trend state (smoothed EMA12 − EMA26) · Most lag, cleanest regime filter")
                    RuleLine("H ≡ 4·ΔS (Accel)", "Slope of S (MACD vs Signal) · Medium lag, confirms a real turn")
                    RuleLine("ΔH ≡ 4·Δ²S (Jerk)", "Curvature of S (change in H) · Earliest warning, most whipsaws")
                }
                Spacer(Modifier.height(8.dp))
                RuleCard("All 8 Combinations (S1 → S8)", WarnAmber) {
                    MacdState.entries.forEach { st ->
                        Text(
                            text = "S${st.id} (${st.code}) ${st.title} — ${st.description}",
                            color = Color(st.accentHex),
                            fontSize = 12.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                    }
                }
                Spacer(Modifier.height(8.dp))
                RuleCard("Practical Timing Takeaways", BullBright) {
                    RuleLine("Early Turn (ΔH − → +)", "States S1 or S6 catch earliest entry price, higher whipsaw risk.")
                    RuleLine("Confirmed Turn (H − → +)", "States S2 or S3 wait for S to actually curve up, fewer false starts.")
                    RuleLine("Early vs Full Exit", "Exiting on ΔH (+ → −, S4) locks peaks early; exiting on H (+ → −, S5) lets trends breathe.")
                }
            }
        }

        item {
            CollapsibleSection(
                title = "Backtest Insights (30d / 90d / 365d BTCUSDT)",
                subtitle = "Why 1D + 1H swing + low fees beat 5m churn",
                expanded = backtestExpanded,
                onToggle = { backtestExpanded = !backtestExpanded },
            ) {
                RuleCard("Key Findings (Binance Spot BTCUSDT)", BullBright) {
                    RuleLine("1H Cross (365d @ 4bps)", "+26.62% vs BTC B&H -29.76% · MaxDD 21.0% · Both Long (+10.5%) & Short (+18.9%) positive")
                    RuleLine("1H Pullback (90d @ 4bps)", "+27.48% vs BTC B&H -20.85% · MaxDD 13.1% · 50% Win Rate · PF 1.67")
                    RuleLine("Why 5m Underperforms", "120+ trades/month get eroded by fees; use 5m/15m to place maker limit entries, not overtrade.")
                    RuleLine("Fee Rule", "Standard 10 bps/side spot taker fees erase edge across all variants — target ≤ 2–4 bps maker/perp fees.")
                }
            }
        }
    }
}

@Composable
private fun CollapsibleSection(
    title: String,
    subtitle: String,
    expanded: Boolean,
    onToggle: () -> Unit,
    content: @Composable () -> Unit,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(TerminalSurface)
            .border(1.dp, TerminalBorder, RoundedCornerShape(10.dp)),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clickable(onClick = onToggle)
                .padding(12.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "${if (expanded) "▾" else "▸"} $title",
                    color = TerminalText,
                    fontSize = 14.sp,
                    fontWeight = FontWeight.Bold,
                )
                Text(subtitle, color = TerminalMuted, fontSize = 11.sp)
            }
            Text(
                text = if (expanded) "Hide" else "Show",
                color = TerminalAccent,
                fontSize = 12.sp,
                fontWeight = FontWeight.SemiBold,
            )
        }
        AnimatedVisibility(visible = expanded) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(TerminalBg.copy(alpha = 0.45f))
                    .padding(12.dp),
            ) {
                content()
            }
        }
    }
}

@Composable
private fun RuleCard(
    title: String,
    accent: Color,
    content: @Composable () -> Unit,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(8.dp))
            .background(TerminalCard)
            .border(1.dp, accent.copy(alpha = 0.55f), RoundedCornerShape(8.dp))
            .padding(10.dp),
        verticalArrangement = Arrangement.spacedBy(5.dp),
    ) {
        Text(title, color = accent, fontSize = 13.sp, fontWeight = FontWeight.Bold)
        content()
    }
}

@Composable
private fun RuleLine(head: String, body: String) {
    Text(
        text = "$head: $body",
        color = TerminalText,
        fontSize = 12.sp,
        lineHeight = 16.sp,
    )
}
