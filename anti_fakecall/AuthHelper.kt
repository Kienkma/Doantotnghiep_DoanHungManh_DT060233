package com.example.anti_fakecall

import android.content.Context
import android.content.Intent
import android.widget.Toast

object AuthHelper {
    /** Phiên hết hạn hoặc đăng xuất: dừng Khiên, xóa phiên, quay về màn hình đăng nhập. */
    fun forceLogout(context: Context, showExpiredToast: Boolean = true) {
        context.stopService(Intent(context, CallProtectionService::class.java))
        SessionManager.clearSession(context)
        BlockListStore.clear(context)
        val intent = Intent(context, LoginActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)
        }
        context.startActivity(intent)
        if (showExpiredToast) Toast.makeText(context, R.string.session_expired, Toast.LENGTH_LONG).show()
    }
}
