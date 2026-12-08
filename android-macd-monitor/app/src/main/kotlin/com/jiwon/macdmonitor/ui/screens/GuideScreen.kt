package com.jiwon.macdmonitor.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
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
import androidx.compose.foundation.layout.width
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
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.jiwon.macdmonitor.engine.MacdState
import com.jiwon.macdmonitor.ui.components.HtmlAccentCard
import com.jiwon.macdmonitor.ui.components.HtmlDetailsDrawer
import com.jiwon.macdmonitor.ui.components.HtmlEqBox
import com.jiwon.macdmonitor.ui.components.appendHtmlCode
import com.jiwon.macdmonitor.ui.theme.BearBorder
import com.jiwon.macdmonitor.ui.theme.BearBright
import com.jiwon.macdmonitor.ui.theme.BullBorder
import com.jiwon.macdmonitor.ui.theme.BullBright
import com.jiwon.macdmonitor.ui.theme.HtmlSansFont
import com.jiwon.macdmonitor.ui.theme.LimeAccent
import com.jiwon.macdmonitor.ui.theme.TealAccent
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

@Composable
fun GuideScreen() {
    var playbookExpanded by remember { mutableStateOf(true) }
    var mathExpanded by remember { mutableStateOf(true) }
    var backtestExpanded by remember { mutableStateOf(false) }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(TerminalBg),
        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(TerminalCard)
                    .border(1.dp, TerminalBorder, RoundedCornerShape(14.dp))
                    .padding(12.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Column(modifier = Modifier.fillMaxWidth()) {
                    Text(
                        text = "Long / Short Playbook & Framework Math",
                        fontFamily = HtmlSansFont,
                        fontSize = 15.5.sp,
                        fontWeight = FontWeight.Bold,
                        color = TerminalText,
                    )
                    Spacer(Modifier.height(2.dp))
                    Text(
                        text = "1D regime · 4H swing · 1H trend · 15m wave · 5m trigger · Completed candles only",
                        fontFamily = HtmlSansFont,
                        fontSize = 11.5.sp,
                        color = TerminalMuted,
                    )
                }
                Box(Modifier.fillMaxWidth().height(1.dp).background(TerminalBorder))

                HtmlDetailsDrawer(
                    title = "Enter / Increase / Decrease / Exit Algorithm",
                    hint = "Expand",
                    expanded = playbookExpanded,
                    onToggle = { playbookExpanded = !playbookExpanded },
                ) {
                    HtmlPlaybookContent()
                }

                HtmlDetailsDrawer(
                    title = "Framework Explanation: Math of S, H, ΔS, ΔH & 8 States",
                    hint = "Expand",
                    expanded = mathExpanded,
                    onToggle = { mathExpanded = !mathExpanded },
                ) {
                    HtmlFrameworkMathContent()
                }

                HtmlDetailsDrawer(
                    title = "Backtest Insights (30d / 90d / 365d BTCUSDT)",
                    hint = "Expand",
                    expanded = backtestExpanded,
                    onToggle = { backtestExpanded = !backtestExpanded },
                ) {
                    HtmlBacktestContent()
                }
            }
        }
    }
}

