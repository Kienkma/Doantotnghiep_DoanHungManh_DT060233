package com.example.anti_fakecall

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.telephony.TelephonyManager

/**
 * Bắt trạng thái cuộc gọi: RINGING lưu số, OFFHOOK báo server, IDLE báo kết thúc rồi hỏi kết quả.
 * Chỉ xử lý cuộc gọi ĐẾN đã được nghe máy; cuộc gọi nhỡ hoặc từ chối chỉ xóa trạng thái.
 */
class CallReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != TelephonyManager.ACTION_PHONE_STATE_CHANGED) return
        // Khiên tắt hoặc đã đăng xuất thì bỏ qua hoàn toàn
        if (!SessionManager.isShieldEnabled(context) || !SessionManager.isLoggedIn(context)) return

        when (intent.getStringExtra(TelephonyManager.EXTRA_STATE)) {
            TelephonyManager.EXTRA_STATE_RINGING -> onRinging(context, intent)
            TelephonyManager.EXTRA_STATE_OFFHOOK -> onOffhook(context)
            TelephonyManager.EXTRA_STATE_IDLE -> onIdle(context)
        }
    }

    private fun onRinging(context: Context, intent: Intent) {
        @Suppress("DEPRECATION")
        val raw = intent.getStringExtra(TelephonyManager.EXTRA_INCOMING_NUMBER)
        val phone = PhoneNumber.normalize(raw)
        if (phone.isNotEmpty()) {
            SessionManager.onRinging(context, phone)
        } else if (!SessionManager.isRinging(context)) {
            // Số ẩn hoặc chưa cấp READ_CALL_LOG: vẫn theo dõi cuộc gọi với số rỗng
            SessionManager.onRinging(context, "")
        }
    }

    private fun onOffhook(context: Context) {
        if (!SessionManager.isRinging(context) || SessionManager.isOffhook(context)) return
        SessionManager.onOffhook(context)
        ApiClient.reportCallStarted(context.applicationContext, SessionManager.callerPhone(context))
    }

    private fun onIdle(context: Context) {
        val app = context.applicationContext
        val wasAnswered = SessionManager.isRinging(context) && SessionManager.isOffhook(context)
        val phone = SessionManager.callerPhone(context)
        SessionManager.resetCall(context)        // cuộc gọi nhỡ/từ chối cũng được dọn ở đây
        if (!wasAnswered) return

        ApiClient.reportCallEnded(app, phone) { r ->
            if (r.ok) {
                VerdictPoller.start(app)
            } else if (r.unauthorized) {
                NotificationHelper.showInfo(app, R.string.noti_session_title, R.string.noti_session_text)
            } else {
                NotificationHelper.showInfo(app, R.string.noti_network_title, R.string.noti_network_text)
            }
        }
    }
}
