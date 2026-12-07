package com.jiwon.macdmonitor.monitor

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.jiwon.macdmonitor.data.MonitorPrefs

/** The receiver only schedules work. Network requests outlive its broadcast lifetime safely. */
class AlignmentCheckReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        if (intent?.action != ACTION_CHECK_ALIGNMENT) return
        val appCtx = context.applicationContext
        val cfg = MonitorPrefs(appCtx).load()
        if (!cfg.isAnyBackgroundAlertEnabled || !cfg.shouldUseFiveMinuteAlarm) {
            SignalCheckWorker.cancel5mAlarm(appCtx)
            return
        }
        SignalCheckWorker.scheduleNext5mAlarm(appCtx)
        SignalCheckWorker.enqueueConnectedRetry(appCtx)
    }

    companion object {
        const val ACTION_CHECK_ALIGNMENT = "com.jiwon.macdmonitor.action.CHECK_5M_ALIGNMENT"
    }
}
