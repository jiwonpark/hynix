package com.jiwon.macdmonitor.ui.screens

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.jiwon.macdmonitor.BuildConfig
import com.jiwon.macdmonitor.engine.EmaTrendGateConfig
import com.jiwon.macdmonitor.engine.MacdState
import com.jiwon.macdmonitor.engine.MacroEmaBias
import com.jiwon.macdmonitor.engine.PlaybookRouter
import com.jiwon.macdmonitor.engine.Timeframe
import com.jiwon.macdmonitor.engine.UnanimousAlignment
import com.jiwon.macdmonitor.monitor.SignalCheckWorker
import com.jiwon.macdmonitor.ui.MacdUiState
import com.jiwon.macdmonitor.ui.components.HtmlAccentCard
import com.jiwon.macdmonitor.ui.components.HtmlButton
import com.jiwon.macdmonitor.ui.components.HtmlToggleGroup
import com.jiwon.macdmonitor.ui.theme.BearBright
import com.jiwon.macdmonitor.ui.theme.BearRed
import com.jiwon.macdmonitor.ui.theme.BullBright
import com.jiwon.macdmonitor.ui.theme.BullGreen
import com.jiwon.macdmonitor.ui.theme.HtmlMonoFont
import com.jiwon.macdmonitor.ui.theme.HtmlSansFont
import com.jiwon.macdmonitor.ui.theme.TerminalAccent
import com.jiwon.macdmonitor.ui.theme.TerminalBg
import com.jiwon.macdmonitor.ui.theme.TerminalBorder
import com.jiwon.macdmonitor.ui.theme.TerminalCard
import com.jiwon.macdmonitor.ui.theme.TerminalMuted
import com.jiwon.macdmonitor.ui.theme.TerminalSurface
import com.jiwon.macdmonitor.ui.theme.TerminalText
import com.jiwon.macdmonitor.ui.theme.WarnAmber
import com.jiwon.macdmonitor.ui.theme.WarnGold

private const val PRIVACY_POLICY_URL = "https://control.jiwonova.com/macd-8-state/privacy.html"
private val ALIGNMENT_SYMBOLS = listOf("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT")
private val EMA_GATE_PRESETS = listOf(Pair(20, 50), Pair(50, 100), Pair(50, 200))

