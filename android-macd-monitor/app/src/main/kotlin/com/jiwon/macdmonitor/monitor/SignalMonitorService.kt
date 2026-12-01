package com.jiwon.macdmonitor.monitor

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.jiwon.macdmonitor.MainActivity
import com.jiwon.macdmonitor.data.BinanceRepository
import com.jiwon.macdmonitor.data.MonitorPrefs
import com.jiwon.macdmonitor.engine.PlaybookRouter
import com.jiwon.macdmonitor.engine.Timeframe
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

class SignalMonitorService : Service() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var pollJob: Job? = null
    private val repo = BinanceRepository()
    private lateinit var prefs: MonitorPrefs

    override fun onCreate() {
        super.onCreate()
        prefs = MonitorPrefs(this)
        ensureChannels(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopSelf()
            return START_NOT_STICKY
        }

        val cfg = prefs.load()
        startForeground(
            ONGOING_NOTIFICATION_ID,
            buildOngoingNotification(
                this,
                title = "${cfg.symbol} 5m MACD Monitor Active",
                text = "Position: ${cfg.positionSide.label} · ${cfg.engineMode.label}",
            ),
        )

        if (pollJob == null || pollJob?.isActive != true) {
            pollJob = scope.launch {
                while (isActive) {
                    runCheckCycle()
                    val nowMs = System.currentTimeMillis()
                    val fiveMinMs = 5L * 60_000L
                    // Align to next 5m close + 5s settlement buffer
                    val nextTarget = ((nowMs / fiveMinMs) + 1L) * fiveMinMs + 5_000L
                    val waitMs = (nextTarget - nowMs).coerceIn(10_000L, fiveMinMs + 10_000L)
                    delay(waitMs)
                }
            }
        }
        return START_STICKY
    }

    private suspend fun runCheckCycle() {
        val cfg = prefs.load()
        try {
            val bundle = repo.fetchAllTimeframes(cfg.symbol, limit = 200)
            val d1 = bundle.snapshots.getValue(Timeframe.D1).closed
            val h4 = bundle.snapshots.getValue(Timeframe.H4).closed
            val h1 = bundle.snapshots.getValue(Timeframe.H1).closed
            val m15 = bundle.snapshots.getValue(Timeframe.M15).closed
            val m5 = bundle.snapshots.getValue(Timeframe.M5).closed
            val forming5 = bundle.snapshots.getValue(Timeframe.M5).forming

            val decision = PlaybookRouter.evaluatePositionAction(
                d1 = d1, h4 = h4, h1 = h1, m15 = m15, m5 = m5,
                side = cfg.positionSide,
                livePrice = bundle.livePrice,
                engineMode = cfg.engineMode,
                invalidationHigh = cfg.invalidationHigh,
                supportLow = cfg.supportLow,
            )

            val kstTime = DateTimeFormatter.ofPattern("HH:mm").withZone(KST_ZONE).format(Instant.now())
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            nm.notify(
                ONGOING_NOTIFICATION_ID,
                buildOngoingNotification(
                    this,
                    title = "${cfg.symbol} ${PlaybookRouter.formatPrice(bundle.livePrice)} · ${decision.action.shortCode}",
                    text = "$kstTime KST · 1D:${d1.state.name} 4H:${h4.state.name} 1H:${h1.state.name} 15m:${m15.state.name} 5m:${forming5.state.name}",
                ),
            )

            val closedTs = m5.candle.closeTimeMs
            val shouldNotify = (decision.action.isAlertWorthy || decision.priceAlerts.isNotEmpty()) &&
                closedTs > cfg.lastAlertedCandleMs
            if (shouldNotify) {
                val extra = if (decision.priceAlerts.isNotEmpty()) " · ${decision.priceAlerts.joinToString(", ")}" else ""
                val summary = "$kstTime KST · ${cfg.symbol} ${PlaybookRouter.formatPrice(bundle.livePrice)} · ${decision.headline}$extra"
                postSignalAlert(
                    context = this,
                    title = "${cfg.symbol}: ${decision.headline}",
                    body = "${PlaybookRouter.formatPrice(bundle.livePrice)} — ${decision.detail}$extra",
                )
                prefs.save(cfg.copy(lastAlertedCandleMs = closedTs, lastAlertSummary = summary))
            }
        } catch (_: Exception) {
            // Keep service alive across transient network glitches; retry next cycle
        }
    }

    override fun onDestroy() {
        pollJob?.cancel()
        scope.cancel()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    companion object {
        const val ACTION_START = "com.jiwon.macdmonitor.START_MONITOR"
        const val ACTION_STOP = "com.jiwon.macdmonitor.STOP_MONITOR"
        private const val ONGOING_CHANNEL_ID = "macd_monitor_ongoing"
        private const val ALERT_CHANNEL_ID = "macd_signal_alerts"
        private const val ONGOING_NOTIFICATION_ID = 4101
        private const val ALERT_NOTIFICATION_ID = 4102
        private val KST_ZONE: ZoneId = ZoneId.of("Asia/Seoul")

        fun start(context: Context) {
            val intent = Intent(context, SignalMonitorService::class.java).apply { action = ACTION_START }
            ContextCompat.startForegroundService(context, intent)
        }

        fun stop(context: Context) {
            val intent = Intent(context, SignalMonitorService::class.java).apply { action = ACTION_STOP }
            context.stopService(intent)
        }

        fun ensureChannels(context: Context) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
                val ongoing = NotificationChannel(
                    ONGOING_CHANNEL_ID,
                    "5-Minute MACD Monitor (Status)",
                    NotificationManager.IMPORTANCE_LOW,
                ).apply {
                    description = "Persistent background status for 5-minute completed-candle monitoring"
                }
                val alerts = NotificationChannel(
                    ALERT_CHANNEL_ID,
                    "MACD Trading Signal Alerts",
                    NotificationManager.IMPORTANCE_HIGH,
                ).apply {
                    description = "High-priority alerts for ENTER / INCREASE / DECREASE / EXIT and price invalidations"
                    enableVibration(true)
                }
                nm.createNotificationChannel(ongoing)
                nm.createNotificationChannel(alerts)
            }
        }

        private fun openAppIntent(context: Context): PendingIntent {
            val i = Intent(context, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            }
            return PendingIntent.getActivity(
                context,
                0,
                i,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
        }

        fun buildOngoingNotification(context: Context, title: String, text: String): Notification {
            ensureChannels(context)
            return NotificationCompat.Builder(context, ONGOING_CHANNEL_ID)
                .setSmallIcon(android.R.drawable.ic_menu_compass)
                .setContentTitle(title)
                .setContentText(text)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setContentIntent(openAppIntent(context))
                .build()
        }

        fun postSignalAlert(context: Context, title: String, body: String) {
            ensureChannels(context)
            val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            val n = NotificationCompat.Builder(context, ALERT_CHANNEL_ID)
                .setSmallIcon(android.R.drawable.ic_dialog_alert)
                .setContentTitle(title)
                .setContentText(body)
                .setStyle(NotificationCompat.BigTextStyle().bigText(body))
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setAutoCancel(true)
                .setContentIntent(openAppIntent(context))
                .build()
            nm.notify(ALERT_NOTIFICATION_ID, n)
        }
    }
}
