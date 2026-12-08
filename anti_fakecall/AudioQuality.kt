package com.example.anti_fakecall

import java.io.File
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.sqrt

enum class AudioIssue { OK, EMPTY, TOO_SHORT, TOO_QUIET, TOO_LITTLE_SPEECH, CLIPPED }

data class AudioQualityResult(
    val issue: AudioIssue,
    val durationSec: Double,
    val activeRatio: Double,
    val rms: Double
) {
    val ok: Boolean get() = issue == AudioIssue.OK
}

/** Kiểm tra nhanh mẫu giọng (WAV 16 bit mono): độ dài, mức âm lượng, tỷ lệ có tiếng nói, méo tiếng. */
object AudioQuality {
    private const val SAMPLE_RATE = 16000
    private const val HEADER = 44
    private const val FRAME = 320                 // 20 ms

    fun analyze(wav: File, minSeconds: Int = 15): AudioQualityResult {
        if (!wav.exists() || wav.length() <= HEADER) return AudioQualityResult(AudioIssue.EMPTY, 0.0, 0.0, 0.0)
        val bytes = wav.readBytes()
        val n = (bytes.size - HEADER) / 2
        val samples = DoubleArray(n)
        var clipped = 0
        var sumSq = 0.0
        for (i in 0 until n) {
            val lo = bytes[HEADER + 2 * i].toInt() and 0xFF
            val hi = bytes[HEADER + 2 * i + 1].toInt()
            val v = (hi shl 8) or lo                   // đã mở rộng dấu qua hi
            samples[i] = v / 32768.0
            if (abs(v) >= 32000) clipped++
            sumSq += samples[i] * samples[i]
        }
        val duration = n.toDouble() / SAMPLE_RATE
        val rms = if (n > 0) sqrt(sumSq / n) else 0.0

        val frames = n / FRAME
        val frameRms = DoubleArray(frames)
        for (f in 0 until frames) {
            var s = 0.0
            for (j in 0 until FRAME) {
                val x = samples[f * FRAME + j]
                s += x * x
            }
            frameRms[f] = sqrt(s / FRAME)
        }
        val sorted = frameRms.sortedArray()
        val noise = if (frames > 0) sorted[(frames * 0.2).toInt()] else 0.0
        val threshold = max(0.01, noise * 3.0)
        val active = frameRms.count { it > threshold }
        val activeRatio = if (frames > 0) active.toDouble() / frames else 0.0

        val issue = when {
            duration < minSeconds -> AudioIssue.TOO_SHORT
            rms < 0.01 -> AudioIssue.TOO_QUIET
            activeRatio < 0.35 -> AudioIssue.TOO_LITTLE_SPEECH
            n > 0 && clipped.toDouble() / n > 0.01 -> AudioIssue.CLIPPED
            else -> AudioIssue.OK
        }
        return AudioQualityResult(issue, duration, activeRatio, rms)
    }
}
