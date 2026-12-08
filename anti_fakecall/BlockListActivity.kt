package com.example.anti_fakecall

import android.Manifest
import android.app.role.RoleManager
import android.os.Bundle
import android.text.InputType
import android.text.format.DateFormat
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import java.util.Date

/** Quản lý danh sách đầu số bị chặn: bật/tắt, thêm, xóa, khôi phục mặc định và cấp quyền chặn số. */
class BlockListActivity : AppCompatActivity() {

    private lateinit var tvRole: TextView
    private lateinit var btnRole: Button
    private lateinit var tvHistory: TextView
    private lateinit var adapter: BlockRuleAdapter

    private val roleLauncher =
        registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { updateRoleStatus() }

    private val contactsLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) {
            updateRoleStatus()
            launchRoleRequest()
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (!SessionManager.isLoggedIn(this)) {
            AuthHelper.forceLogout(this, showExpiredToast = false)
            finish()
            return
        }
        setContentView(R.layout.activity_blocklist)

        tvRole = findViewById(R.id.tvRoleStatus)
        btnRole = findViewById(R.id.btnRole)
        tvHistory = findViewById(R.id.tvBlockedHistory)
        val recycler = findViewById<RecyclerView>(R.id.rvRules)

        adapter = BlockRuleAdapter(
            onToggle = { rule, enabled -> toggle(rule, enabled) },
            onDelete = { confirmDelete(it) }
        )
        recycler.layoutManager = LinearLayoutManager(this)
        recycler.adapter = adapter

        btnRole.setOnClickListener { requestRole() }
        findViewById<Button>(R.id.btnAddRule).setOnClickListener { showAddDialog() }
        findViewById<Button>(R.id.btnResetRules).setOnClickListener { confirmReset() }
    }

    override fun onResume() {
        super.onResume()
        if (!SessionManager.isLoggedIn(this)) return
        updateRoleStatus()
        showHistory()
        adapter.submit(BlockListStore.rules(this))
        refresh()
    }

    // ------------------------- Quyền chặn số -------------------------
    private fun updateRoleStatus() {
        val rm = getSystemService(RoleManager::class.java)
        val available = rm != null && rm.isRoleAvailable(RoleManager.ROLE_CALL_SCREENING)
        val held = available && rm!!.isRoleHeld(RoleManager.ROLE_CALL_SCREENING)
        val hasContacts = ContactChecker.hasPermission(this)
        tvRole.setText(
            when {
                !available -> R.string.block_role_unavailable
                held && hasContacts -> R.string.block_role_on
                held -> R.string.block_contacts_need
                else -> R.string.block_role_off
            }
        )
        btnRole.visibility = if (available && (!held || !hasContacts)) View.VISIBLE else View.GONE
    }

    /** Xin quyền danh bạ trước, sau đó mới xin vai trò sàng lọc cuộc gọi. */
    private fun requestRole() {
        if (!ContactChecker.hasPermission(this)) {
            Toast.makeText(this, R.string.block_contacts_req, Toast.LENGTH_LONG).show()
            contactsLauncher.launch(Manifest.permission.READ_CONTACTS)
        } else {
            launchRoleRequest()
        }
    }

    private fun launchRoleRequest() {
        val rm = getSystemService(RoleManager::class.java) ?: return
        if (rm.isRoleHeld(RoleManager.ROLE_CALL_SCREENING)) {
            updateRoleStatus()
            return
        }
        roleLauncher.launch(rm.createRequestRoleIntent(RoleManager.ROLE_CALL_SCREENING))
    }

    private fun showHistory() {
        val list = BlockListStore.history(this).take(5)
        if (list.isEmpty()) {
            tvHistory.setText(R.string.block_history_none)
            return
        }
        val fmt = DateFormat.getTimeFormat(this)
        val dfDate = DateFormat.getDateFormat(this)
        val lines = list.joinToString("\n") {
            val d = Date(it.time)
            "• ${it.number} (${it.pattern}) - ${dfDate.format(d)} ${fmt.format(d)}"
        }
        tvHistory.text = getString(R.string.block_history_title) + "\n" + lines
    }

    // ------------------------- Danh sách đầu số -------------------------
    private fun refresh() {
        BlockListStore.sync(this) { r ->
            if (isFinishing || isDestroyed) return@sync
            when {
                r.unauthorized -> AuthHelper.forceLogout(this)
                r.ok -> adapter.submit(BlockListStore.rules(this))
                else -> Toast.makeText(this, R.string.block_sync_offline, Toast.LENGTH_SHORT).show()
            }
        }
    }

    private fun toggle(rule: BlockRule, enabled: Boolean) {
        BlockListStore.setEnabled(this, rule.pattern, enabled)       // có hiệu lực ngay trên máy
        ApiClient.toggleBlockRule(this, rule.pattern, enabled) { r ->
            if (isFinishing || isDestroyed) return@toggleBlockRule
            if (r.unauthorized) AuthHelper.forceLogout(this) else if (!r.ok) refresh()
        }
    }

    private fun showAddDialog() {
        val padding = (16 * resources.displayMetrics.density).toInt()
        val patternField = EditText(this).apply {
            setHint(R.string.block_pattern_hint)
            inputType = InputType.TYPE_CLASS_PHONE
        }
        val noteField = EditText(this).apply { setHint(R.string.block_note_hint) }
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(padding, padding, padding, 0)
            addView(patternField)
            addView(noteField)
        }
        AlertDialog.Builder(this)
            .setTitle(R.string.block_add_title)
            .setView(layout)
            .setPositiveButton(R.string.save) { _, _ ->
                val pattern = PhoneNumber.normalizePattern(patternField.text.toString())
                if (!PhoneNumber.isValidPattern(pattern)) {
                    Toast.makeText(this, R.string.block_invalid, Toast.LENGTH_LONG).show()
                } else {
                    addRule(pattern, noteField.text.toString().trim())
                }
            }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }

    private fun addRule(pattern: String, note: String) {
        ApiClient.addBlockRule(this, pattern, note) { r ->
            if (isFinishing || isDestroyed) return@addBlockRule
            when {
                r.unauthorized -> AuthHelper.forceLogout(this)
                r.ok -> {
                    Toast.makeText(this, R.string.block_added, Toast.LENGTH_SHORT).show()
                    refresh()
                }
                else -> Toast.makeText(this, r.networkError ?: r.message(getString(R.string.block_sync_offline)), Toast.LENGTH_LONG).show()
            }
        }
    }

    private fun confirmDelete(rule: BlockRule) {
        AlertDialog.Builder(this)
            .setTitle(R.string.delete_title)
            .setMessage(getString(R.string.block_delete_message, rule.pattern))
            .setPositiveButton(R.string.delete) { _, _ ->
                ApiClient.removeBlockRule(this, rule.pattern) { r ->
                    if (isFinishing || isDestroyed) return@removeBlockRule
                    if (r.unauthorized) AuthHelper.forceLogout(this) else refresh()
                }
            }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }

    private fun confirmReset() {
        AlertDialog.Builder(this)
            .setTitle(R.string.block_reset)
            .setMessage(R.string.block_reset_message)
            .setPositiveButton(R.string.save) { _, _ ->
                ApiClient.resetBlockDefaults(this) { r ->
                    if (isFinishing || isDestroyed) return@resetBlockDefaults
                    if (r.unauthorized) {
                        AuthHelper.forceLogout(this)
                    } else {
                        if (r.ok) Toast.makeText(this, R.string.block_reset_done, Toast.LENGTH_SHORT).show()
                        refresh()
                    }
                }
            }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }
}
