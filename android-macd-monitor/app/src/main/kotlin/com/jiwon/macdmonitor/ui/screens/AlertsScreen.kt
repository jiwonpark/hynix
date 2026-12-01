package com.jiwon.macdmonitor.ui.screens

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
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
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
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
import com.jiwon.macdmonitor.ui.MacdUiState
import com.jiwon.macdmonitor.ui.theme.BullGreen
import com.jiwon.macdmonitor.ui.theme.TerminalAccent
import com.jiwon.macdmonitor.ui.theme.TerminalBg
import com.jiwon.macdmonitor.ui.theme.TerminalBorder
import com.jiwon.macdmonitor.ui.theme.TerminalCard
import com.jiwon.macdmonitor.ui.theme.TerminalMuted
import com.jiwon.macdmonitor.ui.theme.TerminalSurface
import com.jiwon.macdmonitor.ui.theme.TerminalText

@Composable
fun AlertsScreen(
    uiState: MacdUiState,
    onToggleBackground: (Boolean) -> Unit,
    onSavePriceLevels: (Double?, Double?) -> Unit,
    onSendTestAlert: () -> Unit,
) {
    val context = LocalContext.current
    var invInput by remember(uiState.config.invalidationHigh) {
        mutableStateOf(uiState.config.invalidationHigh?.toString() ?: "")
    }
    var supInput by remember(uiState.config.supportLow) {
        mutableStateOf(uiState.config.supportLow?.toString() ?: "")
    }
    var savedBanner by remember { mutableStateOf<String?>(null) }

    val notifPermissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted ->
        if (granted) onToggleBackground(true)
    }

    fun requestOrToggle(enable: Boolean) {
        if (!enable) {
            onToggleBackground(false)
            return
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            val ok = ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED
            if (!ok) {
                notifPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                return
            }
        }
        onToggleBackground(true)
    }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .background(TerminalBg),
        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(10.dp))
                    .background(TerminalCard)
                    .border(1.dp, TerminalBorder, RoundedCornerShape(10.dp))
                    .padding(14.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = "5-Minute Background Monitor",
                            color = TerminalText,
                            fontSize = 15.sp,
                            fontWeight = FontWeight.Bold,
                        )
                        Spacer(Modifier.height(2.dp))
                        Text(
                            text = "Polls ${uiState.config.symbol} on every 5m Binance close (:00, :05, :10...) and fires high-priority alerts for ${uiState.config.positionSide.label} (${uiState.config.engineMode.label}).",
                            color = TerminalMuted,
                            fontSize = 12.sp,
                        )
                    }
                    Switch(
                        checked = uiState.config.backgroundEnabled,
                        onCheckedChange = { requestOrToggle(it) },
                        colors = SwitchDefaults.colors(
                            checkedThumbColor = Color.White,
                            checkedTrackColor = BullGreen,
                            uncheckedTrackColor = TerminalSurface,
                        ),
                    )
                }
                Spacer(Modifier.height(10.dp))
                OutlinedButton(
                    onClick = {
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                        ) {
                            notifPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                        } else {
                            onSendTestAlert()
                        }
                    },
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text("Send Test Signal Notification", color = TerminalAccent, fontWeight = FontWeight.Bold)
                }
            }
        }

        item {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(10.dp))
                    .background(TerminalCard)
                    .border(1.dp, TerminalBorder, RoundedCornerShape(10.dp))
                    .padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Text(
                    text = "Optional Price Guardrails (${uiState.config.symbol})",
                    color = TerminalText,
                    fontSize = 15.sp,
                    fontWeight = FontWeight.Bold,
                )
                Text(
                    text = "Leave blank to rely purely on MACD signals. Set either level to trigger immediate stop/invalidation banners & push alerts.",
                    color = TerminalMuted,
                    fontSize = 12.sp,
                )
                val fieldColors = OutlinedTextFieldDefaults.colors(
                    focusedBorderColor = TerminalAccent,
                    unfocusedBorderColor = TerminalBorder,
                    focusedTextColor = TerminalText,
                    unfocusedTextColor = TerminalText,
                    focusedLabelColor = TerminalAccent,
                    unfocusedLabelColor = TerminalMuted,
                )
                OutlinedTextField(
                    value = invInput,
                    onValueChange = { invInput = it; savedBanner = null },
                    label = { Text("Short Invalidation / Resistance High ($)") },
                    placeholder = { Text("e.g. 61300", color = TerminalMuted) },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                    singleLine = true,
                    colors = fieldColors,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = supInput,
                    onValueChange = { supInput = it; savedBanner = null },
                    label = { Text("Long Stop / Support Low ($)") },
                    placeholder = { Text("e.g. 60244", color = TerminalMuted) },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                    singleLine = true,
                    colors = fieldColors,
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                    Button(
                        onClick = {
                            onSavePriceLevels(invInput.toDoubleOrNull(), supInput.toDoubleOrNull())
                            savedBanner = "Price guardrails saved"
                        },
                        colors = ButtonDefaults.buttonColors(containerColor = TerminalAccent, contentColor = TerminalBg),
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("Save Levels", fontWeight = FontWeight.Bold)
                    }
                    OutlinedButton(
                        onClick = {
                            invInput = ""
                            supInput = ""
                            onSavePriceLevels(null, null)
                            savedBanner = "Cleared price guardrails"
                        },
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("Clear", color = TerminalMuted)
                    }
                }
                if (savedBanner != null) {
                    Text(savedBanner!!, color = TerminalAccent, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                }
            }
        }

        item {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(10.dp))
                    .background(TerminalSurface)
                    .border(1.dp, TerminalBorder, RoundedCornerShape(10.dp))
                    .padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                Text("Last Alert Status", color = TerminalMuted, fontSize = 11.sp, fontWeight = FontWeight.Bold)
                Text(uiState.config.lastAlertSummary, color = TerminalText, fontSize = 12.sp)
                Spacer(Modifier.height(4.dp))
                Text(
                    text = "Read-only mode: uses Binance public klines only. Never stores API keys or places orders.",
                    color = TerminalMuted,
                    fontSize = 11.sp,
                )
            }
        }
    }
}