@Composable
fun HtmlPlaybookContent() {
    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(
            text = buildAnnotatedString {
                append("Complete ")
                withStyle(SpanStyle(fontWeight = FontWeight.Bold, color = TerminalText)) {
                    append("Enter / Increase / Decrease / Exit")
                }
                append(" algorithm across ")
                withStyle(SpanStyle(fontWeight = FontWeight.Bold, color = TerminalText)) { append("1D") }
                append(" (regime) · ")
                withStyle(SpanStyle(fontWeight = FontWeight.Bold, color = TerminalText)) { append("1H") }
                append(" (trend) · ")
                withStyle(SpanStyle(fontWeight = FontWeight.Bold, color = TerminalText)) { append("15m") }
                append(" (wave) · ")
                withStyle(SpanStyle(fontWeight = FontWeight.Bold, color = TerminalText)) { append("5m") }
                append(" (execution). All signals evaluated on ")
                withStyle(SpanStyle(fontWeight = FontWeight.Bold, color = TerminalText)) { append("completed candles") }
                append(" except hard price stops. Recall ")
                appendHtmlCode("ΔS ≡ 0.25·H")
                append(" and ")
                appendHtmlCode("Δ²S ≡ 0.25·ΔH")
                append(".")
            },
            fontFamily = HtmlSansFont,
            fontSize = 11.5.sp,
            lineHeight = 16.sp,
            color = TerminalMuted,
        )

        // Layer 0 — 1D Macro Regime Gate
        HtmlAccentCard(
            accentColor = TerminalAccent,
            backgroundColor = TerminalSurface,
            cornerRadius = 10.dp,
            contentPaddingHorizontal = 10.dp,
            contentPaddingVertical = 10.dp,
        ) {
            Text(
                text = "Layer 0 — 1D Macro Regime Gate (First Filter)",
                fontFamily = HtmlSansFont,
                fontSize = 13.5.sp,
                fontWeight = FontWeight.Bold,
                color = TerminalAccent,
            )
            Spacer(Modifier.height(6.dp))
            DerivTableBox {
                Layer0Row(
                    leftAccent = TealAccent,
                    states = "S2 (−++), S3 (+++)",
                    regime = "LONG-ONLY",
                    regimeColor = Color(0xFF2DD4BF),
                    cond = "1D H > 0 and 1D ΔH > 0",
                    perm = "Long Enter/Increase ON · Short Enter/Increase OFF (or tiny tactical scalp only)",
                )
                TableDivider()
                Layer0Row(
                    leftAccent = BearBorder,
                    states = "S5 (+−−), S7 (−−−)",
                    regime = "SHORT-ONLY",
                    regimeColor = BearBright,
                    cond = "1D H < 0 and 1D ΔH < 0",
                    perm = "Short Enter/Increase ON · Long Enter/Increase OFF (or tiny tactical scalp only)",
                )
                TableDivider()
                Layer0Row(
                    leftAccent = WarnAmber,
                    states = "S1, S4, S6, S8",
                    regime = "TRANSITION",
                    regimeColor = WarnGold,
                    cond = "1D H and 1D ΔH opposite signs",
                    perm = "Both allowed at reduced size, only in direction of 1H H",
                )
            }
        }

        // LONG Playbook
        HtmlAccentCard(
            accentColor = BullBorder,
            backgroundColor = TerminalSurface,
            cornerRadius = 10.dp,
            contentPaddingHorizontal = 10.dp,
            contentPaddingVertical = 10.dp,
        ) {
            Text(
                text = "LONG Playbook",
                fontFamily = HtmlSansFont,
                fontSize = 13.5.sp,
                fontWeight = FontWeight.Bold,
                color = BullBright,
            )
            Spacer(Modifier.height(6.dp))
            DerivTableBox {
                PlaybookActionRow(
                    action = "1. ENTER",
                    sub = "(initial tranche)",
                    rules = listOf(
                        "1D" to "LONG-ONLY (or Transition w/ 1H H > 0)",
                        "1H" to "H > 0 (or ΔH > 0 turning up)",
                        "15m" to "ΔH > 0 (S6/S1 bottoming, or S2/S3)",
                        "5m" to "H crosses 0 upward (H[t−1] ≤ 0 < H[t])",
                    ),
                    note = "Waits for 15m to stop bleeding + 5m confirmation (filters weak 1-bar 5m ΔH head-fakes).",
                )
                TableDivider()
                PlaybookActionRow(
                    action = "2. INCREASE",
                    sub = "(add / pyramid)",
                    rules = listOf(
                        "1D" to "LONG-ONLY (strict)",
                        "1H" to "H > 0 (ideally ΔH > 0)",
                        "15m" to "A) H crosses > 0 w/ ΔH > 0 (S2/S3), OR B) stays H > 0 on dip",
                        "5m" to "A) H > 0 & ΔH > 0, OR B) dips H < 0 then re-crosses H > 0",
                    ),
                    note = "Add only into strength. Blocked if 15m ΔH < 0 or 5m falling — never average down.",
                )
                TableDivider()
                PlaybookActionRow(
                    action = "3. DECREASE",
                    sub = "(partial trim)",
                    rules = listOf(
                        "1D / 1H" to "Any (optional early trim if 1H ΔH < 0, S4/S8)",
                        "15m" to "H > 0 & ΔH < 0 (S4/S8 cooling)",
                        "5m" to "H crosses 0 downward (enters S5/S7)",
                    ),
                    note = "Locks profit when 15m wave loses steam and 5m rolls over.",
                )
                TableDivider()
                PlaybookActionRow(
                    action = "4. EXIT",
                    sub = "(close 100%)",
                    rules = listOf(
                        "1H" to "Immediate exit if 1H H crosses < 0 (S5/S7)",
                        "15m" to "H < 0 & ΔH < 0 (S5/S7 confirmed breakdown)",
                        "5m" to "H < 0 (confirmed)",
                    ),
                    note = "Faster exit if counter-trend to 1D: exit on 15m ΔH < 0 + 5m H < 0. Plus hard stop below swing low.",
                )
            }
        }

        // SHORT Playbook
        HtmlAccentCard(
            accentColor = BearBorder,
            backgroundColor = TerminalSurface,
            cornerRadius = 10.dp,
            contentPaddingHorizontal = 10.dp,
            contentPaddingVertical = 10.dp,
        ) {
            Text(
                text = buildAnnotatedString {
                    append("SHORT Playbook ")
                    withStyle(SpanStyle(fontWeight = FontWeight.Normal, fontStyle = FontStyle.Italic)) {
                        append("(exact mirror)")
                    }
                },
                fontFamily = HtmlSansFont,
                fontSize = 13.5.sp,
                fontWeight = FontWeight.Bold,
                color = BearBright,
            )
            Spacer(Modifier.height(6.dp))
            DerivTableBox {
                PlaybookActionRow(
                    action = "1. ENTER",
                    sub = "(initial tranche)",
                    rules = listOf(
                        "1D" to "SHORT-ONLY (or Transition w/ 1H H < 0)",
                        "1H" to "H < 0 (or ΔH < 0 turning down)",
                        "15m" to "ΔH < 0 (S4/S8 topping, or S5/S7)",
                        "5m" to "H crosses 0 downward (H[t−1] ≥ 0 > H[t])",
                    ),
                    note = "Blocked in 1D LONG-ONLY. When enabled, the short trend filter also blocks entries and SELL alerts when either price lookback is up.",
                )
                TableDivider()
                PlaybookActionRow(
                    action = "2. INCREASE",
                    sub = "(add / pyramid)",
                    rules = listOf(
                        "1D" to "SHORT-ONLY (strict)",
                        "1H" to "H < 0 (ideally ΔH < 0)",
                        "15m" to "A) H crosses < 0 w/ ΔH < 0 (S5/S7), OR B) stays H < 0 on bounce",
                        "5m" to "A) H < 0 & ΔH < 0, OR B) bounces H > 0 then re-crosses H < 0",
                    ),
                    note = "Requires 1D SHORT-ONLY and a passing short trend filter when enabled.",
                )
                TableDivider()
                PlaybookActionRow(
                    action = "3. DECREASE",
                    sub = "(partial trim)",
                    rules = listOf(
                        "1D / 1H" to "Any (optional early trim if 1H ΔH > 0, S6/S1)",
                        "15m" to "H < 0 & ΔH > 0 (S6/S1 exhausting)",
                        "5m" to "H crosses 0 upward (or ΔH > 0 if counter-trend to 1D)",
                    ),
                    note = "Locks profit as soon as downside stalls. Counter-trend: trim on 15m ΔH > 0 + 5m ΔH > 0.",
                )
                TableDivider()
                PlaybookActionRow(
                    action = "4. EXIT",
                    sub = "(close 100%)",
                    rules = listOf(
                        "1H" to "Immediate exit if 1H H crosses > 0 (S2/S3) — or 1H ΔH turns + (counter-trend)",
                        "15m" to "With-trend: S2/S3 (H > 0, ΔH > 0) · Counter-trend vs 1D Long-Only: ΔH > 0 (S6/S1)",
                        "5m" to "H > 0 (closed candle)",
                    ),
                    note = "Don't wait for full 15m H > 0 when shorting against a bullish 1D. Plus hard stop above swing high.",
                )
            }
        }

        // Clean Flip-Over Property
        HtmlAccentCard(
            accentColor = LimeAccent,
            backgroundColor = TerminalSurface,
            cornerRadius = 10.dp,
            contentPaddingHorizontal = 10.dp,
            contentPaddingVertical = 10.dp,
        ) {
            Text(
                text = "Clean Flip-Over Property",
                fontFamily = HtmlSansFont,
                fontSize = 13.5.sp,
                fontWeight = FontWeight.Bold,
                color = LimeAccent,
            )
            Spacer(Modifier.height(4.dp))
            Text(
                text = buildAnnotatedString {
                    append("When ")
                    withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append("1D = LONG-ONLY") }
                    append(", the exact completed bar that triggers ")
                    withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append("Counter-Trend SHORT EXIT") }
                    append(" (")
                    appendHtmlCode("15m ΔH > 0")
                    append(" + ")
                    appendHtmlCode("5m")
                    append(" closes ")
                    appendHtmlCode("H > 0")
                    append(") is the ")
                    withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append("exact same bar") }
                    append(" that triggers ")
                    withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append("LONG ENTER") }
                    append(" — zero dead-zone ambiguity.")
                },
                fontFamily = HtmlSansFont,
                fontSize = 12.sp,
                lineHeight = 17.sp,
                color = TerminalText,
            )
        }
    }
}