@Composable
fun AlertsScreen(
    uiState: MacdUiState,
    onSelectSymbol: (String) -> Unit,
    onToggleUnanimous: (Boolean) -> Unit,
    onToggleIncludeForming: (Boolean) -> Unit,
    onSelectMinimumSpan: (Timeframe) -> Unit,
    onToggleAlignmentTimeframe: (Timeframe) -> Unit,
    onToggleAlignmentBuyState: (MacdState) -> Unit,
    onToggleAlignmentSellState: (MacdState) -> Unit,
    onToggleEmaTrendGate: (Boolean) -> Unit,
    onUpdateEmaTrendPeriods: (Int, Int) -> Unit,
    onResetAlignmentCandidates: () -> Unit,
    onTestAlignmentTone: (Boolean) -> Unit,
    onToggleBackground: (Boolean) -> Unit,
    onSelectInterval: (Int) -> Unit,
    onSavePriceLevels: (Double?, Double?) -> Unit,
    onSendTestAlert: () -> Unit,
    onRunManualBgCheck: () -> Unit,
    onEnableNotifications: () -> Unit,
    onOpenBatterySettings: () -> Unit,
    onOpenExactAlarmSettings: () -> Unit,
    onPermissionUpdated: () -> Unit,
) {
    val context = LocalContext.current
    var invInput by remember(uiState.config.invalidationHigh) {
        mutableStateOf(uiState.config.invalidationHigh?.toString() ?: "")
    }
    var supInput by remember(uiState.config.supportLow) {
        mutableStateOf(uiState.config.supportLow?.toString() ?: "")
    }
    var emaFastInput by remember(uiState.config.emaTrendFastPeriod) {
        mutableStateOf(uiState.config.emaTrendFastPeriod.toString())
    }
    var emaSlowInput by remember(uiState.config.emaTrendSlowPeriod) {
        mutableStateOf(uiState.config.emaTrendSlowPeriod.toString())
    }
    var emaErrorText by remember { mutableStateOf<String?>(null) }
    var savedBanner by remember { mutableStateOf<String?>(null) }
    var pendingPermAction by remember { mutableStateOf<(() -> Unit)?>(null) }

    val notifPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted ->
        onPermissionUpdated()
        if (granted) {
            pendingPermAction?.invoke()
        }
        pendingPermAction = null
    }

    fun runWithNotifPermission(action: () -> Unit) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val ok = ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED
            if (!ok) {
                pendingPermAction = action
                notifPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                return
            }
        }
        if (!SignalCheckWorker.canPostNotifications(context)) {
            onEnableNotifications()
            return
        }
        action()
    }

    fun requestOrToggle(enable: Boolean) {
        if (!enable) {
            onToggleBackground(false)
            return
        }
        runWithNotifPermission { onToggleBackground(true) }
    }

    val intervalLabel = when {
        uiState.config.backgroundIntervalMinutes >= 60 -> "1H"
        uiState.config.backgroundIntervalMinutes >= 15 -> "15m"
        else -> "5m close"
    }
    val candidates = uiState.config.alignmentCandidates
    val requiredSpans = uiState.config.requiredAlignmentSpans
    val emaGate = uiState.config.emaTrendGate
    val closedEma = uiState.closedEmaTrend
    val missingRequiredWeek = Timeframe.W1 in requiredSpans &&
        uiState.bundle?.snapshots?.containsKey(Timeframe.W1) == false
    val closedAlign = uiState.bundle?.snapshots?.let { snapshots ->
        PlaybookRouter.evaluateNarrowestAlignment(
            statesByTf = snapshots.mapValues { it.value.closed.state },
            candidates = candidates,
            minimumMatches = requiredSpans.size,
            emaGate = emaGate,
            emaTrend = closedEma,
        )
    }
    val formingAlign = uiState.bundle?.snapshots?.let { snapshots ->
        PlaybookRouter.evaluateNarrowestAlignment(
            statesByTf = snapshots.mapValues { it.value.forming.state },
            candidates = candidates,
            minimumMatches = requiredSpans.size,
            emaGate = emaGate,
            emaTrend = closedEma ?: uiState.formingEmaTrend,
        )
    }
    val isDefaultCandidates = uiState.config.minimumAlignmentSpan == Timeframe.M5 &&
        uiState.config.alignmentTimeframes == PlaybookRouter.DEFAULT_ALIGNMENT_TIMEFRAMES &&
        uiState.config.alignmentBuyStates == PlaybookRouter.BUY_STATES &&
        uiState.config.alignmentSellStates == PlaybookRouter.SELL_STATES &&
        !uiState.config.emaTrendGateEnabled &&
        uiState.config.emaTrendFastPeriod == EmaTrendGateConfig.DEFAULT_FAST_PERIOD &&
        uiState.config.emaTrendSlowPeriod == EmaTrendGateConfig.DEFAULT_SLOW_PERIOD

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(TerminalBg),
        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 8.dp),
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
                        text = "Background Alerts & Price Guardrails",
                        fontFamily = HtmlSansFont,
                        color = TerminalText,
                        fontSize = 15.5.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Spacer(Modifier.height(2.dp))
                    Text(
                        text = "5m candle-close checks + 15m WorkManager backup · Read-only public data · Zero API keys",
                        fontFamily = HtmlSansFont,
                        color = TerminalMuted,
                        fontSize = 11.5.sp,
                    )
                }
                Box(Modifier.fillMaxWidth().height(1.dp).background(TerminalBorder))

                // Delivery Health & Diagnostics Card
                val healthAccent = when {
                    !uiState.notificationsAllowed -> BearBright
                    !uiState.config.isAnyBackgroundAlertEnabled -> TerminalMuted
                    !uiState.batteryUnrestricted || !uiState.exactAlarmsAllowed -> WarnAmber
                    else -> BullBright
                }
                HtmlAccentCard(
                    accentColor = healthAccent,
                    backgroundColor = TerminalSurface,
                    cornerRadius = 10.dp,
                    contentPaddingHorizontal = 12.dp,
                    contentPaddingVertical = 10.dp,
                ) {
                    Text(
                        text = "Alert Delivery Health",
                        fontFamily = HtmlSansFont,
                        color = TerminalText,
                        fontSize = 13.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Spacer(Modifier.height(6.dp))

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "Notifications",
                                fontFamily = HtmlSansFont,
                                color = TerminalMuted,
                                fontSize = 11.sp,
                            )
                            Text(
                                text = if (uiState.notificationsAllowed) "ALLOWED ✓" else "BLOCKED ✗ (alerts cannot ring)",
                                fontFamily = HtmlMonoFont,
                                color = if (uiState.notificationsAllowed) BullBright else BearBright,
                                fontSize = 11.5.sp,
                                fontWeight = FontWeight.Bold,
                            )
                        }
                        if (!uiState.notificationsAllowed) {
                            Spacer(Modifier.width(8.dp))
                            HtmlButton(
                                label = "Allow",
                                backgroundColor = BearRed,
                                textColor = Color.White,
                                onClick = onEnableNotifications,
                            )
                        }
                    }

                    Spacer(Modifier.height(6.dp))

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = if (uiState.exactAlarmsAllowed) "Precise alarms allowed"
                                else "Precise alarms OFF · checks may be delayed",
                            color = if (uiState.exactAlarmsAllowed) BullBright else WarnGold,
                            fontSize = 11.sp,
                        )
                        if (!uiState.exactAlarmsAllowed) {
                            HtmlButton(label = "Allow alarms", onClick = onOpenExactAlarmSettings)
                        }
                    }
                    Text(
                        text = "Screen-off delivery needs precise alarms and unrestricted battery access. Android can still defer checks in deep idle.",
                        color = TerminalMuted, fontSize = 11.sp,
                    )
                    Spacer(Modifier.height(6.dp))

                    val engineText = when {
                        !uiState.config.isAnyBackgroundAlertEnabled -> "PAUSED (turn on an alert below)"
                        uiState.config.shouldUseFiveMinuteAlarm -> {
                            val nextStr = uiState.nextAlarmMs?.let { SignalCheckWorker.formatEpochLocal(it) } ?: "pending"
                            "${if (uiState.exactAlarmsAllowed) "EXACT" else "DELAYED · inexact"} · 5m alarm + 15m backup (scheduled $nextStr)"
                        }
                        else -> "ARMED · Every $intervalLabel (WorkManager)"
                    }
                    Text(
                        text = "Background Engine",
                        fontFamily = HtmlSansFont,
                        color = TerminalMuted,
                        fontSize = 11.sp,
                    )
                    Text(
                        text = engineText,
                        fontFamily = HtmlMonoFont,
                        color = if (uiState.config.isAnyBackgroundAlertEnabled) TerminalAccent else TerminalMuted,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.SemiBold,
                    )

                    Spacer(Modifier.height(4.dp))
                    val lastCheckStr = if (uiState.config.lastBgCheckMs > 0L) {
                        val t = SignalCheckWorker.formatEpochLocal(uiState.config.lastBgCheckMs)
                        val src = uiState.config.lastBgCheckSource.ifBlank { "bg" }
                        val err = uiState.config.lastBgError?.let { " · ERR: $it" } ?: " · OK"
                        "Last check: $t via $src$err"
                    } else {
                        "Last check: awaiting next 5m candle close"
                    }
                    Text(
                        text = lastCheckStr,
                        fontFamily = HtmlMonoFont,
                        color = if (uiState.config.lastBgError != null) BearBright else TerminalMuted,
                        fontSize = 10.5.sp,
                    )

                    Spacer(Modifier.height(6.dp))

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "Battery Mode (Screen-Off Delivery)",
                                fontFamily = HtmlSansFont,
                                color = TerminalMuted,
                                fontSize = 11.sp,
                            )
                            Text(
                                text = if (uiState.batteryUnrestricted) {
                                    "Unrestricted ✓ (on-time 5m wakes)"
                                } else {
                                    "Optimized · Set Battery → Unrestricted to allow screen-off network checks"
                                },
                                fontFamily = HtmlSansFont,
                                color = if (uiState.batteryUnrestricted) BullBright else WarnGold,
                                fontSize = 11.sp,
                                lineHeight = 14.5.sp,
                                fontWeight = FontWeight.SemiBold,
                            )
                        }
                        if (!uiState.batteryUnrestricted) {
                            Spacer(Modifier.width(8.dp))
                            HtmlButton(
                                label = "Battery",
                                backgroundColor = WarnAmber.copy(alpha = 0.22f),
                                textColor = WarnGold,
                                onClick = onOpenBatterySettings,
                            )
                        }
                    }

                    Spacer(Modifier.height(8.dp))
                    HtmlButton(
                        label = if (uiState.isRunningManualBgCheck) "Running Background Check..." else "Run Background Check Now",
                        textColor = TerminalAccent,
                        backgroundColor = TerminalCard,
                        modifier = Modifier.fillMaxWidth(),
                        onClick = {
                            if (!uiState.isRunningManualBgCheck) {
                                runWithNotifPermission { onRunManualBgCheck() }
                            }
                        },
                    )
                }

                // Multi-TF Progressive Buy / Sell Chimes & Candidate Selector Card
                val alignAccent = when (closedAlign?.alignment) {
                    UnanimousAlignment.ALL_BUY -> BullBright
                    UnanimousAlignment.ALL_SELL -> BearBright
                    else -> BullGreen
                }
                HtmlAccentCard(
                    accentColor = alignAccent,
                    backgroundColor = TerminalSurface,
                    cornerRadius = 10.dp,
                    contentPaddingHorizontal = 12.dp,
                    contentPaddingVertical = 10.dp,
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "Progressive Buy / Sell Chimes",
                                fontFamily = HtmlSansFont,
                                color = TerminalText,
                                fontSize = 13.5.sp,
                                fontWeight = FontWeight.Bold,
                            )
                            Spacer(Modifier.height(2.dp))
                            Text(
                                text = "Chimes start at 5m and require agreement through the minimum span. Each additional matching span adds a note.",
                                fontFamily = HtmlSansFont,
                                color = TerminalMuted,
                                fontSize = 11.5.sp,
                                lineHeight = 15.5.sp,
                            )
                        }
                        Switch(
                            checked = uiState.config.unanimousAlertEnabled,
                            onCheckedChange = { enable ->
                                if (enable) {
                                    runWithNotifPermission { onToggleUnanimous(true) }
                                } else {
                                    onToggleUnanimous(false)
                                }
                            },
                            colors = SwitchDefaults.colors(
                                checkedThumbColor = Color.White,
                                checkedTrackColor = BullGreen,
                                uncheckedTrackColor = TerminalCard,
                            ),
                        )
                    }

                    Spacer(Modifier.height(8.dp))

                    // Candidate 1: Monitored Symbol
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = "Symbol",
                            fontFamily = HtmlSansFont,
                            color = TerminalMuted,
                            fontSize = 11.5.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                        HtmlToggleGroup(
                            options = ALIGNMENT_SYMBOLS,
                            selected = uiState.config.symbol,
                            labelOf = { it.removeSuffix("USDT") },
                            onSelect = onSelectSymbol,
                        )
                    }

                    Spacer(Modifier.height(8.dp))

                    Text(
                        text = "Minimum matching span",
                        fontFamily = HtmlSansFont,
                        color = TerminalText,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Spacer(Modifier.height(5.dp))
                    HtmlToggleGroup(
                        options = Timeframe.entries.reversed(),
                        selected = uiState.config.minimumAlignmentSpan,
                        labelOf = { it.label },
                        onSelect = onSelectMinimumSpan,
                    )
                    Spacer(Modifier.height(4.dp))
                    Text(
                        text = "Requires ${requiredSpans.joinToString(" + ") { it.label }} in the same direction.",
                        fontFamily = HtmlSansFont,
                        color = TerminalMuted,
                        fontSize = 11.5.sp,
                    )
                    Spacer(Modifier.height(8.dp))

                    // Required spans are pinned. Wider spans can extend the chime.
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = "Chime spans (${candidates.orderedTimeframes.size} selected)",
                            fontFamily = HtmlSansFont,
                            color = TerminalMuted,
                            fontSize = 11.5.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                        if (!isDefaultCandidates) {
                            Text(
                                text = "Reset Defaults",
                                fontFamily = HtmlSansFont,
                                color = TerminalAccent,
                                fontSize = 11.sp,
                                fontWeight = FontWeight.Bold,
                                modifier = Modifier
                                    .clip(RoundedCornerShape(6.dp))
                                    .clickable { onResetAlignmentCandidates() }
                                    .padding(horizontal = 6.dp, vertical = 2.dp),
                            )
                        }
                    }
                    Spacer(Modifier.height(5.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(5.dp),
                    ) {
                        Timeframe.entries.forEach { tf ->
                            val required = tf in requiredSpans
                            CandidateChip(
                                primary = tf.label,
                                secondary = if (required) "Required" else tf.role,
                                selected = tf in candidates.timeframes,
                                activeBorder = TerminalAccent,
                                activeBg = TerminalAccent.copy(alpha = 0.20f),
                                activeText = TerminalAccent,
                                modifier = Modifier.weight(1f),
                                enabled = !required,
                                onClick = { onToggleAlignmentTimeframe(tf) },
                            )
                        }
                    }

                    Spacer(Modifier.height(8.dp))

                    // Candidate 3: BUY States (S1..S8)
                    Text(
                        text = "BUY Candidate States (${candidates.buyStatesLabel})",
                        fontFamily = HtmlSansFont,
                        color = BullBright,
                        fontSize = 11.5.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Spacer(Modifier.height(5.dp))
                    StateCandidateGrid(
                        selectedStates = uiState.config.alignmentBuyStates,
                        onToggleState = onToggleAlignmentBuyState,
                    )

                    Spacer(Modifier.height(8.dp))

                    // Candidate 4: SELL States (S1..S8)
                    Text(
                        text = "SELL Candidate States (${candidates.sellStatesLabel})",
                        fontFamily = HtmlSansFont,
                        color = BearBright,
                        fontSize = 11.5.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                    Spacer(Modifier.height(5.dp))
                    StateCandidateGrid(
                        selectedStates = uiState.config.alignmentSellStates,
                        onToggleState = onToggleAlignmentSellState,
                    )

                    Spacer(Modifier.height(8.dp))

                    // Trigger Mode (Closed Only vs Closed + Forming)
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = "Trigger Mode",
                            fontFamily = HtmlSansFont,
                            color = TerminalMuted,
                            fontSize = 11.5.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                        HtmlToggleGroup(
                            options = listOf(false, true),
                            selected = uiState.config.unanimousIncludeForming,
                            labelOf = { if (it) "Closed + Forming" else "Closed Only" },
                            onSelect = onToggleIncludeForming,
                        )
                    }

                    Spacer(Modifier.height(10.dp))

                    // Optional 4H EMA Macro Trend Gate (blocks counter-trend BUY/SELL chimes)
                    val gateBias = closedEma?.bias ?: MacroEmaBias.UNAVAILABLE
                    val gateBorderColor = when {
                        !emaGate.enabled -> TerminalBorder
                        gateBias == MacroEmaBias.BULLISH -> BullGreen
                        gateBias == MacroEmaBias.BEARISH -> BearRed
                        else -> WarnAmber
                    }
                    val gateBadgeColor = when {
                        !emaGate.enabled -> TerminalMuted
                        closedAlign?.blockedByEmaGate == true -> WarnGold
                        gateBias == MacroEmaBias.BULLISH -> BullBright
                        gateBias == MacroEmaBias.BEARISH -> BearBright
                        else -> WarnGold
                    }
                    val gateBadgeLabel = when {
                        !emaGate.enabled -> "OFF · INFO"
                        closedAlign?.blockedByEmaGate == true -> "BLOCKED"
                        closedAlign?.alignment != null && closedAlign.alignment != UnanimousAlignment.NONE -> "PASS · ${gateBias.label}"
                        gateBias == MacroEmaBias.UNAVAILABLE -> "WAITING DATA"
                        else -> "ACTIVE · ${gateBias.label}"
                    }
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(9.dp))
                            .background(TerminalCard)
                            .border(1.dp, gateBorderColor, RoundedCornerShape(9.dp))
                            .padding(horizontal = 10.dp, vertical = 9.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    text = "${emaGate.label} Macro Trend Gate",
                                    fontFamily = HtmlSansFont,
                                    color = TerminalText,
                                    fontSize = 12.sp,
                                    fontWeight = FontWeight.Bold,
                                )
                                Text(
                                    text = "Optional filter: BUY chimes only if 4H EMA(${emaGate.sanitizedFast}) > EMA(${emaGate.sanitizedSlow}); SELL chimes only if <.",
                                    fontFamily = HtmlSansFont,
                                    color = TerminalMuted,
                                    fontSize = 10.5.sp,
                                    lineHeight = 14.sp,
                                )
                            }
                            Spacer(Modifier.width(8.dp))
                            Switch(
                                checked = emaGate.enabled,
                                onCheckedChange = onToggleEmaTrendGate,
                                colors = SwitchDefaults.colors(
                                    checkedThumbColor = Color.White,
                                    checkedTrackColor = BullGreen,
                                    uncheckedTrackColor = TerminalSurface,
                                ),
                            )
                        }

                        // Live closed 4H EMA telemetry + condition state
                        val emaTelemetry = if (closedEma != null) {
                            val closedTime = SignalCheckWorker.formatEpochLocal(closedEma.candleCloseTimeMs + 1L)
                            val spreadStr = PlaybookRouter.formatSigned(closedEma.spreadPct, decimals = 2)
                            val fastStr = PlaybookRouter.formatPrice(closedEma.emaFast)
                            val slowStr = PlaybookRouter.formatPrice(closedEma.emaSlow)
                            "$gateBadgeLabel · EMA(${closedEma.fastPeriod}) $fastStr vs EMA(${closedEma.slowPeriod}) $slowStr ($spreadStr%) · 4H closed $closedTime"
                        } else {
                            "$gateBadgeLabel · Waiting for ${emaGate.sanitizedSlow}+ closed 4H candles"
                        }
                        Text(
                            text = emaTelemetry,
                            fontFamily = HtmlMonoFont,
                            color = gateBadgeColor,
                            fontSize = 10.5.sp,
                            lineHeight = 14.5.sp,
                            fontWeight = FontWeight.SemiBold,
                        )

                        // Quick EMA period presets
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = "Presets",
                                fontFamily = HtmlSansFont,
                                color = TerminalMuted,
                                fontSize = 11.sp,
                                fontWeight = FontWeight.SemiBold,
                            )
                            HtmlToggleGroup(
                                options = EMA_GATE_PRESETS,
                                selected = Pair(emaGate.sanitizedFast, emaGate.sanitizedSlow),
                                labelOf = { "${it.first}/${it.second}" },
                                onSelect = { (f, s) ->
                                    emaFastInput = f.toString()
                                    emaSlowInput = s.toString()
                                    emaErrorText = null
                                    onUpdateEmaTrendPeriods(f, s)
                                },
                            )
                        }

                        // Custom Fast / Slow EMA thresholds
                        val emaFieldColors = OutlinedTextFieldDefaults.colors(
                            focusedBorderColor = TerminalAccent,
                            unfocusedBorderColor = TerminalBorder,
                            focusedTextColor = TerminalText,
                            unfocusedTextColor = TerminalText,
                            focusedLabelColor = TerminalAccent,
                            unfocusedLabelColor = TerminalMuted,
                            focusedContainerColor = TerminalSurface,
                            unfocusedContainerColor = TerminalSurface,
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            OutlinedTextField(
                                value = emaFastInput,
                                onValueChange = { emaFastInput = it.filter(Char::isDigit); emaErrorText = null },
                                label = { Text("Fast", fontFamily = HtmlSansFont, fontSize = 10.5.sp) },
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                singleLine = true,
                                colors = emaFieldColors,
                                modifier = Modifier.weight(1f),
                            )
                            OutlinedTextField(
                                value = emaSlowInput,
                                onValueChange = { emaSlowInput = it.filter(Char::isDigit); emaErrorText = null },
                                label = { Text("Slow", fontFamily = HtmlSansFont, fontSize = 10.5.sp) },
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                singleLine = true,
                                colors = emaFieldColors,
                                modifier = Modifier.weight(1f),
                            )
                            HtmlButton(
                                label = "Apply",
                                backgroundColor = TerminalAccent,
                                textColor = TerminalCard,
                                onClick = {
                                    val f = emaFastInput.toIntOrNull()
                                    val s = emaSlowInput.toIntOrNull()
                                    when {
                                        f == null || s == null -> emaErrorText = "Enter integer periods (e.g. 50 / 200)"
                                        f < EmaTrendGateConfig.MIN_FAST_PERIOD || s > EmaTrendGateConfig.MAX_SLOW_PERIOD ->
                                            emaErrorText = "Allowed range: ${EmaTrendGateConfig.MIN_FAST_PERIOD}..${EmaTrendGateConfig.MAX_SLOW_PERIOD}"
                                        f >= s -> emaErrorText = "Fast period must be less than Slow period"
                                        else -> {
                                            emaErrorText = null
                                            onUpdateEmaTrendPeriods(f, s)
                                        }
                                    }
                                },
                            )
                        }
                        if (emaErrorText != null) {
                            Text(
                                text = emaErrorText!!,
                                fontFamily = HtmlSansFont,
                                color = BearBright,
                                fontSize = 10.5.sp,
                                fontWeight = FontWeight.SemiBold,
                            )
                        }
                    }

                    if (closedAlign != null) {
                        Spacer(Modifier.height(7.dp))
                        val n = closedAlign.totalCount
                        val statusText = when {
                            closedAlign.alignment == UnanimousAlignment.ALL_BUY ->
                                "CLOSED: Narrowest $n BUY · ${n + 1} notes · ${closedAlign.summaryLine}" +
                                    if (closedAlign.emaGateEnabled) " · ${emaGate.label} PASS ✓" else ""
                            closedAlign.alignment == UnanimousAlignment.ALL_SELL ->
                                "CLOSED: Narrowest $n SELL · ${n + 1} notes · ${closedAlign.summaryLine}" +
                                    if (closedAlign.emaGateEnabled) " · ${emaGate.label} PASS ✓" else ""
                            closedAlign.blockedByEmaGate -> {
                                val rawDir = if (closedAlign.rawAlignment == UnanimousAlignment.ALL_BUY) "BUY" else "SELL"
                                "CLOSED: BLOCKED · Narrowest $n $rawDir suppressed by ${emaGate.label} ${gateBias.label} (${closedAlign.summaryLine})"
                            }
                            missingRequiredWeek -> "CLOSED: Waiting · 1W data unavailable"
                            else -> "CLOSED: Waiting · $n/${requiredSpans.size} required spans match"
                        }
                        val statusColor = when {
                            closedAlign.alignment == UnanimousAlignment.ALL_BUY -> BullBright
                            closedAlign.alignment == UnanimousAlignment.ALL_SELL -> BearBright
                            closedAlign.blockedByEmaGate -> WarnGold
                            else -> TerminalAccent
                        }
                        Text(
                            text = statusText,
                            fontFamily = HtmlMonoFont,
                            color = statusColor,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                        if (formingAlign != null && (formingAlign.alignment != UnanimousAlignment.NONE || formingAlign.blockedByEmaGate)) {
                            val formText = if (formingAlign.blockedByEmaGate) {
                                "Forming: ${formingAlign.rawAlignmentHeadline} BLOCKED by ${emaGate.label} ${gateBias.label} (${formingAlign.summaryLine})"
                            } else {
                                "Forming: ${formingAlign.alignmentHeadline} (${formingAlign.summaryLine})"
                            }
                            val formColor = when {
                                formingAlign.blockedByEmaGate -> WarnGold
                                formingAlign.alignment == UnanimousAlignment.ALL_BUY -> BullBright
                                else -> BearBright
                            }
                            Text(
                                text = formText,
                                fontFamily = HtmlMonoFont,
                                color = formColor,
                                fontSize = 10.5.sp,
                                fontWeight = FontWeight.SemiBold,
                            )
                        }
                    }

                    Spacer(Modifier.height(10.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                        HtmlButton(
                            label = "♪ BUY · Cycle Tiers",
                            textColor = BullBright,
                            backgroundColor = BullGreen.copy(alpha = 0.18f),
                            modifier = Modifier.weight(1f),
                            onClick = { runWithNotifPermission { onTestAlignmentTone(true) } },
                        )
                        HtmlButton(
                            label = "♪ SELL · Cycle Tiers",
                            textColor = BearBright,
                            backgroundColor = BearRed.copy(alpha = 0.18f),
                            modifier = Modifier.weight(1f),
                            onClick = { runWithNotifPermission { onTestAlignmentTone(false) } },
                        )
                    }
                }

                HtmlAccentCard(
                    accentColor = TerminalAccent,
                    backgroundColor = TerminalSurface,
                    cornerRadius = 10.dp,
                    contentPaddingHorizontal = 12.dp,
                    contentPaddingVertical = 10.dp,
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = "Playbook Action & Guardrail Alerts",
                                fontFamily = HtmlSansFont,
                                color = TerminalText,
                                fontSize = 13.5.sp,
                                fontWeight = FontWeight.Bold,
                            )
                            Spacer(Modifier.height(2.dp))
                            Text(
                                text = "Notifies on ${uiState.config.symbol} ${uiState.config.positionSide.label} (${uiState.config.engineMode.label}) ENTER/EXIT & price levels every $intervalLabel.",
                                fontFamily = HtmlSansFont,
                                color = TerminalMuted,
                                fontSize = 11.5.sp,
                                lineHeight = 15.5.sp,
                            )
                        }
                        Switch(
                            checked = uiState.config.backgroundEnabled,
                            onCheckedChange = { requestOrToggle(it) },
                            colors = SwitchDefaults.colors(
                                checkedThumbColor = Color.White,
                                checkedTrackColor = BullGreen,
                                uncheckedTrackColor = TerminalCard,
                            ),
                        )
                    }
                    Spacer(Modifier.height(8.dp))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = "Check Frequency",
                            fontFamily = HtmlSansFont,
                            color = TerminalMuted,
                            fontSize = 11.5.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                        HtmlToggleGroup(
                            options = listOf(5, 15, 60),
                            selected = uiState.config.backgroundIntervalMinutes,
                            labelOf = {
                                when {
                                    it >= 60 -> "1H"
                                    it >= 15 -> "15m"
                                    else -> "5m Close"
                                }
                            },
                            onSelect = onSelectInterval,
                        )
                    }
                    Spacer(Modifier.height(10.dp))
                    HtmlButton(
                        label = "Send Test Signal Notification",
                        textColor = TerminalAccent,
                        backgroundColor = TerminalCard,
                        modifier = Modifier.fillMaxWidth(),
                        onClick = { runWithNotifPermission { onSendTestAlert() } },
                    )
                }

                HtmlAccentCard(
                    accentColor = WarnAmber,
                    backgroundColor = TerminalSurface,
                    cornerRadius = 10.dp,
                    contentPaddingHorizontal = 12.dp,
                    contentPaddingVertical = 10.dp,
                ) {
                    Text(
                        text = "Optional Price Guardrails (${uiState.config.symbol})",
                        fontFamily = HtmlSansFont,
                        color = TerminalText,
                        fontSize = 13.5.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Spacer(Modifier.height(2.dp))
                    Text(
                        text = "Leave blank to rely purely on MACD signals. Set either level to trigger immediate stop/invalidation banners & push alerts.",
                        fontFamily = HtmlSansFont,
                        color = TerminalMuted,
                        fontSize = 11.5.sp,
                        lineHeight = 15.5.sp,
                    )
                    Spacer(Modifier.height(8.dp))
                    val fieldColors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor = TerminalAccent,
                        unfocusedBorderColor = TerminalBorder,
                        focusedTextColor = TerminalText,
                        unfocusedTextColor = TerminalText,
                        focusedLabelColor = TerminalAccent,
                        unfocusedLabelColor = TerminalMuted,
                        focusedContainerColor = TerminalCard,
                        unfocusedContainerColor = TerminalCard,
                    )
                    OutlinedTextField(
                        value = invInput,
                        onValueChange = { invInput = it; savedBanner = null },
                        label = { Text("Short Invalidation / Resistance High ($)", fontFamily = HtmlSansFont, fontSize = 12.sp) },
                        placeholder = { Text("e.g. 61300", fontFamily = HtmlSansFont, color = TerminalMuted) },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                        singleLine = true,
                        colors = fieldColors,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(
                        value = supInput,
                        onValueChange = { supInput = it; savedBanner = null },
                        label = { Text("Long Stop / Support Low ($)", fontFamily = HtmlSansFont, fontSize = 12.sp) },
                        placeholder = { Text("e.g. 60244", fontFamily = HtmlSansFont, color = TerminalMuted) },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                        singleLine = true,
                        colors = fieldColors,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Spacer(Modifier.height(10.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                        HtmlButton(
                            label = "Save Levels",
                            backgroundColor = TerminalAccent,
                            textColor = TerminalCard,
                            modifier = Modifier.weight(1f),
                            onClick = {
                                onSavePriceLevels(invInput.toDoubleOrNull(), supInput.toDoubleOrNull())
                                savedBanner = "Price guardrails saved"
                            },
                        )
                        HtmlButton(
                            label = "Clear",
                            backgroundColor = TerminalCard,
                            textColor = TerminalMuted,
                            modifier = Modifier.weight(1f),
                            onClick = {
                                invInput = ""
                                supInput = ""
                                onSavePriceLevels(null, null)
                                savedBanner = "Cleared price guardrails"
                            },
                        )
                    }
                    if (savedBanner != null) {
                        Spacer(Modifier.height(6.dp))
                        Text(
                            text = savedBanner!!,
                            fontFamily = HtmlSansFont,
                            color = TerminalAccent,
                            fontSize = 11.5.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                    }
                }

                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(9.dp))
                        .background(TerminalSurface)
                        .border(1.dp, TerminalBorder, RoundedCornerShape(9.dp))
                        .padding(11.dp),
                    verticalArrangement = Arrangement.spacedBy(3.dp),
                ) {
                    Text(
                        text = "Last Alert Status",
                        fontFamily = HtmlSansFont,
                        color = TerminalMuted,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Text(
                        text = uiState.config.lastAlertSummary,
                        fontFamily = HtmlSansFont,
                        color = TerminalText,
                        fontSize = 12.sp,
                    )
                }

                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(9.dp))
                        .background(TerminalSurface)
                        .border(1.dp, TerminalBorder, RoundedCornerShape(9.dp))
                        .padding(11.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text(
                        text = "About & Disclaimer · v${BuildConfig.VERSION_NAME}",
                        fontFamily = HtmlSansFont,
                        color = TerminalText,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Text(
                        text = "Educational & informational technical analysis tool only — not financial or investment advice. Uses read-only public crypto spot market data with zero brokerage, custody, account login, or personal data collection.",
                        fontFamily = HtmlSansFont,
                        color = TerminalMuted,
                        fontSize = 11.sp,
                        lineHeight = 15.sp,
                    )
                    HtmlButton(
                        label = "View Privacy Policy",
                        textColor = TerminalAccent,
                        backgroundColor = TerminalCard,
                        modifier = Modifier.fillMaxWidth(),
                        onClick = {
                            runCatching {
                                context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(PRIVACY_POLICY_URL)))
                            }
                        },
                    )
                }
            }
        }
    }
}

