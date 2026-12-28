package com.jiwon.macdmonitor.ui

import android.Manifest
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.MenuBook
import androidx.compose.material.icons.automirrored.filled.ShowChart
import androidx.compose.material.icons.automirrored.filled.ViewList
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.viewmodel.compose.viewModel
import com.jiwon.macdmonitor.monitor.SignalCheckWorker
import com.jiwon.macdmonitor.ui.screens.AlertsScreen
import com.jiwon.macdmonitor.ui.screens.DashboardScreen
import com.jiwon.macdmonitor.ui.screens.GuideScreen
import com.jiwon.macdmonitor.ui.screens.HistoryScreen
import com.jiwon.macdmonitor.ui.theme.HtmlSansFont
import com.jiwon.macdmonitor.ui.theme.TerminalAccent
import com.jiwon.macdmonitor.ui.theme.TerminalBg
import com.jiwon.macdmonitor.ui.theme.TerminalBorder
import com.jiwon.macdmonitor.ui.theme.TerminalCard
import com.jiwon.macdmonitor.ui.theme.TerminalMuted
import com.jiwon.macdmonitor.ui.theme.TerminalSurface

private enum class AppTab(val label: String, val icon: ImageVector) {
    LIVE("Live", Icons.AutoMirrored.Filled.ShowChart),
    HISTORY("5m Log", Icons.AutoMirrored.Filled.ViewList),
    GUIDE("Playbook", Icons.AutoMirrored.Filled.MenuBook),
    ALERTS("Alerts", Icons.Default.Notifications),
}

@Composable
fun MacdApp(viewModel: MacdViewModel = viewModel()) {
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    val uiState by viewModel.uiState.collectAsState()
    var activeTab by rememberSaveable { mutableStateOf(AppTab.LIVE) }
    var startupPrompted by rememberSaveable { mutableStateOf(false) }

    val openNotificationSettings = {
        val intent = Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).apply {
            putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
        }
        runCatching { context.startActivity(intent) }.onFailure {
            val fallback = Intent(
                Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                Uri.fromParts("package", context.packageName, null),
            )
            runCatching { context.startActivity(fallback) }
        }
        Unit
    }

    val openExactAlarmSettings = {
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S) {
            runCatching {
                context.startActivity(Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM,
                    Uri.fromParts("package", context.packageName, null)))
            }
        }
        Unit
    }

    val openAppBatterySettings = {
        val intent = Intent(
            Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
            Uri.fromParts("package", context.packageName, null),
        )
        runCatching { context.startActivity(intent) }
        Unit
    }

    val permissionLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) {
        viewModel.onNotificationPermissionUpdated()
    }

    val requestOrOpenNotifications = {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !SignalCheckWorker.hasNotificationPermission(context)) {
            if (!startupPrompted) {
                startupPrompted = true
                permissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
            } else {
                // If already prompted and still denied, launch permission request or open OS notification settings
                openNotificationSettings()
            }
        } else if (!SignalCheckWorker.canPostNotifications(context)) {
            openNotificationSettings()
        } else {
            viewModel.onNotificationPermissionUpdated()
        }
    }

    // Automatically request POST_NOTIFICATIONS on first launch (Android 13+) so alerts don't fail silently
    LaunchedEffect(Unit) {
        if (!startupPrompted &&
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            uiState.config.isAnyBackgroundAlertEnabled &&
            !SignalCheckWorker.hasNotificationPermission(context)
        ) {
            startupPrompted = true
            permissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }

    // Refresh permission, battery mode, and latest background check status whenever returning to app
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                viewModel.refreshDeviceHealth()
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    Scaffold(
        containerColor = TerminalBg,
        bottomBar = {
            Column(modifier = Modifier.fillMaxWidth()) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(1.dp)
                        .background(TerminalBorder),
                )
                NavigationBar(containerColor = TerminalCard) {
                    AppTab.entries.forEach { tab ->
                        val selected = tab == activeTab
                        NavigationBarItem(
                            selected = selected,
                            onClick = { activeTab = tab },
                            icon = { Icon(tab.icon, contentDescription = tab.label) },
                            label = {
                                Text(
                                    text = tab.label,
                                    fontFamily = HtmlSansFont,
                                    fontSize = 11.sp,
                                    fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium,
                                )
                            },
                            colors = NavigationBarItemDefaults.colors(
                                selectedIconColor = TerminalAccent,
                                selectedTextColor = TerminalAccent,
                                indicatorColor = TerminalSurface,
                                unselectedIconColor = TerminalMuted,
                                unselectedTextColor = TerminalMuted,
                            ),
                        )
                    }
                }
            }
        },
    ) { innerPadding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding),
        ) {
            when (activeTab) {
                AppTab.LIVE -> DashboardScreen(
                    uiState = uiState,
                    onRefresh = { viewModel.refresh() },
                    onSelectSymbol = viewModel::setSymbol,
                    onSelectPosition = viewModel::setPositionSide,
                    onSelectEngine = viewModel::setEngineMode,
                    onSelectState = viewModel::selectState,
                    onSelectSort = viewModel::setSortOrder,
                    onEnableNotifications = requestOrOpenNotifications,
                )
                AppTab.HISTORY -> HistoryScreen(uiState = uiState)
                AppTab.GUIDE -> GuideScreen()
                AppTab.ALERTS -> AlertsScreen(
                    uiState = uiState,
                    onSelectSymbol = viewModel::setSymbol,
                    onToggleUnanimous = viewModel::setUnanimousAlertEnabled,
                    onToggleIncludeForming = viewModel::setUnanimousIncludeForming,
                    onSelectMinimumSpan = viewModel::setMinimumAlignmentSpan,
                    onToggleAlignmentTimeframe = viewModel::toggleAlignmentTimeframe,
                    onToggleAlignmentBuyState = viewModel::toggleAlignmentBuyState,
                    onToggleAlignmentSellState = viewModel::toggleAlignmentSellState,
                    onToggleEmaTrendGate = viewModel::setEmaTrendGateEnabled,
                    onUpdateEmaTrendPeriods = viewModel::setEmaTrendPeriods,
                    onResetAlignmentCandidates = viewModel::resetAlignmentCandidates,
                    onTestAlignmentTone = viewModel::sendTestAlignmentRingtone,
                    onToggleBackground = viewModel::setBackgroundMonitor,
                    onSelectInterval = viewModel::setBackgroundInterval,
                    onSavePriceLevels = viewModel::setPriceLevels,
                    onSendTestAlert = viewModel::sendTestNotification,
                    onRunManualBgCheck = viewModel::runManualBackgroundCheck,
                    onEnableNotifications = requestOrOpenNotifications,
                    onOpenBatterySettings = openAppBatterySettings,
                    onOpenExactAlarmSettings = openExactAlarmSettings,
                    onPermissionUpdated = viewModel::onNotificationPermissionUpdated,
                )
            }
        }
    }
}