@Composable
fun HtmlFrameworkMathContent() {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        GuideSectionTitle("1. The Exact Relationship Between S, H, ΔS, and ΔH")
        Text(
            text = buildAnnotatedString {
                append("Because the signal line ")
                appendHtmlCode("S")
                append(" is a 9-period EMA of MACD (")
                appendHtmlCode("α = 2 / (9 + 1) = 0.2")
                append(") and ")
                appendHtmlCode("Hₜ = MACDₜ − Sₜ")
                append(":")
            },
            fontFamily = HtmlSansFont,
            fontSize = 12.sp,
            lineHeight = 17.sp,
            color = TerminalText,
        )
        HtmlEqBox("ΔSₜ = Sₜ − Sₜ₋₁ = (α / (1 − α))·Hₜ = 0.25·Hₜ")
        HtmlEqBox("Δ²Sₜ = 0.25·ΔHₜ")

        Text(
            text = buildAnnotatedString {
                append("• ")
                withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append("ΔS (+ / −) is always identical to H (+ / −).") }
                append(" H > 0 literally means S is rising; H crossing 0 is the exact bar S bottoms or tops.")
            },
            fontFamily = HtmlSansFont,
            fontSize = 12.sp,
            lineHeight = 17.sp,
            color = TerminalText,
        )
        Text(
            text = buildAnnotatedString {
                append("• ")
                withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append("Δ²S (+ / −) is always identical to ΔH (+ / −).") }
                append(" ΔH > 0 literally means S is curving upward.")
            },
            fontFamily = HtmlSansFont,
            fontSize = 12.sp,
            lineHeight = 17.sp,
            color = TerminalText,
        )

        DerivTableBox {
            DerivRow(
                signal = "S",
                role = "Trend state / velocity (smoothed EMA12 − EMA26)",
                pos = "Established uptrend",
                neg = "Established downtrend",
                lag = "Most lag, cleanest regime filter",
            )
            TableDivider()
            DerivRow(
                signal = "H (≡ 4·ΔS)",
                role = "Trend acceleration (MACD vs. Signal; slope of S)",
                pos = "Bullish push / turning up",
                neg = "Bearish push / pulling back",
                lag = "Medium lag, confirms a real turn",
            )
            TableDivider()
            DerivRow(
                signal = "ΔH (≡ 4·Δ²S)",
                role = "Jerk / inflection (change in H; curvature of S)",
                pos = "Bullish force strengthening / selling easing",
                neg = "Bullish force fading / selling intensifying",
                lag = "Earliest signal, most whipsaws",
            )
        }

        GuideSectionTitle("2. All 8 Combinations (S, H, ΔH) and Trend Meaning")
        DerivTableBox {
            MacdState.entries.forEachIndexed { idx, st ->
                if (idx > 0) TableDivider()
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(IntrinsicSize.Min),
                ) {
                    Box(
                        modifier = Modifier
                            .fillMaxHeight()
                            .width(3.dp)
                            .background(Color(st.accentHex)),
                    )
                    Row(
                        modifier = Modifier
                            .weight(1f)
                            .padding(horizontal = 8.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Text(
                            text = "${st.id}",
                            fontFamily = HtmlSansFont,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.Bold,
                            color = Color(st.accentHex),
                            modifier = Modifier.width(14.dp),
                            textAlign = TextAlign.Center,
                        )
                        Text(
                            text = st.code,
                            fontFamily = HtmlSansFont,
                            fontSize = 11.5.sp,
                            fontWeight = FontWeight.Bold,
                            color = TerminalText,
                            modifier = Modifier.width(28.dp),
                            textAlign = TextAlign.Center,
                        )
                        Text(
                            text = buildAnnotatedString {
                                withStyle(SpanStyle(fontWeight = FontWeight.Bold, color = TerminalText)) {
                                    append(st.title)
                                }
                                withStyle(SpanStyle(color = TerminalMuted)) {
                                    append(" — ${st.description}")
                                }
                            },
                            fontFamily = HtmlSansFont,
                            fontSize = 11.5.sp,
                            lineHeight = 15.sp,
                            modifier = Modifier.weight(1f),
                        )
                    }
                }
            }
        }

        GuideSectionTitle("3. Practical Takeaway for Your Algorithm")
        BulletLine(
            lead = "Regime / Direction (S + H):",
            body = "When 1D is in State 2 (S−, H+, ΔH+), the downtrend hasn't flipped S > 0 yet — it's an early reversal, so stay long-only and avoid fighting it with shorts.",
        )
        BulletLine(
            lead = "Early Turn (ΔH − → +, S1/S6):",
            body = "Catches the earliest turn (better entry price, higher whipsaw risk).",
        )
        BulletLine(
            lead = "Confirmed Turn (H − → +, S2/S3):",
            body = "Waits for S to actually curve up — gives up some entry price for fewer false starts.",
        )
        BulletLine(
            lead = "Early vs. Full Exit:",
            body = "Exiting on ΔH (+ → −, S4) exits early near peaks; exiting on H (+ → −, S5) gives the trend room to breathe.",
        )
    }
}

