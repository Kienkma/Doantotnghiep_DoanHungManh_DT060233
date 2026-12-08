package com.example.anti_fakecall

/** Chuẩn hóa số điện thoại về dạng 0xxxxxxxxx, khớp với server và Raspberry Pi. */
object PhoneNumber {
    private val NON_DIGIT = Regex("[^0-9+]")
    private val VN_MOBILE = Regex("^0[35789]\\d{8}$")

    fun normalize(raw: String?): String {
        if (raw.isNullOrBlank()) return ""
        var clean = raw.trim().replace(NON_DIGIT, "")
        if (clean.startsWith("+84")) {
            clean = "0" + clean.substring(3)
        } else if (clean.startsWith("84") && clean.length > 9) {
            clean = "0" + clean.substring(2)
        }
        return clean
    }

    fun isValidMobile(normalized: String): Boolean = VN_MOBILE.matches(normalized)

    private val PATTERN = Regex("^\\+?[0-9]{2,15}$")

    /** Các dạng của một số dùng để so khớp đầu số: dạng quốc tế (+xx...) và dạng trong nước (0...). */
    fun forms(raw: String?): List<String> {
        if (raw.isNullOrBlank()) return emptyList()
        val clean = raw.trim().replace(NON_DIGIT, "")
        if (clean.isEmpty()) return emptyList()
        val intl = when {
            clean.startsWith("+") -> clean
            clean.startsWith("00") -> "+" + clean.substring(2)
            else -> clean
        }
        val result = mutableListOf(intl)
        if (intl.startsWith("+84")) {
            result.add("0" + intl.substring(3))
        } else if (intl.startsWith("84") && intl.length > 9) {
            result.add("0" + intl.substring(2))
        }
        return result
    }

    /** Đưa đầu số người dùng nhập về dạng chuẩn: bỏ khoảng trắng, 00xx thành +xx, +84xxx thành 0xxx. */
    fun normalizePattern(raw: String?): String {
        val f = forms(raw)
        return if (f.size > 1) f[1] else (f.firstOrNull() ?: "")
    }

    fun isValidPattern(pattern: String): Boolean = PATTERN.matches(pattern)

    /** Hiển thị đầu số trong nước kèm dạng quốc tế tương đương: 024 thành "024 / +8424". */
    fun displayPattern(pattern: String): String =
        if (pattern.startsWith("0") && pattern.length >= 2) pattern + " / +84" + pattern.substring(1) else pattern
}
