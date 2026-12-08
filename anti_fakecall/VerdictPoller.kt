package com.example.anti_fakecall

import android.content.Context
import android.os.Handler
import android.os.Looper

/**
 * Hỏi kết quả phân tích sau khi gác máy: chờ 2 giây, rồi hỏi mỗi 1 giây, tối đa 9 lần.
 * Chạy trên tiến trình đang được Khiên bảo vệ (foreground service) giữ sống nên không cần goAsync().
 */
object VerdictPoller {
    private const val FIRST_DELAY_MS = 2000L
    private const val INTERVAL_MS = 1000L
    private const val MAX_ATTEMPTS = 9

    private val handler = Handler(Looper.getMainLooper())
    private var generation = 0

    fun start(context: Context) {
        val app = context.applicationContext
        generation += 1                       // hủy vòng hỏi cũ nếu còn
        val gen = generation
        handler.postDelayed({ poll(app, gen, 1) }, FIRST_DELAY_MS)
    }

    private fun poll(app: Context, gen: Int, attempt: Int) {
        if (gen != generation) return
        ApiClient.checkVerdict(app) { r ->
            if (gen == generation) handleResult(app, gen, attempt, r)
        }
    }

    private fun handleResult(app: Context, gen: Int, attempt: Int, r: ApiResult) {
        if (r.unauthorized) {
            NotificationHelper.showInfo(app, R.string.noti_session_title, R.string.noti_session_text)
            return
        }
        val verdict = if (r.ok) r.json()?.optString("verdict").orEmpty() else ""
        if (verdict.isNotBlank() && verdict != "PENDING") {
            NotificationHelper.showVerdict(app, verdict)
            return
        }
        if (attempt >= MAX_ATTEMPTS) {
            if (r.ok) {
                NotificationHelper.showInfo(app, R.string.noti_timeout_title, R.string.noti_timeout_text)
            } else {
                NotificationHelper.showInfo(app, R.string.noti_network_title, R.string.noti_network_text)
            }
            return
        }
        handler.postDelayed({ poll(app, gen, attempt + 1) }, INTERVAL_MS)
    }
}
