package com.example.anti_fakecall

import android.content.Context
import android.content.SharedPreferences

/** Quản lý phiên đăng nhập, công tắc Khiên và trạng thái cuộc gọi đang diễn ra. */
object SessionManager {
    private const val PREFS = "app_prefs"
    private const val KEY_USER = "SAVED_USER"
    private const val KEY_TOKEN = "AUTH_TOKEN"
    private const val KEY_SHIELD = "SHIELD_ENABLED"
    private const val KEY_RINGING = "IS_RINGING"
    private const val KEY_OFFHOOK = "IS_OFFHOOK"
    private const val KEY_PHONE = "SAVED_CALLER_PHONE"

    private fun prefs(context: Context): SharedPreferences =
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun username(context: Context): String = prefs(context).getString(KEY_USER, "") ?: ""
    fun token(context: Context): String = prefs(context).getString(KEY_TOKEN, "") ?: ""
    fun isLoggedIn(context: Context): Boolean = username(context).isNotBlank() && token(context).isNotBlank()

    fun saveLogin(context: Context, username: String, token: String) {
        prefs(context).edit().putString(KEY_USER, username).putString(KEY_TOKEN, token).apply()
    }

    fun isShieldEnabled(context: Context): Boolean = prefs(context).getBoolean(KEY_SHIELD, false)
    fun setShieldEnabled(context: Context, enabled: Boolean) {
        prefs(context).edit().putBoolean(KEY_SHIELD, enabled).apply()
    }

    // ---- trạng thái cuộc gọi ----
    fun isRinging(context: Context): Boolean = prefs(context).getBoolean(KEY_RINGING, false)
    fun isOffhook(context: Context): Boolean = prefs(context).getBoolean(KEY_OFFHOOK, false)
    fun callerPhone(context: Context): String = prefs(context).getString(KEY_PHONE, "") ?: ""

    /** Số gọi đến có thể rỗng (số ẩn hoặc chưa cấp quyền đọc nhật ký cuộc gọi). */
    fun onRinging(context: Context, phone: String) {
        prefs(context).edit().putBoolean(KEY_RINGING, true).putBoolean(KEY_OFFHOOK, false).putString(KEY_PHONE, phone).apply()
    }

    fun onOffhook(context: Context) {
        prefs(context).edit().putBoolean(KEY_OFFHOOK, true).apply()
    }

    fun resetCall(context: Context) {
        prefs(context).edit().putBoolean(KEY_RINGING, false).putBoolean(KEY_OFFHOOK, false).putString(KEY_PHONE, "").apply()
    }

    /** Đăng xuất: xóa toàn bộ phiên, công tắc Khiên và trạng thái cuộc gọi. */
    fun clearSession(context: Context) {
        prefs(context).edit().clear().apply()
    }
}