@Composable
private fun HtmlBacktestContent() {
    HtmlAccentCard(
        accentColor = BullBorder,
        backgroundColor = TerminalCard,
        cornerRadius = 9.dp,
        contentPaddingHorizontal = 10.dp,
        contentPaddingVertical = 9.dp,
    ) {
        Text(
            text = "Historical Backtest Summary (Spot BTCUSDT · 30d / 90d / 365d)",
            fontFamily = HtmlSansFont,
            fontSize = 12.5.sp,
            fontWeight = FontWeight.Bold,
            color = BullBright,
        )
        Spacer(Modifier.height(6.dp))
        Text("These historical runs used the original rules, before the short trend filter.", color = TerminalMuted, fontSize = 11.sp)
        BulletLine("1H Cross (365d @ 4bps):", "+26.62% vs BTC B&H −29.76% · MaxDD 21.0% · Both Long (+10.5%) & Short (+18.9%) positive.")
        BulletLine("1H Pullback (90d @ 4bps):", "+27.48% vs BTC B&H −20.85% · MaxDD 13.1% · 50% Win Rate · PF 1.67.")
        BulletLine("Why 5m Underperforms:", "120+ trades/month get eroded by fees (−12.6% over 30d); use 5m/15m for maker limit timing, not overtrading.")
        BulletLine("Fee Rule:", "Standard 10 bps/side spot taker fees erase edge across all variants — target ≤ 2–4 bps maker/perp fees.")
        Spacer(Modifier.height(6.dp))
        Text(
            text = "For educational & technical research purposes only — not financial advice. Past backtest performance does not guarantee future results.",
            fontFamily = HtmlSansFont,
            fontSize = 10.5.sp,
            lineHeight = 14.sp,
            color = TerminalMuted,
        )
    }
}

