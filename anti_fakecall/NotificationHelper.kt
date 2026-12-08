package com.example.anti_fakecall

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat

/** Tạo kênh thông báo một lần và hiển thị các cảnh báo kết quả cuộc gọi. */
object NotificationHelper {
    const val CHANNEL_SHIELD = "shield_channel"
    const val CHANNEL_ALERT = "alert_channel"
    const val ID_SHIELD = 1001
    const val ID_INFO = 2090

    private const val RED = 0xFFD32F2F.toInt()
    private const val GREEN = 0xFF2E7D32.toInt()
    private const val AMBER = 0xFFF9A825.toInt()
    private const val BLUE = 0xFF1976D2.toInt()
    private const val GRAY = 0xFF616161.toInt()

    fun createChannels(context: Context) {
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val shield = NotificationChannel(CHANNEL_SHIELD, context.getString(R.string.channel_shield_name), NotificationManager.IMPORTANCE_LOW)
        val alert = NotificationChannel(CHANNEL_ALERT, context.getString(R.string.channel_alert_name), NotificationManager.IMPORTANCE_HIGH).apply {
            enableVibration(true)
            vibrationPattern = longArrayOf(0, 500, 200, 500)
        }
        manager.createNotificationChannel(shield)
        manager.createNotificationChannel(alert)
    }

    /** Mỗi loại kết quả có ID riêng để cảnh báo mới không ghi đè cảnh báo loại khác. */
    fun showVerdict(context: Context, verdict: String) {
        when (verdict) {
            "DEEPFAKE" -> post(context, 2001, R.string.noti_deepfake_title, R.string.noti_deepfake_text, RED)
            "NOT_MATCHED" -> post(context, 2002, R.string.noti_not_matched_title, R.string.noti_not_matched_text, AMBER)
            "AUTHENTIC" -> post(context, 2003, R.string.noti_authentic_title, R.string.noti_authentic_text, GREEN)
            "IGNORED" -> Unit                       // số không thuộc người thân: không cảnh báo
            "NO_PROFILE" -> post(context, 2005, R.string.noti_no_profile_title, R.string.noti_no_profile_text, BLUE)
            else -> post(context, ID_INFO, R.string.noti_unknown_verdict_title, R.string.noti_unknown_verdict_text, BLUE)
        }
    }

    fun showInfo(context: Context, titleRes: Int, textRes: Int) =
        post(context, ID_INFO, titleRes, textRes, BLUE)

    /** Thông báo đã chặn một cuộc gọi làm phiền (mỗi số một thông báo). */
    fun showBlocked(context: Context, number: String, pattern: String) {
        val id = 3000 + (number.hashCode() and 0x3FF)
        postText(context, id, context.getString(R.string.noti_blocked_title),
            context.getString(R.string.noti_blocked_text, number, pattern), GRAY, NotificationCompat.PRIORITY_DEFAULT)
    }

    private fun canNotify(context: Context): Boolean =
        Build.VERSION.SDK_INT < 33 ||
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    private fun post(context: Context, id: Int, titleRes: Int, textRes: Int, color: Int) =
        postText(context, id, context.getString(titleRes), context.getString(textRes), color, NotificationCompat.PRIORITY_HIGH)

    private fun postText(context: Context, id: Int, title: String, text: String, color: Int, priority: Int) {
        if (!canNotify(context)) return
        val open = PendingIntent.getActivity(
            context, 0, Intent(context, LoginActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val notification = NotificationCompat.Builder(context, CHANNEL_ALERT)
            .setSmallIcon(android.R.drawable.ic_dialog_alert)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setColor(color)
            .setPriority(priority)
            .setCategory(NotificationCompat.CATEGORY_MESSAGE)
            .setAutoCancel(true)
            .setContentIntent(open)
            .build()
        try {
            NotificationManagerCompat.from(context).notify(id, notification)
        } catch (e: SecurityException) {
            // Người dùng đã thu hồi quyền thông báo
        }
    }
}
