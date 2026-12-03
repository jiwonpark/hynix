package com.jiwon.macdmonitor.monitor

import android.Manifest
import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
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
        val ok = runBackgroundCheck(applicationContext, source = "workmanager")
        return if (ok) Result.success() else Result.retry()
    }

    companion object {
        private const val WORK_NAME = "macd_8state_periodic_check"
        private const val RETRY_WORK_NAME = "macd_8state_retry_check"
        private const val ALERT_CHANNEL_ID = "macd_signal_alerts"
        private const val LEGACY_BUY_ALIGN_CHANNEL_ID = "macd_align_buy_v1"
        private const val LEGACY_SELL_ALIGN_CHANNEL_ID = "macd_align_sell_v1"
        private const val BUY_ALIGN_CHANNEL_ID = "macd_align_buy_v2"
        private const val SELL_ALIGN_CHANNEL_ID = "macd_align_sell_v2"
        private const val ALERT_NOTIFICATION_ID = 4102
        private const val ALIGN_NOTIFICATION_ID = 4103
        private const val ALARM_REQUEST_CODE = 4205
        private const val FORMING_COOLDOWN_MS = 5L * 60_000L

        private val evalLock = Any()

        /**
         * Synchronizes both the 5-minute candle-close AlarmManager chain (setAndAllowWhileIdle,
         * Play-compliant without SCHEDULE_EXACT_ALARM) and the durable WorkManager watchdog.
         */
        fun syncSchedules(context: Context, config: MonitorConfig = MonitorPrefs(context).load()) {
            val appCtx = context.applicationContext
            ensureAlertChannels(appCtx)
            if (!config.isAnyBackgroundAlertEnabled) {
                cancel5mAlarm(appCtx)
                WorkManager.getInstance(appCtx).cancelUniqueWork(WORK_NAME)
                WorkManager.getInstance(appCtx).cancelUniqueWork(RETRY_WORK_NAME)
                return
            }

            if (config.shouldUseFiveMinuteAlarm) {
                scheduleNext5mAlarm(appCtx)
            } else {
                cancel5mAlarm(appCtx)
            }

            val periodicMin = if (config.shouldUseFiveMinuteAlarm || config.backgroundIntervalMinutes < 60) 15L else 60L
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val request = PeriodicWorkRequestBuilder<SignalCheckWorker>(periodicMin, TimeUnit.MINUTES)
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(appCtx).enqueueUniquePeriodicWork(
                WORK_NAME,
                ExistingPeriodicWorkPolicy.UPDATE,
                request,
            )
        }

        fun nextFiveMinuteTriggerMs(nowMs: Long = System.currentTimeMillis()): Long {
            val intervalMs = 5L * 60_000L
            val closeBufferMs = 5_000L // +5s after :00/:05/:10... so Binance finalizes closed candle
            val nextBoundary = ((nowMs / intervalMs) + 1L) * intervalMs
            return nextBoundary + closeBufferMs
        }

        private fun alarmPendingIntent(context: Context): PendingIntent {
            val intent = Intent(context.applicationContext, AlignmentCheckReceiver::class.java).apply {
                action = AlignmentCheckReceiver.ACTION_CHECK_ALIGNMENT
            }
            return PendingIntent.getBroadcast(
                context.applicationContext,
                ALARM_REQUEST_CODE,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
        }

        fun scheduleNext5mAlarm(context: Context, nowMs: Long = System.currentTimeMillis()): Long {
            val appCtx = context.applicationContext
            val am = appCtx.getSystemService(Context.ALARM_SERVICE) as AlarmManager
            val triggerAtMs = nextFiveMinuteTriggerMs(nowMs)
            am.setAndAllowWhileIdle(
                AlarmManager.RTC_WAKEUP,
                triggerAtMs,
                alarmPendingIntent(appCtx),
            )
            return triggerAtMs
        }

        fun cancel5mAlarm(context: Context) {
            val appCtx = context.applicationContext
            val am = appCtx.getSystemService(Context.ALARM_SERVICE) as AlarmManager
            am.cancel(alarmPendingIntent(appCtx))
        }

        fun enqueueConnectedRetry(context: Context) {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val req = OneTimeWorkRequestBuilder<SignalCheckWorker>()
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(context.applicationContext).enqueueUniqueWork(
                RETRY_WORK_NAME,
                ExistingWorkPolicy.REPLACE,
                req,
            )
        }

        suspend fun runBackgroundCheck(context: Context, source: String): Boolean {
            val appCtx = context.applicationContext
            val prefs = MonitorPrefs(appCtx)
            var cfg = prefs.load()
            if (!cfg.isAnyBackgroundAlertEnabled) {
                return true
            }

            // Self-heal the 5m alarm chain on every WorkManager/manual execution
            if (cfg.shouldUseFiveMinuteAlarm) {
                scheduleNext5mAlarm(appCtx)
            }

            return try {
                val repo = BinanceRepository()
                val bundle = repo.fetchAllTimeframes(cfg.symbol, limit = 200)

                // 1. Evaluate 4-TF Unanimous Buy / Sell Alignment with Doze catch-up
                cfg = evaluateAndNotifyUnanimous(
                    context = appCtx,
                    prefs = prefs,
                    bundle = bundle,
                    syncPersist = true,
                )

                // 2. Evaluate Playbook action & price guardrails when Playbook monitor is enabled
                if (cfg.backgroundEnabled) {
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

                    val localTime = formatNowLocal()
                    val closedTs = m5.candle.closeTimeMs
                    val shouldNotify = (decision.action.isAlertWorthy || decision.priceAlerts.isNotEmpty()) &&
                        closedTs > cfg.lastAlertedCandleMs &&
                        canPostNotifications(appCtx)

                    if (shouldNotify) {
                        val extra = if (decision.priceAlerts.isNotEmpty()) " · ${decision.priceAlerts.joinToString(", ")}" else ""
                        val summary = "$localTime · ${cfg.symbol} ${PlaybookRouter.formatPrice(bundle.livePrice)} · ${decision.headline}$extra"
                        postSignalAlert(
                            context = appCtx,
                            title = "${cfg.symbol}: ${decision.headline}",
                            body = "${PlaybookRouter.formatPrice(bundle.livePrice)} — ${decision.detail}$extra",
                        )
                        cfg = cfg.copy(lastAlertedCandleMs = closedTs, lastAlertSummary = summary)
                    }
                }

                synchronized(evalLock) {
                    val latest = prefs.load().copy(
                        lastAlertedCandleMs = cfg.lastAlertedCandleMs,
                        lastAlertSummary = cfg.lastAlertSummary,
                        lastBgCheckMs = System.currentTimeMillis(),
                        lastBgCheckSource = source,
                        lastBgError = null,
                    )
                    prefs.saveSync(latest)
                }
                true
            } catch (e: Exception) {
                synchronized(evalLock) {
                    val latest = prefs.load().copy(
                        lastBgCheckMs = System.currentTimeMillis(),
                        lastBgCheckSource = source,
                        lastBgError = e.message ?: e.javaClass.simpleName,
                    )
                    prefs.saveSync(latest)
                }
                false
            }
        }

        private fun formatNowLocal(): String = formatEpochLocal(System.currentTimeMillis())

        fun formatEpochLocal(epochMs: Long): String =
            DateTimeFormatter.ofPattern("HH:mm z", Locale.getDefault())
                .withZone(ZoneId.systemDefault())
                .format(Instant.ofEpochMilli(epochMs))

        fun hasNotificationPermission(context: Context): Boolean {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return true
            return ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED
        }

        fun canPostNotifications(context: Context): Boolean =
            hasNotificationPermission(context) &&
                NotificationManagerCompat.from(context.applicationContext).areNotificationsEnabled()

        fun isBatteryUnrestricted(context: Context): Boolean {
            val pm = context.applicationContext.getSystemService(Context.POWER_SERVICE) as PowerManager
            return pm.isIgnoringBatteryOptimizations(context.packageName)
        }

        private fun rawToneUri(context: Context, rawResId: Int): Uri {
            // Stable name-based URI survives R.id shifts across app updates while referencing rawResId directly
            val entryName = context.resources.getResourceEntryName(rawResId)
            return Uri.parse("android.resource://${context.packageName}/raw/$entryName")
        }

        fun ensureAlertChannels(context: Context) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager

                // Clean up legacy v1 channels so updated USAGE_NOTIFICATION + name-based URIs take effect
                nm.deleteNotificationChannel(LEGACY_BUY_ALIGN_CHANNEL_ID)
                nm.deleteNotificationChannel(LEGACY_SELL_ALIGN_CHANNEL_ID)

                val notifSoundAttrs = AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_NOTIFICATION)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                    .build()

                val alerts = NotificationChannel(
                    ALERT_CHANNEL_ID,
                    "MACD Signal Alerts",
                    NotificationManager.IMPORTANCE_HIGH,
                ).apply {
                    description = "Completed-candle alerts for ENTER / INCREASE / DECREASE / EXIT and price guardrails"
                    enableVibration(true)
                    lockscreenVisibility = Notification.VISIBILITY_PUBLIC
                }

                val buyAlign = NotificationChannel(
                    BUY_ALIGN_CHANNEL_ID,
                    "4-TF All-Buy Alignment Chime",
                    NotificationManager.IMPORTANCE_HIGH,
                ).apply {
                    description = "Ascending bullish chime when 4H, 1H, 15m & 5m align in BUY states (S2/S3/S6)"
                    setSound(rawToneUri(context, R.raw.tone_buy_align), notifSoundAttrs)
                    enableVibration(true)
                    vibrationPattern = longArrayOf(0L, 120L, 80L, 220L)
                    lockscreenVisibility = Notification.VISIBILITY_PUBLIC
                }

                val sellAlign = NotificationChannel(
                    SELL_ALIGN_CHANNEL_ID,
                    "4-TF All-Sell Alignment Chime",
                    NotificationManager.IMPORTANCE_HIGH,
                ).apply {
                    description = "Descending bearish chime when 4H, 1H, 15m & 5m align in SELL states (S5/S7/S8)"
                    setSound(rawToneUri(context, R.raw.tone_sell_align), notifSoundAttrs)
                    enableVibration(true)
                    vibrationPattern = longArrayOf(0L, 200L, 100L, 200L, 100L, 320L)
                    lockscreenVisibility = Notification.VISIBILITY_PUBLIC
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
         * Shared thread-safe evaluator for 4-TF unanimous alignment (4H · 1H · 15m · 5m).
         * Checks closed candles with up to 15m Doze catch-up, plus optional forming-bar alerts.
         */
        fun evaluateAndNotifyUnanimous(
            context: Context,
            prefs: MonitorPrefs,
            bundle: MarketBundle,
            syncPersist: Boolean = false,
        ): MonitorConfig = synchronized(evalLock) {
            val fresh = prefs.load()
            val prevAlign = runCatching { UnanimousAlignment.valueOf(fresh.lastUnanimousAlignment) }
                .getOrDefault(UnanimousAlignment.NONE)

            val catchUp = PlaybookRouter.evaluateFourTfAlignmentWithCatchUp(
                seriesByTf = bundle.seriesByTf,
                lastChecked5mCloseMs = fresh.lastChecked5mCloseMs,
                lastUnanimousAlignment = prevAlign,
                lastAlertedCandleMs = fresh.lastUnanimousCandleMs,
            ) ?: return@synchronized fresh

            var updated = fresh

            // 1. Primary: Closed-candle 4-TF unanimous alignment (with Doze catch-up)
            val triggered = catchUp.triggeredStatus
            if (triggered != null && fresh.unanimousAlertEnabled) {
                if (!canPostNotifications(context)) {
                    // Do NOT advance alignment state while permission is denied; retry once allowed
                    return@synchronized fresh
                }
                val candleTimeLabel = if (catchUp.isDelayedCatchUp) {
                    formatEpochLocal(catchUp.triggeredCandleCloseMs + 1L)
                } else {
                    null
                }
                postUnanimousAlert(
                    context = context,
                    symbol = fresh.symbol,
                    livePrice = bundle.livePrice,
                    status = triggered,
                    delayedCandleTime = candleTimeLabel,
                )
                val nowStr = formatNowLocal()
                val tag = if (candleTimeLabel != null) " (${candleTimeLabel} close)" else ""
                val summary = "$nowStr · ${fresh.symbol} ${PlaybookRouter.formatPrice(bundle.livePrice)} · ${triggered.alignment.label}$tag (${triggered.summaryLine})"
                updated = updated.copy(
                    lastUnanimousAlignment = catchUp.latest.alignment.name,
                    lastChecked5mCloseMs = catchUp.latest5mCloseMs,
                    lastUnanimousCandleMs = catchUp.triggeredCandleCloseMs,
                    lastAlertSummary = summary,
                )
                if (syncPersist) prefs.saveSync(updated) else prefs.save(updated)
                return@synchronized updated
            }

            // Advance baseline closed candle tracking when no closed alert fired
            val baselineChanged = updated.lastUnanimousAlignment != catchUp.latest.alignment.name ||
                updated.lastChecked5mCloseMs != catchUp.latest5mCloseMs
            if (baselineChanged) {
                updated = updated.copy(
                    lastUnanimousAlignment = catchUp.latest.alignment.name,
                    lastChecked5mCloseMs = catchUp.latest5mCloseMs,
                )
            }

            // 2. Optional: Live forming-candle 4-TF alignment preview (with 5-minute cooldown)
            if (fresh.unanimousAlertEnabled &&
                fresh.unanimousIncludeForming &&
                catchUp.latest.alignment == UnanimousAlignment.NONE &&
                canPostNotifications(context)
            ) {
                val formingStatus = PlaybookRouter.evaluateFourTfAlignment(
                    h4 = bundle.snapshots.getValue(Timeframe.H4).forming.state,
                    h1 = bundle.snapshots.getValue(Timeframe.H1).forming.state,
                    m15 = bundle.snapshots.getValue(Timeframe.M15).forming.state,
                    m5 = bundle.snapshots.getValue(Timeframe.M5).forming.state,
                )
                val nowMs = System.currentTimeMillis()
                if (formingStatus.alignment != UnanimousAlignment.NONE &&
                    nowMs - updated.lastFormingAlertMs >= FORMING_COOLDOWN_MS
                ) {
                    postUnanimousAlert(
                        context = context,
                        symbol = fresh.symbol,
                        livePrice = bundle.livePrice,
                        status = formingStatus,
                        isFormingPreview = true,
                    )
                    val nowStr = formatNowLocal()
                    val summary = "$nowStr · ${fresh.symbol} ${PlaybookRouter.formatPrice(bundle.livePrice)} · Forming ${formingStatus.alignment.label} (${formingStatus.summaryLine})"
                    updated = updated.copy(
                        lastFormingAlertMs = nowMs,
                        lastAlertSummary = summary,
                    )
                    if (syncPersist) prefs.saveSync(updated) else prefs.save(updated)
                    return@synchronized updated
                }
            }

            if (baselineChanged) {
                if (syncPersist) prefs.saveSync(updated) else prefs.save(updated)
            }
            updated
        }

        fun postUnanimousAlert(
            context: Context,
            symbol: String,
            livePrice: Double,
            status: FourTfAlignmentStatus,
            isTest: Boolean = false,
            isFormingPreview: Boolean = false,
            delayedCandleTime: String? = null,
        ) {
            if (!canPostNotifications(context)) return
            ensureAlertChannels(context)
            val isBuy = status.alignment == UnanimousAlignment.ALL_BUY
            val channelId = if (isBuy) BUY_ALIGN_CHANNEL_ID else SELL_ALIGN_CHANNEL_ID
            val soundUri = rawToneUri(context, if (isBuy) R.raw.tone_buy_align else R.raw.tone_sell_align)
            val prefix = when {
                isTest -> "Test · "
                isFormingPreview -> "Forming · "
                else -> ""
            }
            val title = if (isBuy) {
                "${prefix}ALL-4 BUY ALIGNED · $symbol (${PlaybookRouter.formatPrice(livePrice)})"
            } else {
                "${prefix}ALL-4 SELL ALIGNED · $symbol (${PlaybookRouter.formatPrice(livePrice)})"
            }
            val timingNote = when {
                isFormingPreview -> "Forming candles currently align"
                delayedCandleTime != null -> "Closed aligned at $delayedCandleTime (delayed wake)"
                else -> "All 4 TFs closed aligned"
            }
            val statesDesc = if (isBuy) "BUY (S2/S3/S6)" else "SELL (S5/S7/S8)"
            val body = "$timingNote in $statesDesc: ${status.summaryLine}"

            val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            val n = NotificationCompat.Builder(context, channelId)
                .setSmallIcon(R.drawable.ic_stat_macd)
                .setContentTitle(title)
                .setContentText(body)
                .setStyle(NotificationCompat.BigTextStyle().bigText(body))
                .setSound(soundUri)
                .setVibrate(if (isBuy) longArrayOf(0L, 120L, 80L, 220L) else longArrayOf(0L, 200L, 100L, 200L, 100L, 320L))
                .setCategory(NotificationCompat.CATEGORY_REMINDER)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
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
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setPriority(NotificationCompat.PRIORITY_HIGH)
                .setAutoCancel(true)
                .setContentIntent(openAppIntent(context))
                .build()
            nm.notify(ALERT_NOTIFICATION_ID, n)
        }
    }
}
