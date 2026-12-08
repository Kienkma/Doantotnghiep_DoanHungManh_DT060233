package com.example.anti_fakecall

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.InputType
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView

class MainActivity : AppCompatActivity() {

    private lateinit var tvAccountUser: TextView
    private lateinit var tvEmptyNotice: TextView
    private lateinit var switchShield: Switch
    private lateinit var recycler: RecyclerView
    private lateinit var adapter: RelativeAdapter
    private var ignoreSwitchEvent = false

    private val permissionLauncher =
        registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
            if (hasShieldPermissions()) {
                setShield(true)
            } else {
                setSwitchSilently(false)
                showPermissionRationale()
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (!SessionManager.isLoggedIn(this)) {
            AuthHelper.forceLogout(this, showExpiredToast = false)
            finish()
            return
        }
        setContentView(R.layout.activity_main)

        tvAccountUser = findViewById(R.id.tvAccountUser)
        tvEmptyNotice = findViewById(R.id.tvEmptyNotice)
        switchShield = findViewById(R.id.switchBackgroundShield)
        recycler = findViewById(R.id.rvRelatives)
        tvAccountUser.text = getString(R.string.account_label, SessionManager.username(this))

        adapter = RelativeAdapter { confirmDelete(it) }
        recycler.layoutManager = LinearLayoutManager(this)
        recycler.adapter = adapter

        // Khôi phục trạng thái Khiên đã lưu (chỉ coi là bật khi còn đủ quyền)
        val shieldOn = SessionManager.isShieldEnabled(this) && hasShieldPermissions()
        setSwitchSilently(shieldOn)
        if (shieldOn) startShieldService()
        switchShield.setOnCheckedChangeListener { _, checked ->
            if (ignoreSwitchEvent) return@setOnCheckedChangeListener
            if (checked) {
                if (hasShieldPermissions()) setShield(true) else requestShieldPermissions()
            } else {
                setShield(false)
            }
        }

        findViewById<Button>(R.id.btnChangePass).setOnClickListener { showChangePasswordDialog() }
        findViewById<TextView>(R.id.btnRefresh).setOnClickListener { loadRelatives() }
        findViewById<Button>(R.id.btnBlockList).setOnClickListener {
            startActivity(Intent(this, BlockListActivity::class.java))
        }
        findViewById<Button>(R.id.btnAddRelative).setOnClickListener {
            startActivity(Intent(this, AddRelativeActivity::class.java))
        }
        findViewById<Button>(R.id.btnLogout).setOnClickListener {
            AuthHelper.forceLogout(this, showExpiredToast = false)
            finish()
        }
    }

    override fun onResume() {
        super.onResume()
        if (SessionManager.isLoggedIn(this)) {
            loadRelatives()
            BlockListStore.sync(this)            // luôn giữ danh sách chặn số trên máy ở bản mới nhất
        }
    }

    // ------------------------- Khiên bảo vệ & quyền -------------------------
    private fun shieldPermissions(): Array<String> {
        val list = mutableListOf(Manifest.permission.READ_PHONE_STATE, Manifest.permission.READ_CALL_LOG)
        if (Build.VERSION.SDK_INT >= 33) list.add(Manifest.permission.POST_NOTIFICATIONS)
        return list.toTypedArray()
    }

    private fun hasShieldPermissions(): Boolean = shieldPermissions().all {
        ContextCompat.checkSelfPermission(this, it) == PackageManager.PERMISSION_GRANTED
    }

    private fun requestShieldPermissions() {
        AlertDialog.Builder(this)
            .setTitle(R.string.perm_title)
            .setMessage(R.string.perm_message)
            .setPositiveButton(R.string.perm_continue) { _, _ -> permissionLauncher.launch(shieldPermissions()) }
            .setNegativeButton(R.string.cancel) { _, _ -> setSwitchSilently(false) }
            .setOnCancelListener { setSwitchSilently(false) }
            .show()
    }

