package com.example.anti_fakecall

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import java.io.File
import java.io.FileOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder

/** Ghi âm WAV 16 kHz, mono, 16 bit (khớp đầu vào của mô hình trên Raspberry Pi). */
class WavRecorder(private val outputFile: File) {
    private val sampleRate = 16000
    private val channelConfig = AudioFormat.CHANNEL_IN_MONO
    private val encoding = AudioFormat.ENCODING_PCM_16BIT

    @Volatile
    private var recording = false
    private var audioRecord: AudioRecord? = null
    private var worker: Thread? = null

    /** Thông báo lỗi gần nhất (null nếu không có lỗi). Được ghi từ thread nền nên đánh dấu @Volatile. */
    @Volatile
    var lastError: String? = null
        private set

    val isRecording: Boolean get() = recording

    @SuppressLint("MissingPermission")
    @Synchronized
    fun startRecording(): Boolean {
        if (recording) return true
        lastError = null
        val minBuffer = AudioRecord.getMinBufferSize(sampleRate, channelConfig, encoding)
        if (minBuffer <= 0) {
            lastError = "Thiết bị không hỗ trợ ghi âm 16 kHz"
            return false
        }
        val bufferSize = maxOf(minBuffer, sampleRate)
        val rec = AudioRecord(MediaRecorder.AudioSource.MIC, sampleRate, channelConfig, encoding, bufferSize)
        if (rec.state != AudioRecord.STATE_INITIALIZED) {
            rec.release()
            lastError = "Không khởi tạo được micro"
            return false
        }
        audioRecord = rec
        recording = true
        rec.startRecording()
        worker = Thread { captureToWav(rec, bufferSize) }.also { it.start() }
        return true
    }

    private fun captureToWav(rec: AudioRecord, bufferSize: Int) {
        val pcm = File(outputFile.parentFile, outputFile.name + ".pcm")
        try {
            FileOutputStream(pcm).use { out ->
                val buffer = ByteArray(bufferSize)
                while (recording) {
                    val n = rec.read(buffer, 0, buffer.size)
                    if (n > 0) {
                        out.write(buffer, 0, n)
                    } else if (n < 0) {
                        lastError = "Lỗi đọc dữ liệu từ micro"
                        break
                    }
                }
            }
            writeWav(pcm, outputFile)
        } catch (e: Exception) {
            lastError = e.message ?: "Lỗi ghi tệp âm thanh"
        } finally {
            pcm.delete()
        }
    }

    /** Dừng ghi, đợi thread nền ghi xong tệp WAV; trả về true nếu tệp hợp lệ. */
    @Synchronized
    fun stopRecording(): Boolean {
        if (!recording && audioRecord == null) return false
        recording = false
        try {
            audioRecord?.stop()
        } catch (e: IllegalStateException) {
            // đã dừng
        }
        worker?.join(8000)
        audioRecord?.release()
        audioRecord = null
        worker = null
        return lastError == null && outputFile.exists() && outputFile.length() > 44
    }

    private fun writeWav(pcm: File, wav: File) {
        val dataLen = pcm.length()
        FileOutputStream(wav).use { out ->
            val h = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN)
            h.put("RIFF".toByteArray())
            h.putInt((36 + dataLen).toInt())
            h.put("WAVE".toByteArray())
            h.put("fmt ".toByteArray())
            h.putInt(16)
            h.putShort(1.toShort())                    // PCM
            h.putShort(1.toShort())                    // mono
            h.putInt(sampleRate)
            h.putInt(sampleRate * 2)                   // byte rate
            h.putShort(2.toShort())                    // block align
            h.putShort(16.toShort())                   // bits per sample
            h.put("data".toByteArray())
            h.putInt(dataLen.toInt())
            out.write(h.array())
            pcm.inputStream().use { it.copyTo(out) }
        }
    }
}
