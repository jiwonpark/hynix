package com.jiwon.macdmonitor.monitor

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.PowerManager
import com.jiwon.macdmonitor.data.MonitorPrefs
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/**
 * Fires right after each 5-minute candle close via AlarmManager.setAndAllowWhileIdle
 * (zero exact-alarm permission needed, Play Store compliant) so brief 5m 4-TF alignment
 * windows are caught promptly even while the phone screen is off.
 */
class AlignmentCheckReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent?) {
        if (intent?.action != ACTION_CHECK_ALIGNMENT) return

        val appCtx = context.applicationContext
        val cfg = MonitorPrefs(appCtx).load()
        if (!cfg.isAnyBackgroundAlertEnabled || !cfg.shouldUseFiveMinuteAlarm) {
            SignalCheckWorker.cancel5mAlarm(appCtx)
            return
        }

        // Always arm the next 5-minute candle-close alarm first so the chain never breaks
        SignalCheckWorker.scheduleNext5mAlarm(appCtx)

        val pendingResult = goAsync()
        val pm = appCtx.getSystemService(Context.POWER_SERVICE) as PowerManager
        val wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "macd8state:5m_check").apply {
            setReferenceCounted(false)
            acquire(10_000L)
        }

        CoroutineScope(SupervisorJob() + Dispatchers.IO).launch {
            try {
                val ok = withTimeoutOrNull(8_500L) {
                    SignalCheckWorker.runBackgroundCheck(appCtx, source = "5m-alarm")
                } ?: false
                if (!ok) {
                    SignalCheckWorker.enqueueConnectedRetry(appCtx)
                }
            } finally {
                runCatching {
                    if (wakeLock.isHeld) wakeLock.release()
                }
                pendingResult.finish()
            }
        }
    }

    companion object {
        const val ACTION_CHECK_ALIGNMENT = "com.jiwon.macdmonitor.action.CHECK_5M_ALIGNMENT"
    }
}