@Composable
private fun GuideSectionTitle(text: String) {
    Text(
        text = text,
        fontFamily = HtmlSansFont,
        fontSize = 12.5.sp,
        fontWeight = FontWeight.Bold,
        color = TerminalAccent,
        modifier = Modifier.padding(top = 4.dp),
    )
}

@Composable
private fun DerivTableBox(content: @Composable () -> Unit) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(8.dp))
            .background(TerminalCard)
            .border(1.dp, TerminalBorder, RoundedCornerShape(8.dp)),
    ) {
        content()
    }
}

@Composable
private fun TableDivider() {
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .height(1.dp)
            .background(TerminalRowDivider),
    )
}

@Composable
private fun Layer0Row(
    leftAccent: Color,
    states: String,
    regime: String,
    regimeColor: Color,
    cond: String,
    perm: String,
) {
    Row(modifier = Modifier.fillMaxWidth().height(IntrinsicSize.Min)) {
        Box(modifier = Modifier.fillMaxHeight().width(3.dp).background(leftAccent))
        Column(
            modifier = Modifier
                .weight(1f)
                .padding(horizontal = 9.dp, vertical = 7.dp),
            verticalArrangement = Arrangement.spacedBy(2.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(states, fontFamily = HtmlSansFont, fontSize = 12.sp, fontWeight = FontWeight.Bold, color = TerminalText)
                Text(regime, fontFamily = HtmlSansFont, fontSize = 11.5.sp, fontWeight = FontWeight.Bold, color = regimeColor)
            }
            Text(cond, fontFamily = HtmlSansFont, fontSize = 11.sp, color = TerminalAccent)
            Text(perm, fontFamily = HtmlSansFont, fontSize = 11.5.sp, lineHeight = 15.sp, color = TerminalMuted)
        }
    }
}

