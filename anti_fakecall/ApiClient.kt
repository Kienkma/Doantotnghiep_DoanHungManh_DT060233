package com.example.anti_fakecall

import android.content.Context
import android.os.Handler
import android.os.Looper
import okhttp3.Call
import okhttp3.Callback
import okhttp3.FormBody
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.Response
import org.json.JSONObject
import java.io.File
import java.io.IOException

/** Kết quả một lần gọi API; luôn được trả về trên luồng giao diện (main thread). */
data class ApiResult(
    val ok: Boolean,
    val code: Int,
    val body: String,
    val networkError: String? = null
) {
    val unauthorized: Boolean get() = code == 401

    fun json(): JSONObject? = try {
        JSONObject(body)
    } catch (e: Exception) {
        null
    }

    fun message(default: String): String {
        val m = json()?.optString("message").orEmpty()
        return if (m.isNotBlank()) m else default
    }
}

/** Toàn bộ lời gọi tới server nằm ở đây; Activity/Receiver không tự dựng request nữa. */
object ApiClient {
    private val main = Handler(Looper.getMainLooper())

    private fun execute(context: Context, build: (String) -> Request, onResult: (ApiResult) -> Unit) {
        val base = AppConfig.getServerUrl(context)
        if (base.isBlank()) {
            main.post { onResult(ApiResult(false, 0, "", context.getString(R.string.err_server_not_set))) }
            return
        }
        val request = try {
            build(base)
        } catch (e: IllegalArgumentException) {
            main.post { onResult(ApiResult(false, 0, "", context.getString(R.string.err_url_invalid))) }
            return
        }
        AppConfig.getClient().newCall(request).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) {
                main.post { onResult(ApiResult(false, 0, "", e.message ?: "IO")) }
            }

            override fun onResponse(call: Call, response: Response) {
                val ok = response.isSuccessful
                val code = response.code
                val text = response.use {
                    try {
                        it.body?.string().orEmpty()
                    } catch (e: IOException) {
                        ""
                    }
                }
                main.post { onResult(ApiResult(ok, code, text)) }
            }
        })
    }

    private fun form(vararg pairs: Pair<String, String>): FormBody {
        val b = FormBody.Builder()
        for ((k, v) in pairs) b.add(k, v)
        return b.build()
    }

    fun login(context: Context, username: String, password: String, onResult: (ApiResult) -> Unit) =
        execute(context, { base ->
            Request.Builder().url("$base/api/login").post(form("username" to username, "password" to password)).build()
        }, onResult)

    fun register(context: Context, fullName: String, username: String, password: String, onResult: (ApiResult) -> Unit) =
        execute(context, { base ->
            Request.Builder().url("$base/api/register")
                .post(form("full_name" to fullName, "username" to username, "password" to password)).build()
        }, onResult)

    fun getRelatives(context: Context, onResult: (ApiResult) -> Unit) =
        execute(context, { base ->
            val url = "$base/api/get_relatives".toHttpUrl().newBuilder()
                .addQueryParameter("username", SessionManager.username(context)).build()
            Request.Builder().url(url).get().build()
        }, onResult)

    fun uploadRelative(context: Context, name: String, phone: String, file: File, onResult: (ApiResult) -> Unit) =
        execute(context, { base ->
            val body = MultipartBody.Builder().setType(MultipartBody.FORM)
                .addFormDataPart("username", SessionManager.username(context))
                .addFormDataPart("relative_name", name)
                .addFormDataPart("relative_phone", phone)
                .addFormDataPart("audio", "voice_sample.wav", file.asRequestBody("audio/wav".toMediaType()))
                .build()
            Request.Builder().url("$base/api/upload").post(body).build()
        }, onResult)

    fun deleteRelative(context: Context, phone: String, onResult: (ApiResult) -> Unit) =
        execute(context, { base ->
            Request.Builder().url("$base/api/delete_relative")
                .post(form("username" to SessionManager.username(context), "relative_phone" to phone)).build()
        }, onResult)

    fun updatePassword(context: Context, oldPassword: String, newPassword: String, onResult: (ApiResult) -> Unit) =
        execute(context, { base ->
            Request.Builder().url("$base/api/update_user_password")
                .post(form("username" to SessionManager.username(context), "old_password" to oldPassword, "new_password" to newPassword)).build()
        }, onResult)

    fun reportCallStarted(context: Context, phone: String, onResult: (ApiResult) -> Unit = {}) =
        execute(context, { base ->
            Request.Builder().url("$base/api/report_call")
                .post(form("username" to SessionManager.username(context), "caller_phone" to phone)).build()
        }, onResult)

    fun reportCallEnded(context: Context, phone: String, onResult: (ApiResult) -> Unit) =
        execute(context, { base ->
            Request.Builder().url("$base/api/report_call_ended")
                .post(form("username" to SessionManager.username(context), "caller_phone" to phone)).build()
        }, onResult)

    fun checkVerdict(context: Context, onResult: (ApiResult) -> Unit) =
        execute(context, { base ->
            val url = "$base/api/check_call_verdict".toHttpUrl().newBuilder()
                .addQueryParameter("username", SessionManager.username(context)).build()
            Request.Builder().url(url).get().build()
        }, onResult)

    // ---- danh sách chặn số theo đầu số ----
    fun getBlocklist(context: Context, onResult: (ApiResult) -> Unit) =
        execute(context, { base ->
            val url = "$base/api/get_blocklist".toHttpUrl().newBuilder()
                .addQueryParameter("username", SessionManager.username(context)).build()
            Request.Builder().url(url).get().build()
        }, onResult)

    fun addBlockRule(context: Context, pattern: String, note: String, onResult: (ApiResult) -> Unit) =
        execute(context, { base ->
            Request.Builder().url("$base/api/add_block_rule")
                .post(form("username" to SessionManager.username(context), "pattern" to pattern, "note" to note)).build()
        }, onResult)

    fun removeBlockRule(context: Context, pattern: String, onResult: (ApiResult) -> Unit) =
        execute(context, { base ->
            Request.Builder().url("$base/api/remove_block_rule")
                .post(form("username" to SessionManager.username(context), "pattern" to pattern)).build()
        }, onResult)

    fun toggleBlockRule(context: Context, pattern: String, enabled: Boolean, onResult: (ApiResult) -> Unit) =
        execute(context, { base ->
            Request.Builder().url("$base/api/toggle_block_rule")
                .post(form("username" to SessionManager.username(context), "pattern" to pattern, "enabled" to (if (enabled) "1" else "0"))).build()
        }, onResult)

    fun resetBlockDefaults(context: Context, onResult: (ApiResult) -> Unit) =
        execute(context, { base ->
            Request.Builder().url("$base/api/reset_block_defaults")
                .post(form("username" to SessionManager.username(context))).build()
        }, onResult)
}
