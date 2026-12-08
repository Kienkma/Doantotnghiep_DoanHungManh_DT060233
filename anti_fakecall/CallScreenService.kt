package com.example.anti_fakecall

import android.telecom.Call
import android.telecom.CallScreeningService

/**
 * Chặn cuộc gọi đến theo danh sách đầu số của người dùng.
 * Thứ tự quyết định:
 *  1. Cuộc gọi đi ra hoặc không khớp đầu số nào  -> cho qua.
 *  2. Số có trong danh bạ điện thoại            -> cho qua (người quen).
 *  3. Số là người thân trong danh sách app      -> cho qua.
 *  4. Còn lại khớp đầu số đang bật              -> từ chối.
 * Chỉ hoạt động khi ứng dụng được cấp vai trò "Ứng dụng sàng lọc cuộc gọi" (ROLE_CALL_SCREENING).
 */
class CallScreenService : CallScreeningService() {

    override fun onScreenCall(callDetails: Call.Details) {
        val allow = CallScreeningService.CallResponse.Builder().build()
        if (callDetails.callDirection != Call.Details.DIRECTION_INCOMING) {
            respondToCall(callDetails, allow)
            return
        }
        val number = callDetails.handle?.schemeSpecificPart
        val rule = BlockListStore.match(applicationContext, number)
        if (rule == null) {
            respondToCall(callDetails, allow)
            return
        }
        if (ContactChecker.isInContacts(applicationContext, number) ||
            BlockListStore.isRelative(applicationContext, number)) {
            respondToCall(callDetails, allow)
            return
        }
        BlockListStore.addHistory(applicationContext, number.orEmpty(), rule.pattern)
        NotificationHelper.showBlocked(applicationContext, number.orEmpty(), PhoneNumber.displayPattern(rule.pattern))
        val block = CallScreeningService.CallResponse.Builder()
            .setDisallowCall(true)
            .setRejectCall(true)
            .setSkipNotification(true)
            .build()
        respondToCall(callDetails, block)
    }
}
