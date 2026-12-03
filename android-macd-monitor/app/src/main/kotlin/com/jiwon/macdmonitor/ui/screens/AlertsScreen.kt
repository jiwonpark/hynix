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
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.jiwon.macdmonitor.BuildConfig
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

@Composable
fun AlertsScreen(
    uiState: MacdUiState,
    onToggleUnanimous: (Boolean) -> Unit,
    onToggleIncludeForming: (Boolean) -> Unit,
    onTestAlignmentTone: (Boolean) -> Unit,
    onToggleBackground: (Boolean) -> Unit,
    onSelectInterval: (Int) -> Unit,
    onSavePriceLevels: (Double?, Double?) -> Unit,
    onSendTestAlert: () -> Unit,
    onRunManualBgCheck: () -> Unit,
    onEnableNotifications: () -> Unit,
    onOpenBatterySettings: () -> Unit,
    onPermissionUpdated: () -> Unit,
) {
    val context = LocalContext.current
    var invInput by remember(uiState.config.invalidationHigh) {
        mutableStateOf(uiState.config.invalidationHigh?.toString() ?: "")
    }
    var supInput by remember(uiState.config.supportLow) {
        mutableStateOf(uiState.config.supportLow?.toString() ?: "")
    }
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
    val closedAlign = uiState.closedAlignment
    val formingAlign = uiState.formingAlignment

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
                        text = "5m candle-close alarms + 15m WorkManager watchdog · Read-only public data · Zero API keys",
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
                    !uiState.batteryUnrestricted -> WarnAmber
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

                    // Row 1: Notification permission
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

                    // Row 2: Background engine schedule + last check
                    val engineText = when {
                        !uiState.config.isAnyBackgroundAlertEnabled -> "PAUSED (turn on an alert below)"
                        uiState.config.shouldUseFiveMinuteAlarm -> {
                            val nextStr = uiState.nextAlarmMs?.let { SignalCheckWorker.formatEpochLocal(it) } ?: "pending"
                            "ARMED · 5m close alarm + 15m backup (next $nextStr)"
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

                    // Row 3: Battery optimization mode (critical on Samsung One UI)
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
                                    "Optimized · Set Battery → Unrestricted for instant screen-off 5m alerts"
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

                // 4-TF Unanimous Buy / Sell Alignment Ringtone Card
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
                                text = "4-TF Unanimous Buy / Sell Ringtone",
                                fontFamily = HtmlSansFont,
                                color = TerminalText,
                                fontSize = 13.5.sp,
                                fontWeight = FontWeight.Bold,
                            )
                            Spacer(Modifier.height(2.dp))
                            Text(
                                text = "Checks every 5m close (+ 15m Doze catch-up). Ascending BUY chime on 4× S2/S3/S6; descending SELL chime on 4× S5/S7/S8.",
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
                    if (closedAlign != null) {
                        Spacer(Modifier.height(6.dp))
                        val statusText = when (closedAlign.alignment) {
                            UnanimousAlignment.ALL_BUY -> "CLOSED ACTIVE: ALL-4 BUY · ${closedAlign.summaryLine}"
                            UnanimousAlignment.ALL_SELL -> "CLOSED ACTIVE: ALL-4 SELL · ${closedAlign.summaryLine}"
                            UnanimousAlignment.NONE -> "Closed: ${closedAlign.buyCount}/4 BUY · ${closedAlign.sellCount}/4 SELL (${closedAlign.summaryLine})"
                        }
                        val statusColor = when (closedAlign.alignment) {
                            UnanimousAlignment.ALL_BUY -> BullBright
                            UnanimousAlignment.ALL_SELL -> BearBright
                            UnanimousAlignment.NONE -> TerminalAccent
                        }
                        Text(
                            text = statusText,
                            fontFamily = HtmlMonoFont,
                            color = statusColor,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                        if (formingAlign != null && formingAlign.alignment != UnanimousAlignment.NONE) {
                            Text(
                                text = "Forming: ${formingAlign.alignment.label} (${formingAlign.summaryLine})",
                                fontFamily = HtmlMonoFont,
                                color = if (formingAlign.alignment == UnanimousAlignment.ALL_BUY) BullBright else BearBright,
                                fontSize = 10.5.sp,
                                fontWeight = FontWeight.SemiBold,
                            )
                        }
                    }
                    Spacer(Modifier.height(10.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                        HtmlButton(
                            label = "♪ Test BUY Tone",
                            textColor = BullBright,
                            backgroundColor = BullGreen.copy(alpha = 0.18f),
                            modifier = Modifier.weight(1f),
                            onClick = { runWithNotifPermission { onTestAlignmentTone(true) } },
                        )
                        HtmlButton(
                            label = "♪ Test SELL Tone",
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
