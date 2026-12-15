package com.cctr.export.core

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import com.cctr.export.MainActivity
import kotlin.math.roundToInt

/**
 * 后台静默制版与导出前台服务（foregroundServiceType="dataSync"）。
 * 退到后台或锁屏时保活进程不被系统冻结，并在通知栏实时同步进度与取消入口。
 */
class ExportForegroundService : Service() {

    companion object {
        const val CHANNEL_PROGRESS = "zhijuan_export_progress"
        const val CHANNEL_DONE = "zhijuan_export_done"
        const val NOTIF_ID_PROGRESS = 10042
        const val NOTIF_ID_DONE = 10043

        const val ACTION_START = "com.cctr.export.action.START_EXPORT_FGS"
        const val ACTION_UPDATE = "com.cctr.export.action.UPDATE_EXPORT_FGS"
        const val ACTION_STOP = "com.cctr.export.action.STOP_EXPORT_FGS"
        const val ACTION_CANCEL = "com.cctr.export.action.CANCEL_EXPORT_FGS"

        const val EXTRA_TITLE = "extra_title"
        const val EXTRA_TEXT = "extra_text"
        const val EXTRA_PROGRESS = "extra_progress"

        fun ensureChannels(context: Context) {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
            val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return
            if (nm.getNotificationChannel(CHANNEL_PROGRESS) == null) {
                nm.createNotificationChannel(
                    NotificationChannel(
                        CHANNEL_PROGRESS,
                        "题库与讲义后台制版进度",
                        NotificationManager.IMPORTANCE_LOW
                    ).apply {
                        description = "切出应用或锁屏后在通知栏静默显示制版进度"
                        setShowBadge(false)
                    }
                )
            }
            if (nm.getNotificationChannel(CHANNEL_DONE) == null) {
                nm.createNotificationChannel(
                    NotificationChannel(
                        CHANNEL_DONE,
                        "题库与讲义导出完成提醒",
                        NotificationManager.IMPORTANCE_DEFAULT
                    ).apply {
                        description = "后台题库制版完成或异常时发出提醒"
                    }
                )
            }
        }

        private fun hasNotificationPermission(context: Context): Boolean {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return true
            return ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.POST_NOTIFICATIONS
            ) == PackageManager.PERMISSION_GRANTED
        }

        fun startOrUpdate(context: Context, title: String, text: String, progress: Float?, isInitialStart: Boolean = false) {
            val appCtx = context.applicationContext
            ensureChannels(appCtx)
            val intent = Intent(appCtx, ExportForegroundService::class.java).apply {
                action = if (isInitialStart) ACTION_START else ACTION_UPDATE
                putExtra(EXTRA_TITLE, title)
                putExtra(EXTRA_TEXT, text)
                putExtra(EXTRA_PROGRESS, progress ?: -1f)
            }
            runCatching {
                if (isInitialStart) {
                    ContextCompat.startForegroundService(appCtx, intent)
                } else {
                    appCtx.startService(intent)
                }
            }
        }

        fun stop(context: Context) {
            val appCtx = context.applicationContext
            runCatching {
                val intent = Intent(appCtx, ExportForegroundService::class.java).apply {
                    action = ACTION_STOP
                }
                appCtx.startService(intent)
            }
        }

        fun notifyFinished(context: Context, success: Boolean, title: String, message: String) {
            val appCtx = context.applicationContext
            ensureChannels(appCtx)
            if (!hasNotificationPermission(appCtx)) return
            val nm = appCtx.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return
            val openIntent = PendingIntent.getActivity(
                appCtx,
                0,
                Intent(appCtx, MainActivity::class.java).apply {
                    flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
                },
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            )
            val icon = if (success) android.R.drawable.stat_sys_download_done else android.R.drawable.stat_notify_error
            val notif = NotificationCompat.Builder(appCtx, CHANNEL_DONE)
                .setSmallIcon(icon)
                .setContentTitle(title)
                .setContentText(message)
                .setStyle(NotificationCompat.BigTextStyle().bigText(message))
                .setAutoCancel(true)
                .setContentIntent(openIntent)
                .build()
            runCatching { nm.notify(NOTIF_ID_DONE, notif) }
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        ensureChannels(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_CANCEL -> {
                ExportTaskManager.cancelCurrentExport(applicationContext)
                ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
                stopSelf()
                return START_NOT_STICKY
            }
            else -> {
                val title = intent?.getStringExtra(EXTRA_TITLE)?.takeIf { it.isNotBlank() } ?: "知卷 · 后台断点续跑"
                val text = intent?.getStringExtra(EXTRA_TEXT)?.takeIf { it.isNotBlank() } ?: "正在静默生成题库成稿…"
                val prog = intent?.getFloatExtra(EXTRA_PROGRESS, -1f)?.takeIf { it >= 0f }
                val notif = buildProgressNotification(title, text, prog)
                val fgsType = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
                } else {
                    0
                }
                ServiceCompat.startForeground(this, NOTIF_ID_PROGRESS, notif, fgsType)
                if (!ExportTaskManager.state.value.active &&
                    ExportCheckpointStore.loadMeta(applicationContext.filesDir) != null
                ) {
                    ExportTaskManager.resumeFromCheckpoint(applicationContext)
                }
                return START_REDELIVER_INTENT
            }
        }
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        super.onTaskRemoved(rootIntent)
        if (!ExportTaskManager.state.value.active) {
            MobileResourceReclaimer.releaseIdleResources(applicationContext, "task_removed")
            ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
            stopSelf()
        }
    }

    override fun onTimeout(startId: Int, fgsType: Int) {
        // 系统强制限时触发时不清除断点，允许用户重开后从断点无缝续跑
        ExportTaskManager.pauseForSystemTimeout(applicationContext)
        ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun buildProgressNotification(title: String, text: String, progress: Float?): Notification {
        val openIntent = PendingIntent.getActivity(
            this,
            1,
            Intent(this, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val cancelIntent = PendingIntent.getService(
            this,
            2,
            Intent(this, ExportForegroundService::class.java).apply { action = ACTION_CANCEL },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val builder = NotificationCompat.Builder(this, CHANNEL_PROGRESS)
            .setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle(title)
            .setContentText(text)
            .setOnlyAlertOnce(true)
            .setOngoing(true)
            .setSilent(true)
            .setContentIntent(openIntent)
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, "取消导出", cancelIntent)

        if (progress != null) {
            val pct = (progress.coerceIn(0f, 1f) * 100f).roundToInt()
            builder.setProgress(100, pct, false)
        } else {
            builder.setProgress(100, 0, true)
        }
        return builder.build()
    }
}
