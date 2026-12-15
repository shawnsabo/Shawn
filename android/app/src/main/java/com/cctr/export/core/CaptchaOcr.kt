package com.cctr.export.core

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Build
import org.json.JSONArray
import java.nio.FloatBuffer
import kotlin.math.max

/**
 * 端侧离线图形验证码 OCR（与桌面端 ddddocr common_old.onnx 完全一致的推理与 CTC 解码）。
 * 支持 Android 10+ NNAPI NPU/GPU 硬件加速，不支持时无缝回退至 2 线程 CPU 推理。
 */
class CaptchaOcr(context: Context) : AutoCloseable {
    private val env: OrtEnvironment = OrtEnvironment.getEnvironment()
    private val session: OrtSession
    private val charset: List<String>
    val acceleratorName: String

    init {
        val modelBytes = context.assets.open("common_old.onnx").use { it.readBytes() }
        var createdSession: OrtSession? = null
        var accel = "CPU"
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val nnOpts = OrtSession.SessionOptions()
            try {
                nnOpts.setOptimizationLevel(OrtSession.SessionOptions.OptLevel.ALL_OPT)
                nnOpts.setIntraOpNumThreads(2)
                nnOpts.addNnapi()
                createdSession = env.createSession(modelBytes, nnOpts)
                accel = "NNAPI 硬件加速"
            } catch (_: Throwable) {
                createdSession = null
            } finally {
                runCatching { nnOpts.close() }
            }
        }
        if (createdSession == null) {
            val cpuOpts = OrtSession.SessionOptions().apply {
                setOptimizationLevel(OrtSession.SessionOptions.OptLevel.ALL_OPT)
                setIntraOpNumThreads(2)
            }
            try {
                createdSession = env.createSession(modelBytes, cpuOpts)
                accel = "CPU (2线程)"
            } finally {
                runCatching { cpuOpts.close() }
            }
        }
        session = createdSession!!
        acceleratorName = accel
        val charsetJson = context.assets.open("ddddocr_charset.json").bufferedReader().use { it.readText() }
        val arr = JSONArray(charsetJson)
        charset = List(arr.length()) { i -> arr.optString(i, "") }
    }

    private fun decodeRawText(imageBytes: ByteArray): String {
        val raw = BitmapFactory.decodeByteArray(imageBytes, 0, imageBytes.size) ?: return ""
        return try {
            val targetH = 64
            val targetW = max(1, (raw.width.toFloat() * (targetH.toFloat() / max(1, raw.height))).toInt())
            val resized = Bitmap.createScaledBitmap(raw, targetW, targetH, true)
            try {
                val pixels = IntArray(targetW * targetH)
                resized.getPixels(pixels, 0, targetW, 0, 0, targetW, targetH)
                val floats = FloatArray(targetW * targetH)
                for (i in pixels.indices) {
                    val p = pixels[i]
                    val r = (p shr 16) and 0xFF
                    val g = (p shr 8) and 0xFF
                    val b = p and 0xFF
                    // 标准亮度灰度归一化 [0, 1]（与 PIL convert('L') 一致）
                    val lum = (0.299f * r + 0.587f * g + 0.114f * b) / 255.0f
                    floats[i] = lum
                }

                val shape = longArrayOf(1L, 1L, targetH.toLong(), targetW.toLong())
                OnnxTensor.createTensor(env, FloatBuffer.wrap(floats), shape).use { inputTensor ->
                    val inputName = session.inputNames.first()
                    session.run(mapOf(inputName to inputTensor)).use { result ->
                        @Suppress("UNCHECKED_CAST")
                        val out = result[0].value as Array<Array<FloatArray>>
                        val sb = StringBuilder()
                        var prevIdx = -1
                        for (step in out.indices) {
                            val logits = out[step][0]
                            var bestIdx = 0
                            var bestVal = Float.NEGATIVE_INFINITY
                            for (c in logits.indices) {
                                if (logits[c] > bestVal) {
                                    bestVal = logits[c]
                                    bestIdx = c
                                }
                            }
                            if (bestIdx != prevIdx && bestIdx != 0 && bestIdx < charset.size) {
                                sb.append(charset[bestIdx])
                            }
                            prevIdx = bestIdx
                        }
                        sb.toString()
                    }
                }
            } finally {
                if (resized !== raw) resized.recycle()
            }
        } finally {
            raw.recycle()
        }
    }

    @Volatile
    private var closed = false

    @Synchronized
    fun recognize(imageBytes: ByteArray): String {
        if (closed) return ""
        return decodeRawText(imageBytes).replace(Regex("[^A-Za-z0-9]"), "")
    }

    @Synchronized
    fun recognizeSingleGlyph(imageBytes: ByteArray): String {
        if (closed) return ""
        return decodeRawText(imageBytes).trim().take(1)
    }

    @Synchronized
    override fun close() {
        if (closed) return
        closed = true
        session.close()
    }
}