@Composable
private fun StateCandidateGrid(
    selectedStates: Set<MacdState>,
    onToggleState: (MacdState) -> Unit,
) {
    val firstRow = listOf(MacdState.S1, MacdState.S2, MacdState.S3, MacdState.S4)
    val secondRow = listOf(MacdState.S5, MacdState.S6, MacdState.S7, MacdState.S8)
    Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
        listOf(firstRow, secondRow).forEach { rowStates ->
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                rowStates.forEach { state ->
                    val isSelected = state in selectedStates
                    val stateAccent = Color(state.accentHex)
                    CandidateChip(
                        primary = state.name,
                        secondary = state.code,
                        selected = isSelected,
                        activeBorder = stateAccent,
                        activeBg = stateAccent.copy(alpha = 0.22f),
                        activeText = stateAccent,
                        modifier = Modifier.weight(1f),
                        onClick = { onToggleState(state) },
                    )
                }
            }
        }
    }
}

@Composable
private fun CandidateChip(
    primary: String,
    secondary: String,
    selected: Boolean,
    activeBorder: Color,
    activeBg: Color,
    activeText: Color,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    onClick: () -> Unit,
) {
    val bg = if (selected) activeBg else TerminalCard
    val border = if (selected) activeBorder else TerminalBorder
    val primaryColor = if (selected) activeText else TerminalMuted
    val secondaryColor = if (selected) activeText.copy(alpha = 0.85f) else TerminalMuted.copy(alpha = 0.65f)

    Column(
        modifier = modifier
            .clip(RoundedCornerShape(8.dp))
            .background(bg)
            .border(1.dp, border, RoundedCornerShape(8.dp))
            .clickable(enabled = enabled, onClick = onClick)
            .padding(horizontal = 4.dp, vertical = 5.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text(
            text = primary,
            fontFamily = HtmlMonoFont,
            fontSize = 11.5.sp,
            fontWeight = FontWeight.Bold,
            color = primaryColor,
            textAlign = TextAlign.Center,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Text(
            text = secondary,
            fontFamily = HtmlMonoFont,
            fontSize = 9.sp,
            fontWeight = FontWeight.Medium,
            color = secondaryColor,
            textAlign = TextAlign.Center,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}
