package com.example.anti_fakecall

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import java.io.File

class AddRelativeActivity : AppCompatActivity() {

    private lateinit var edtName: EditText
    private lateinit var edtPhone: EditText
    private lateinit var tvTimer: TextView
    private lateinit var btnRecord: Button
    private lateinit var btnSubmit: Button
    private lateinit var audioFile: File

    private var recorder: WavRecorder? = null
    private var startMs = 0L
    private var hasGoodSample = false
    private val handler = Handler(Looper.getMainLooper())

    private val tick = object : Runnable {
        override fun run() {
            val seconds = ((SystemClock.elapsedRealtime() - startMs) / 1000).toInt()
            tvTimer.text = getString(R.string.timer_fmt, seconds)
            if (seconds >= MAX_SECONDS) stopRecording() else handler.postDelayed(this, 500)
        }
    }

    private val micPermission =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) startRecording() else Toast.makeText(this, R.string.mic_denied, Toast.LENGTH_LONG).show()
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (!SessionManager.isLoggedIn(this)) {
            AuthHelper.forceLogout(this, showExpiredToast = false)
            finish()
            return
        }
        setContentView(R.layout.activity_add_relative)

        edtName = findViewById(R.id.edtRelativeName)
        edtPhone = findViewById(R.id.edtRelativePhone)
        tvTimer = findViewById(R.id.tvTimer)
        btnRecord = findViewById(R.id.btnRecord)
        btnSubmit = findViewById(R.id.btnSubmitToServer)
        audioFile = File(cacheDir, "voice_sample.wav")

        btnRecord.setText(R.string.record_start)
        btnSubmit.setText(R.string.send_btn)
        btnSubmit.isEnabled = false
        tvTimer.setText(R.string.timer_idle)

        btnRecord.setOnClickListener {
            if (recorder?.isRecording == true) stopRecording() else requestStart()
        }
        btnSubmit.setOnClickListener { submit() }
    }

    private fun requestStart() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            startRecording()
        } else {
            micPermission.launch(Manifest.permission.RECORD_AUDIO)
        }
    }

    private fun startRecording() {
        audioFile.delete()
        val rec = WavRecorder(audioFile)
        if (!rec.startRecording()) {
            Toast.makeText(this, rec.lastError ?: getString(R.string.record_error), Toast.LENGTH_LONG).show()
            return
        }
        recorder = rec
        hasGoodSample = false
        btnSubmit.isEnabled = false
        btnRecord.setText(R.string.record_stop)
        startMs = SystemClock.elapsedRealtime()
        handler.post(tick)
    }

    private fun stopRecording() {
        handler.removeCallbacks(tick)
        val saved = recorder?.stopRecording() == true
        recorder = null
        btnRecord.setText(R.string.record_start)
        if (!saved) {
            Toast.makeText(this, R.string.record_error, Toast.LENGTH_LONG).show()
            return
        }
        val q = AudioQuality.analyze(audioFile, MIN_SECONDS)
        val seconds = q.durationSec.toInt()
        val message = when (q.issue) {
            AudioIssue.OK -> getString(R.string.quality_ok, seconds)
            AudioIssue.TOO_SHORT -> getString(R.string.quality_too_short, MIN_SECONDS, seconds)
            AudioIssue.TOO_QUIET -> getString(R.string.quality_too_quiet)
            AudioIssue.TOO_LITTLE_SPEECH -> getString(R.string.quality_little_speech)
            AudioIssue.CLIPPED -> getString(R.string.quality_clipped)
            AudioIssue.EMPTY -> getString(R.string.record_error)
        }
        tvTimer.text = message
        hasGoodSample = q.ok
        btnSubmit.isEnabled = q.ok
        if (!q.ok) Toast.makeText(this, message, Toast.LENGTH_LONG).show()
    }

    private fun submit() {
        val name = edtName.text.toString().trim()
        val phone = PhoneNumber.normalize(edtPhone.text.toString())
        when {
            name.isEmpty() -> Toast.makeText(this, R.string.name_empty, Toast.LENGTH_SHORT).show()
            !PhoneNumber.isValidMobile(phone) -> Toast.makeText(this, R.string.invalid_phone, Toast.LENGTH_SHORT).show()
            !hasGoodSample || !audioFile.exists() -> Toast.makeText(this, R.string.need_record, Toast.LENGTH_SHORT).show()
            else -> upload(name, phone)
        }
    }

    private fun upload(name: String, phone: String) {
        btnSubmit.isEnabled = false
        btnSubmit.setText(R.string.sending)
        ApiClient.uploadRelative(this, name, phone, audioFile) { r ->
            if (isFinishing || isDestroyed) return@uploadRelative
            btnSubmit.setText(R.string.send_btn)
            when {
                r.unauthorized -> AuthHelper.forceLogout(this)
                r.ok -> {
                    audioFile.delete()
                    Toast.makeText(this, R.string.upload_ok, Toast.LENGTH_LONG).show()
                    finish()
                }
                else -> {
                    btnSubmit.isEnabled = true
                    Toast.makeText(this, r.networkError ?: r.message(getString(R.string.upload_fail)), Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    override fun onStop() {
        super.onStop()
        if (recorder?.isRecording == true) stopRecording()
    }

    override fun onDestroy() {
        handler.removeCallbacks(tick)
        recorder?.stopRecording()
        recorder = null
        super.onDestroy()
    }

    companion object {
        private const val MIN_SECONDS = 15
        private const val MAX_SECONDS = 60
    }
}