    private fun showPermissionRationale() {
        AlertDialog.Builder(this)
            .setTitle(R.string.perm_denied_title)
            .setMessage(R.string.perm_denied_message)
            .setPositiveButton(R.string.open_settings) { _, _ ->
                startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null)))
            }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }

    private fun setSwitchSilently(checked: Boolean) {
        ignoreSwitchEvent = true
        switchShield.isChecked = checked
        ignoreSwitchEvent = false
    }

    private fun setShield(enabled: Boolean) {
        SessionManager.setShieldEnabled(this, enabled)
        setSwitchSilently(enabled)
        if (enabled) {
            startShieldService()
            Toast.makeText(this, R.string.shield_on, Toast.LENGTH_SHORT).show()
        } else {
            stopService(Intent(this, CallProtectionService::class.java))
            Toast.makeText(this, R.string.shield_off, Toast.LENGTH_SHORT).show()
        }
    }

    private fun startShieldService() {
        ContextCompat.startForegroundService(this, Intent(this, CallProtectionService::class.java))
    }

    // ------------------------- Danh sách người thân -------------------------
    private fun loadRelatives() {
        if (adapter.itemCount == 0) {
            tvEmptyNotice.setText(R.string.loading)
            tvEmptyNotice.visibility = View.VISIBLE
        }
        ApiClient.getRelatives(this) { r ->
            if (isFinishing || isDestroyed) return@getRelatives
            when {
                r.unauthorized -> AuthHelper.forceLogout(this)
                r.ok -> showRelatives(r)
                else -> {
                    val reason = r.networkError ?: r.message(getString(R.string.load_error))
                    Toast.makeText(this, getString(R.string.load_error_detail, reason), Toast.LENGTH_LONG).show()
                    if (adapter.itemCount == 0) tvEmptyNotice.setText(R.string.load_error)
                }
            }
        }
    }

    private fun showRelatives(r: ApiResult) {
        val json = r.json() ?: return
        val fullName = json.optString("full_name")
        if (fullName.isNotBlank()) {
            tvAccountUser.text = getString(R.string.account_label_full, fullName, SessionManager.username(this))
        }
        val arr = json.optJSONArray("relatives")
        val list = ArrayList<Relative>()
        if (arr != null) {
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                list.add(Relative(o.optString("relative_name"), o.optString("relative_phone"), o.optString("audio_path").isNotBlank()))
            }
        }
        adapter.submit(list)
        BlockListStore.saveRelativePhones(this, list.map { it.phone })
        if (list.isEmpty()) {
            tvEmptyNotice.setText(R.string.empty_relatives)
            tvEmptyNotice.visibility = View.VISIBLE
        } else {
            tvEmptyNotice.visibility = View.GONE
        }
    }

    private fun confirmDelete(rel: Relative) {
        AlertDialog.Builder(this)
            .setTitle(R.string.delete_title)
            .setMessage(getString(R.string.delete_message, rel.name, rel.phone))
            .setPositiveButton(R.string.delete) { _, _ ->
                ApiClient.deleteRelative(this, rel.phone) { r ->
                    if (isFinishing || isDestroyed) return@deleteRelative
                    if (r.unauthorized) {
                        AuthHelper.forceLogout(this)
                    } else if (r.ok) {
                        Toast.makeText(this, R.string.deleted, Toast.LENGTH_SHORT).show()
                        loadRelatives()
                    } else {
                        Toast.makeText(this, r.networkError ?: r.message(getString(R.string.delete_fail)), Toast.LENGTH_LONG).show()
                    }
                }
            }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }

    // ------------------------- Đổi mật khẩu -------------------------
    private fun passwordField(hintRes: Int): EditText = EditText(this).apply {
        setHint(hintRes)
        inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
    }

    private fun showChangePasswordDialog() {
        val padding = (16 * resources.displayMetrics.density).toInt()
        val oldField = passwordField(R.string.old_pass_hint)
        val newField = passwordField(R.string.new_pass_hint)
        val confirmField = passwordField(R.string.confirm_pass_hint)
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(padding, padding, padding, 0)
            addView(oldField)
            addView(newField)
            addView(confirmField)
        }
        AlertDialog.Builder(this)
            .setTitle(R.string.change_pass_title)
            .setView(layout)
            .setPositiveButton(R.string.save) { _, _ ->
                val old = oldField.text.toString()
                val new = newField.text.toString()
                when {
                    old.isEmpty() -> Toast.makeText(this, R.string.old_pass_required, Toast.LENGTH_SHORT).show()
                    new.length < 6 -> Toast.makeText(this, R.string.pass_short, Toast.LENGTH_SHORT).show()
                    new != confirmField.text.toString() -> Toast.makeText(this, R.string.pass_mismatch, Toast.LENGTH_SHORT).show()
                    else -> changePassword(old, new)
                }
            }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }

    private fun changePassword(old: String, new: String) {
        ApiClient.updatePassword(this, old, new) { r ->
            if (isFinishing || isDestroyed) return@updatePassword
            when {
                r.unauthorized -> AuthHelper.forceLogout(this)
                r.ok -> Toast.makeText(this, R.string.pass_changed, Toast.LENGTH_LONG).show()
                else -> Toast.makeText(this, r.networkError ?: r.message(getString(R.string.pass_change_fail)), Toast.LENGTH_LONG).show()
            }
        }
    }
}
