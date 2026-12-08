package com.example.anti_fakecall

import android.app.Application

/** Khởi tạo một lần: cấu hình HTTP client và các kênh thông báo. */
class AntiFakeApp : Application() {
    override fun onCreate() {
        super.onCreate()
        AppConfig.init(this)
        NotificationHelper.createChannels(this)
    }
}
