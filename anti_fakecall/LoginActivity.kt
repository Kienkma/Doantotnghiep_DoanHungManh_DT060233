package com.example.anti_fakecall

import android.content.Intent
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity

class LoginActivity : AppCompatActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        // Đã đăng nhập từ trước: vào thẳng màn hình chính
        if (SessionManager.isLoggedIn(this) && AppConfig.hasConfigured(this)) {
            startActivity(Intent(this, MainActivity::class.java))
            finish()
            return
        }
        setContentView(R.layout.activity_login)

        val edtUsername = findViewById<EditText>(R.id.edtUsername)
        val edtPassword = findViewById<EditText>(R.id.edtPassword)
        val btnLogin = findViewById<Button>(R.id.btnLogin)
        val tvRegisterNow = findViewById<TextView>(R.id.tvRegisterNow)
        val tvConfigServer = findViewById<TextView>(R.id.tvConfigServer)
        tvConfigServer.setText(R.string.config_server_link)

        if (!AppConfig.hasConfigured(this)) showServerConfigDialog()
        tvConfigServer.setOnClickListener { showServerConfigDialog() }
        tvRegisterNow.setOnLongClickListener {
            showServerConfigDialog()
            true
        }
        tvRegisterNow.setOnClickListener { startActivity(Intent(this, RegisterActivity::class.java)) }

        btnLogin.setOnClickListener {
            val user = edtUsername.text.toString().trim()
            val pass = edtPassword.text.toString().trim()
            if (user.isEmpty() || pass.isEmpty()) {
                Toast.makeText(this, R.string.login_empty, Toast.LENGTH_SHORT).show()
            } else {
                doLogin(btnLogin, user, pass)
            }
        }
    }

    private fun showServerConfigDialog() {
        val input = EditText(this).apply {
            hint = "https://xxxx.ngrok-free.dev"
            setText(AppConfig.getServerUrl(this@LoginActivity))
            setSelection(text.length)
        }
        AlertDialog.Builder(this)
            .setTitle(R.string.server_config_title)
            .setMessage(R.string.server_config_message)
            .setView(input)
            .setCancelable(false)
            .setPositiveButton(R.string.save) { _, _ ->
                try {
                    AppConfig.setServerUrl(this, input.text.toString())
                    Toast.makeText(this, R.string.server_saved, Toast.LENGTH_SHORT).show()
                } catch (e: IllegalArgumentException) {
                    Toast.makeText(this, e.message ?: getString(R.string.err_url_invalid), Toast.LENGTH_LONG).show()
                    showServerConfigDialog()
                }
            }
            .setNegativeButton(R.string.cancel, null)
            .show()
    }

    private fun doLogin(button: Button, username: String, password: String) {
        if (!AppConfig.hasConfigured(this)) {
            Toast.makeText(this, R.string.err_server_not_set, Toast.LENGTH_LONG).show()
            showServerConfigDialog()
            return
        }
        button.isEnabled = false
        ApiClient.login(this, username, password) { r ->
            if (isFinishing || isDestroyed) return@login
            button.isEnabled = true
            when {
                r.ok -> {
                    val token = r.json()?.optString("token").orEmpty()
                    if (token.isBlank()) {
                        Toast.makeText(this, R.string.login_missing_token, Toast.LENGTH_LONG).show()
                    } else {
                        SessionManager.saveLogin(this, username, token)
                        startActivity(Intent(this, MainActivity::class.java))
                        finish()
                    }
                }
                r.networkError != null ->
                    Toast.makeText(this, getString(R.string.err_network, r.networkError), Toast.LENGTH_LONG).show()
                r.code == 429 ->
                    Toast.makeText(this, r.message(getString(R.string.login_too_many)), Toast.LENGTH_LONG).show()
                else -> Toast.makeText(this, R.string.login_fail, Toast.LENGTH_SHORT).show()
            }
        }
    }
}
