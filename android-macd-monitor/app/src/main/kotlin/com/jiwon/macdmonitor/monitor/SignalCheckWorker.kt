package com.jiwon.macdmonitor.monitor

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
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
import com.jiwon.macdmonitor.data.MarketBundle
import com.jiwon.macdmonitor.data.MonitorConfig
import com.jiwon.macdmonitor.data.MonitorPrefs
import com.jiwon.macdmonitor.engine.FourTfAlignmentStatus
import com.jiwon.macdmonitor.engine.PlaybookRouter
import com.jiwon.macdmonitor.engine.Timeframe
import com.jiwon.macdmonitor.engine.UnanimousAlignment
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
        var cfg = prefs.load()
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

            // 1. Check 4-TF Unanimous Buy / Sell Alignment (4H · 1H · 15m · 5m) with dedicated ringtone
            cfg = evaluateAndNotifyUnanimous(applicationContext, prefs, cfg, bundle)

            // 2. Check Playbook action & price guardrails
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

            val localTime = formatNowLocal()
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
                cfg = cfg.copy(lastAlertedCandleMs = closedTs, lastAlertSummary = summary)
                prefs.save(cfg)
            }
            Result.success()
        } catch (_: Exception) {
            Result.retry()
        }
    }

    companion object {
        private const val WORK_NAME = "macd_8state_periodic_check"
        private const val ALERT_CHANNEL_ID = "macd_signal_alerts"
        private const val BUY_ALIGN_CHANNEL_ID = "macd_align_buy_v1"
        private const val SELL_ALIGN_CHANNEL_ID = "macd_align_sell_v1"
        private const val ALERT_NOTIFICATION_ID = 4102
        private const val ALIGN_NOTIFICATION_ID = 4103

        fun schedule(context: Context, intervalMinutes: Int) {
            ensureAlertChannels(context)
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

        private fun formatNowLocal(): String =
            DateTimeFormatter.ofPattern("HH:mm z", Locale.getDefault())
                .withZone(ZoneId.systemDefault())
                .format(Instant.now())

        private fun canPostNotifications(context: Context): Boolean {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return true
            return ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED
        }

        private fun rawToneUri(context: Context, rawResId: Int): Uri =
            Uri.parse("android.resource://${context.packageName}/$rawResId")

        fun ensureAlertChannels(context: Context) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager

                val ringtoneAttrs = AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                    .build()

                val alerts = NotificationChannel(
                    ALERT_CHANNEL_ID,
                    "MACD Signal Alerts",
                    NotificationManager.IMPORTANCE_HIGH,
                ).apply {
                    description = "Completed-candle alerts for ENTER / INCREASE / DECREASE / EXIT and price guardrails"
                    enableVibration(true)
                }

                val buyAlign = NotificationChannel(
                    BUY_ALIGN_CHANNEL_ID,
                    "4-TF All-Buy Alignment Ringtone",
                    NotificationManager.IMPORTANCE_HIGH,
                ).apply {
                    description = "Ascending bullish chime when 4H, 1H, 15m & 5m closed candles all align in BUY states (S2/S3/S6)"
                    setSound(rawToneUri(context, R.raw.tone_buy_align), ringtoneAttrs)
                    enableVibration(true)
                    vibrationPattern = longArrayOf(0L, 120L, 80L, 220L)
                }

                val sellAlign = NotificationChannel(
                    SELL_ALIGN_CHANNEL_ID,
                    "4-TF All-Sell Alignment Ringtone",
                    NotificationManager.IMPORTANCE_HIGH,
                ).apply {
                    description = "Descending bearish chime when 4H, 1H, 15m & 5m closed candles all align in SELL states (S5/S7/S8)"
                    setSound(rawToneUri(context, R.raw.tone_sell_align), ringtoneAttrs)
                    enableVibration(true)
                    vibrationPattern = longArrayOf(0L, 200L, 100L, 200L, 100L, 320L)
                }

                nm.createNotificationChannel(alerts)
                nm.createNotificationChannel(buyAlign)
                nm.createNotificationChannel(sellAlign)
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

        /**
         * Shared foreground + background evaluator for 4-TF unanimous alignment (4H · 1H · 15m · 5m closed candles).
         * Fires once upon transitioning into ALL_BUY or ALL_SELL, and resets cleanly when alignment breaks.
         */
        fun evaluateAndNotifyUnanimous(
            context: Context,
            prefs: MonitorPrefs,
            cfg: MonitorConfig,
            bundle: MarketBundle,
        ): MonitorConfig {
            val status = PlaybookRouter.evaluateFourTfAlignment(
                h4 = bundle.snapshots.getValue(Timeframe.H4).closed.state,
                h1 = bundle.snapshots.getValue(Timeframe.H1).closed.state,
                m15 = bundle.snapshots.getValue(Timeframe.M15).closed.state,
                m5 = bundle.snapshots.getValue(Timeframe.M5).closed.state,
            )
            val newKey = status.alignment.name
            if (newKey == cfg.lastUnanimousAlignment) {
                return cfg
            }
            if (status.alignment == UnanimousAlignment.NONE) {
                val cleared = cfg.copy(lastUnanimousAlignment = UnanimousAlignment.NONE.name)
                prefs.save(cleared)
                return cleared
            }
            if (!cfg.unanimousAlertEnabled || !canPostNotifications(context)) {
                return cfg
            }
            postUnanimousAlert(
                context = context,
                symbol = cfg.symbol,
                livePrice = bundle.livePrice,
                status = status,
            )
            val localTime = formatNowLocal()
            val summary = "$localTime · ${cfg.symbol} ${PlaybookRouter.formatPrice(bundle.livePrice)} · ${status.alignment.label} (${status.summaryLine})"
            val updated = cfg.copy(
                lastUnanimousAlignment = newKey,
                lastAlertSummary = summary,
            )
            prefs.save(updated)
            return updated
        }

        fun postUnanimousAlert(
            context: Context,
            symbol: String,
            livePrice: Double,
            status: FourTfAlignmentStatus,
            isTest: Boolean = false,
        ) {
            if (!canPostNotifications(context)) return
            ensureAlertChannels(context)
            val isBuy = status.alignment == UnanimousAlignment.ALL_BUY
            val channelId = if (isBuy) BUY_ALIGN_CHANNEL_ID else SELL_ALIGN_CHANNEL_ID
            val soundUri = rawToneUri(context, if (isBuy) R.raw.tone_buy_align else R.raw.tone_sell_align)
            val prefix = if (isTest) "Test · " else ""
            val title = if (isBuy) {
                "${prefix}ALL-4 BUY ALIGNED · $symbol (${PlaybookRouter.formatPrice(livePrice)})"
            } else {
                "${prefix}ALL-4 SELL ALIGNED · $symbol (${PlaybookRouter.formatPrice(livePrice)})"
            }
            val body = if (isBuy) {
                "All 4 TFs closed in BUY states (S2/S3/S6): ${status.summaryLine}"
            } else {
                "All 4 TFs closed in SELL states (S5/S7/S8): ${status.summaryLine}"
            }

            val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            val n = NotificationCompat.Builder(context, channelId)
                .setSmallIcon(R.drawable.ic_stat_macd)
                .setContentTitle(title)
                .setContentText(body)
                .setStyle(NotificationCompat.BigTextStyle().bigText(body))
                .setSound(soundUri)
                .setVibrate(if (isBuy) longArrayOf(0L, 120L, 80L, 220L) else longArrayOf(0L, 200L, 100L, 200L, 100L, 320L))
                .setCategory(NotificationCompat.CATEGORY_ALARM)
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setAutoCancel(true)
                .setContentIntent(openAppIntent(context))
                .build()
            nm.notify(ALIGN_NOTIFICATION_ID, n)
        }

        fun postSignalAlert(context: Context, title: String, body: String) {
            if (!canPostNotifications(context)) return
            ensureAlertChannels(context)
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
