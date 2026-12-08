package com.example.anti_fakecall

import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity

class RegisterActivity : AppCompatActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_register)

        val edtFullName = findViewById<EditText>(R.id.edtRegFullName)
        val edtUsername = findViewById<EditText>(R.id.edtRegUsername)
        val edtPassword = findViewById<EditText>(R.id.edtRegPassword)
        val edtConfirm = findViewById<EditText>(R.id.edtRegConfirmPassword)
        val btnRegister = findViewById<Button>(R.id.btnRegister)

        btnRegister.setOnClickListener {
            val fullName = edtFullName.text.toString().trim()
            val username = edtUsername.text.toString().trim()
            val password = edtPassword.text.toString().trim()
            val confirm = edtConfirm.text.toString().trim()
            when {
                fullName.isEmpty() || username.isEmpty() || password.isEmpty() ->
                    Toast.makeText(this, R.string.register_fill_all, Toast.LENGTH_SHORT).show()
                password.length < 6 ->
                    Toast.makeText(this, R.string.pass_short, Toast.LENGTH_SHORT).show()
                password != confirm ->
                    Toast.makeText(this, R.string.pass_mismatch, Toast.LENGTH_SHORT).show()
                else -> doRegister(btnRegister, fullName, username, password)
            }
        }
    }

    private fun doRegister(button: Button, fullName: String, username: String, password: String) {
        button.isEnabled = false
        ApiClient.register(this, fullName, username, password) { r ->
            if (isFinishing || isDestroyed) return@register
            button.isEnabled = true
            when {
                r.ok -> {
                    Toast.makeText(this, R.string.register_ok, Toast.LENGTH_LONG).show()
                    finish()
                }
                r.networkError != null ->
                    Toast.makeText(this, getString(R.string.err_network, r.networkError), Toast.LENGTH_LONG).show()
                else -> Toast.makeText(this, r.message(getString(R.string.register_fail)), Toast.LENGTH_LONG).show()
            }
        }
    }
}
