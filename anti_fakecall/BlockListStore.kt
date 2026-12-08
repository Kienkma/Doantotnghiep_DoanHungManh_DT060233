package com.example.anti_fakecall

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

/** Một đầu số (hoặc số đầy đủ) cần chặn. */
data class BlockRule(val pattern: String, val note: String, val enabled: Boolean, val isDefault: Boolean)

data class BlockedCall(val number: String, val pattern: String, val time: Long)

/** So khớp số gọi đến với danh sách đầu số đang bật (hàm thuần, dễ kiểm thử). */
object BlockMatcher {
    fun match(rules: List<BlockRule>, rawNumber: String?): BlockRule? {
        val forms = PhoneNumber.forms(rawNumber)
        if (forms.isEmpty()) return null            // số ẩn không bị chặn
        for (rule in rules) {
            if (!rule.enabled || rule.pattern.isEmpty()) continue
            if (forms.any { it.startsWith(rule.pattern) }) return rule
        }
        return null
    }
}

/** Lưu bản sao danh sách chặn trên máy để CallScreenService hoạt động ngay cả khi mất mạng. */
object BlockListStore {
    private const val PREFS = "block_prefs"
    private const val KEY_RULES = "rules"
    private const val KEY_HISTORY = "history"
    private const val KEY_RELATIVES = "relative_phones"
    private const val MAX_HISTORY = 50

    private fun prefs(context: Context) =
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun parse(json: String): List<BlockRule>? {
        return try {
            val arr = JSONObject(json).optJSONArray("rules") ?: return null
            val list = ArrayList<BlockRule>()
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                list.add(BlockRule(o.optString("pattern"), o.optString("note"), o.optBoolean("enabled", true), o.optBoolean("is_default", false)))
            }
            list
        } catch (e: Exception) {
            null
        }
    }

    fun rules(context: Context): List<BlockRule> {
        val text = prefs(context).getString(KEY_RULES, "[]") ?: "[]"
        return try {
            val arr = JSONArray(text)
            (0 until arr.length()).mapNotNull { i ->
                val o = arr.optJSONObject(i) ?: return@mapNotNull null
                BlockRule(o.optString("pattern"), o.optString("note"), o.optBoolean("enabled", true), o.optBoolean("isDefault", false))
            }
        } catch (e: Exception) {
            emptyList()
        }
    }

    fun save(context: Context, rules: List<BlockRule>) {
        val arr = JSONArray()
        for (r in rules) {
            arr.put(JSONObject().put("pattern", r.pattern).put("note", r.note).put("enabled", r.enabled).put("isDefault", r.isDefault))
        }
        prefs(context).edit().putString(KEY_RULES, arr.toString()).apply()
    }

    fun setEnabled(context: Context, pattern: String, enabled: Boolean) {
        save(context, rules(context).map { if (it.pattern == pattern) it.copy(enabled = enabled) else it })
    }

    fun match(context: Context, rawNumber: String?): BlockRule? = BlockMatcher.match(rules(context), rawNumber)

    /** Tải danh sách mới nhất từ server và lưu lại trên máy. */
    fun sync(context: Context, onDone: (ApiResult) -> Unit = {}) {
        val app = context.applicationContext
        ApiClient.getBlocklist(app) { r ->
            if (r.ok) {
                val list = parse(r.body)
                if (list != null) save(app, list)
            }
            onDone(r)
        }
    }

    // ---- lịch sử cuộc gọi đã chặn ----
    fun addHistory(context: Context, number: String, pattern: String) {
        val old = try {
            JSONArray(prefs(context).getString(KEY_HISTORY, "[]"))
        } catch (e: Exception) {
            JSONArray()
        }
        val arr = JSONArray()
        arr.put(JSONObject().put("number", number).put("pattern", pattern).put("time", System.currentTimeMillis()))
        for (i in 0 until minOf(old.length(), MAX_HISTORY - 1)) arr.put(old.get(i))
        prefs(context).edit().putString(KEY_HISTORY, arr.toString()).apply()
    }

    fun history(context: Context): List<BlockedCall> {
        return try {
            val arr = JSONArray(prefs(context).getString(KEY_HISTORY, "[]"))
            (0 until arr.length()).mapNotNull { i ->
                val o = arr.optJSONObject(i) ?: return@mapNotNull null
                BlockedCall(o.optString("number"), o.optString("pattern"), o.optLong("time"))
            }
        } catch (e: Exception) {
            emptyList()
        }
    }

    // ---- số người thân đã lưu (dạng 0xxxxxxxxx): không bao giờ bị chặn ----
    fun saveRelativePhones(context: Context, phones: List<String>) {
        prefs(context).edit().putStringSet(KEY_RELATIVES, phones.map { PhoneNumber.normalize(it) }.toSet()).apply()
    }

    fun isRelative(context: Context, rawNumber: String?): Boolean {
        val phone = PhoneNumber.normalize(rawNumber)
        if (phone.isEmpty()) return false
        return (prefs(context).getStringSet(KEY_RELATIVES, emptySet()) ?: emptySet()).contains(phone)
    }

    fun clear(context: Context) {
        prefs(context).edit().clear().apply()
    }
}
