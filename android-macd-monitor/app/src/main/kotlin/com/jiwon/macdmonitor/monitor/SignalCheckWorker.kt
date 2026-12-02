package com.jiwon.macdmonitor.monitor

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.jiwon.macdmonitor.MainActivity
import com.jiwon.macdmonitor.R
import com.jiwon.macdmonitor.data.BinanceRepository
import com.jiwon.macdmonitor.data.MonitorPrefs
import com.jiwon.macdmonitor.engine.PlaybookRouter
import com.jiwon.macdmonitor.engine.Timeframe
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import java.util.concurrent.TimeUnit

class SignalCheckWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val prefs = MonitorPrefs(applicationContext)
        val cfg = prefs.load()
        if (!cfg.backgroundEnabled) {
            return Result.success()
        }

        return try {
            val repo = BinanceRepository()
            val bundle = repo.fetchAllTimeframes(cfg.symbol, limit = 200)
            val d1 = bundle.snapshots.getValue(Timeframe.D1).closed
            val h4 = bundle.snapshots.getValue(Timeframe.H4).closed
            val h1 = bundle.snapshots.getValue(Timeframe.H1).closed
            val m15 = bundle.snapshots.getValue(Timeframe.M15).closed
            val m5 = bundle.snapshots.getValue(Timeframe.M5).closed

            val decision = PlaybookRouter.evaluatePositionAction(
                d1 = d1,
                h4 = h4,
                h1 = h1,
                m15 = m15,
                m5 = m5,
                side = cfg.positionSide,
                livePrice = bundle.livePrice,
                engineMode = cfg.engineMode,
                invalidationHigh = cfg.invalidationHigh,
                supportLow = cfg.supportLow,
            )

            val localTime = DateTimeFormatter.ofPattern("HH:mm z", Locale.getDefault())
                .withZone(ZoneId.systemDefault())
                .format(Instant.now())

            val closedTs = m5.candle.closeTimeMs
            val shouldNotify = (decision.action.isAlertWorthy || decision.priceAlerts.isNotEmpty()) &&
                closedTs > cfg.lastAlertedCandleMs

            if (shouldNotify) {
                val extra = if (decision.priceAlerts.isNotEmpty()) " · ${decision.priceAlerts.joinToString(", ")}" else ""
                val summary = "$localTime · ${cfg.symbol} ${PlaybookRouter.formatPrice(bundle.livePrice)} · ${decision.headline}$extra"
                postSignalAlert(
                    context = applicationContext,
                    title = "${cfg.symbol}: ${decision.headline}",
                    body = "${PlaybookRouter.formatPrice(bundle.livePrice)} — ${decision.detail}$extra",
                )
                prefs.save(cfg.copy(lastAlertedCandleMs = closedTs, lastAlertSummary = summary))
            }
            Result.success()
        } catch (_: Exception) {
            Result.retry()
        }
    }

    companion object {
        private const val WORK_NAME = "macd_8state_periodic_check"
        private const val ALERT_CHANNEL_ID = "macd_signal_alerts"
        private const val ALERT_NOTIFICATION_ID = 4102

        fun schedule(context: Context, intervalMinutes: Int) {
            ensureAlertChannel(context)
            val bounded = intervalMinutes.coerceAtLeast(15).toLong()
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val request = PeriodicWorkRequestBuilder<SignalCheckWorker>(bounded, TimeUnit.MINUTES)
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(
                WORK_NAME,
                ExistingPeriodicWorkPolicy.UPDATE,
                request,
            )
        }

        fun cancel(context: Context) {
            WorkManager.getInstance(context).cancelUniqueWork(WORK_NAME)
        }

        fun ensureAlertChannel(context: Context) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
                val alerts = NotificationChannel(
                    ALERT_CHANNEL_ID,
                    "MACD Signal Alerts",
                    NotificationManager.IMPORTANCE_HIGH,
                ).apply {
                    description = "Completed-candle alerts for ENTER / INCREASE / DECREASE / EXIT and price guardrails"
                    enableVibration(true)
                }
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

        fun postSignalAlert(context: Context, title: String, body: String) {
            ensureAlertChannel(context)
            val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            val n = NotificationCompat.Builder(context, ALERT_CHANNEL_ID)
                .setSmallIcon(R.drawable.ic_stat_macd)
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
