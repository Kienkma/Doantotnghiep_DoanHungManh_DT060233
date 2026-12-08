package com.example.anti_fakecall

import android.content.Context
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit

/** Địa chỉ server và OkHttpClient dùng chung (singleton, tự gắn token đăng nhập). */
object AppConfig {
    private const val PREF_NAME = "ServerConfig"
    private const val KEY_SERVER_URL = "server_url"

    @Volatile
    private var appContext: Context? = null

    fun init(context: Context) {
        appContext = context.applicationContext
    }

    private val _client: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(20, TimeUnit.SECONDS)
            .writeTimeout(30, TimeUnit.SECONDS)
            .addInterceptor { chain ->
                val builder = chain.request().newBuilder().header("ngrok-skip-browser-warning", "true")
                val ctx = appContext
                if (ctx != null) {
                    val token = SessionManager.token(ctx)
                    if (token.isNotBlank()) builder.header("Authorization", "Bearer $token")
                }
                chain.proceed(builder.build())
            }
            .build()
    }

    fun setServerUrl(context: Context, url: String) {
        val clean = url.trim().trimEnd('/')
        require(clean.startsWith("https://", true)) { context.getString(R.string.err_https_only) }
        require(android.net.Uri.parse(clean).host != null) { context.getString(R.string.err_url_invalid) }
        context.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE).edit()
            .putString(KEY_SERVER_URL, clean).apply()
    }

    fun getServerUrl(context: Context): String =
        context.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE).getString(KEY_SERVER_URL, "") ?: ""

    fun hasConfigured(context: Context): Boolean = getServerUrl(context).isNotBlank()

    fun getClient(): OkHttpClient = _client
}
