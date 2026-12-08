package com.example.anti_fakecall

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.ContactsContract
import androidx.core.content.ContextCompat

/** Kiểm tra số gọi đến có trong danh bạ điện thoại hay không (cần quyền READ_CONTACTS). */
object ContactChecker {

    fun hasPermission(context: Context): Boolean =
        ContextCompat.checkSelfPermission(context, Manifest.permission.READ_CONTACTS) ==
            PackageManager.PERMISSION_GRANTED

    /**
     * Trả về true nếu số (hoặc dạng tương đương 0xxx / +84xxx) có trong danh bạ.
     * Không có quyền hoặc lỗi truy vấn thì trả về false và app giữ hành vi chặn như cũ.
     */
    fun isInContacts(context: Context, rawNumber: String?): Boolean {
        if (rawNumber.isNullOrBlank() || !hasPermission(context)) return false
        val forms = PhoneNumber.forms(rawNumber)
        if (forms.isEmpty()) return false
        return try {
            for (form in forms) {
                val uri = Uri.withAppendedPath(ContactsContract.PhoneLookup.CONTENT_FILTER_URI, Uri.encode(form))
                context.contentResolver.query(
                    uri,
                    arrayOf(ContactsContract.PhoneLookup._ID),
                    null, null, null
                )?.use { cursor ->
                    if (cursor.moveToFirst()) return true
                }
            }
            false
        } catch (e: SecurityException) {
            false
        } catch (e: Exception) {
            false
        }
    }
}