@Composable
private fun PlaybookActionRow(
    action: String,
    sub: String,
    rules: List<Pair<String, String>>,
    note: String,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 9.dp, vertical = 7.dp),
        verticalArrangement = Arrangement.spacedBy(3.dp),
    ) {
        Row(
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(action, fontFamily = HtmlSansFont, fontSize = 12.sp, fontWeight = FontWeight.Bold, color = TerminalText)
            Text(sub, fontFamily = HtmlSansFont, fontSize = 11.sp, color = TerminalMuted)
        }
        rules.forEach { (tf, desc) ->
            Text(
                text = buildAnnotatedString {
                    appendHtmlCode(tf)
                    append("  ")
                    append(desc)
                },
                fontFamily = HtmlSansFont,
                fontSize = 11.5.sp,
                lineHeight = 15.5.sp,
                color = TerminalText,
            )
        }
        Text(
            text = note,
            fontFamily = HtmlSansFont,
            fontSize = 11.sp,
            lineHeight = 15.sp,
            color = TerminalMuted,
        )
    }
}

@Composable
private fun DerivRow(
    signal: String,
    role: String,
    pos: String,
    neg: String,
    lag: String,
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 9.dp, vertical = 7.dp),
        verticalArrangement = Arrangement.spacedBy(2.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(signal, fontFamily = HtmlSansFont, fontSize = 12.sp, fontWeight = FontWeight.Bold, color = TerminalAccent)
            Text(lag, fontFamily = HtmlSansFont, fontSize = 10.5.sp, color = TerminalMuted)
        }
        Text(role, fontFamily = HtmlSansFont, fontSize = 11.5.sp, color = TerminalText)
        Text(
            text = "+ $pos  ·  − $neg",
            fontFamily = HtmlSansFont,
            fontSize = 11.sp,
            color = TerminalMuted,
        )
    }
}

@Composable
private fun BulletLine(lead: String, body: String) {
    Text(
        text = buildAnnotatedString {
            append("• ")
            withStyle(SpanStyle(fontWeight = FontWeight.Bold, color = TerminalText)) { append(lead) }
            append(" ")
            withStyle(SpanStyle(color = TerminalMuted)) { append(body) }
        },
        fontFamily = HtmlSansFont,
        fontSize = 11.5.sp,
        lineHeight = 16.sp,
        modifier = Modifier.padding(vertical = 1.dp),
    )
}
