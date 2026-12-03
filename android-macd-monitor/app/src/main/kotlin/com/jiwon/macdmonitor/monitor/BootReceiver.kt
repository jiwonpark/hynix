package com.jiwon.macdmonitor.monitor

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * Re-arms 5-minute candle-close alarms and WorkManager watchdog after device reboot or app update.
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent?) {
        val action = intent?.action ?: return
        if (action == Intent.ACTION_BOOT_COMPLETED || action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            SignalCheckWorker.syncSchedules(context.applicationContext)
        }
    }
}
