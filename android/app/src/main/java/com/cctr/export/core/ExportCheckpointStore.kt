package com.cctr.export.core

import org.json.JSONArray
import org.json.JSONObject
import java.io.File

data class ExportCheckpointMeta(
    val jobId: String,
    val baseName: String,
    val formatKey: String,
    val variantKey: String,
    val smartPagination: Boolean,
    val totalQuestions: Int,
    val completedQuestions: Int,
    val stage: String,
    val updatedAtMs: Long
)

/**
 * 磁盘级原子断点续导出存储（落盘至 filesDir/export_checkpoints/active_job）。
 * 切出、系统杀进程或断网重连后，无需重新登录抓题，也不必从 0% 重渲染。
 */
object ExportCheckpointStore {
    private const val ROOT_DIR_NAME = "export_checkpoints"
    private const val ACTIVE_DIR_NAME = "active_job"
    private const val META_FILE = "meta.json"
    private const val QUESTIONS_FILE = "questions.json"
    private const val CHUNKS_DIR = "chunks"
    private const val GROUPS_DIR = "groups"
    private const val IMG_CACHE_DIR = "img_cache"

    fun activeJobDir(filesDir: File): File = File(File(filesDir, ROOT_DIR_NAME), ACTIVE_DIR_NAME)

    fun chunksDir(jobDir: File): File = File(jobDir, CHUNKS_DIR)

    fun groupsDir(jobDir: File): File = File(jobDir, GROUPS_DIR)

    fun imgCacheDir(jobDir: File): File = File(jobDir, IMG_CACHE_DIR)

    private fun writeTextAtomic(target: File, text: String) {
        target.parentFile?.mkdirs()
        val tmp = File(target.parentFile, "${target.name}.tmp")
        tmp.writeText(text, Charsets.UTF_8)
        if (target.exists() && !target.delete()) {
            target.writeText(text, Charsets.UTF_8)
            tmp.delete()
            return
        }
        if (!tmp.renameTo(target)) {
            tmp.copyTo(target, overwrite = true)
            tmp.delete()
        }
    }

    fun promoteTempFile(tmpFile: File, targetFile: File): Boolean {
        if (!tmpFile.isFile || tmpFile.length() <= 0L) return false
        targetFile.parentFile?.mkdirs()
        if (targetFile.exists()) targetFile.delete()
        if (tmpFile.renameTo(targetFile)) return true
        return runCatching {
            tmpFile.copyTo(targetFile, overwrite = true)
            tmpFile.delete()
            true
        }.getOrDefault(false)
    }

    fun hasValidChunk(file: File): Boolean = file.isFile && file.length() > 256L

    fun saveMeta(filesDir: File, meta: ExportCheckpointMeta) {
        val dir = activeJobDir(filesDir).apply { mkdirs() }
        val obj = JSONObject().apply {
            put("jobId", meta.jobId)
            put("baseName", meta.baseName)
            put("formatKey", meta.formatKey)
            put("variantKey", meta.variantKey)
            put("smartPagination", meta.smartPagination)
            put("totalQuestions", meta.totalQuestions)
            put("completedQuestions", meta.completedQuestions)
            put("stage", meta.stage)
            put("updatedAtMs", meta.updatedAtMs)
        }
        writeTextAtomic(File(dir, META_FILE), obj.toString())
    }

    fun loadMeta(filesDir: File): ExportCheckpointMeta? {
        val metaFile = File(activeJobDir(filesDir), META_FILE)
        val qFile = File(activeJobDir(filesDir), QUESTIONS_FILE)
        if (!metaFile.isFile || !qFile.isFile || qFile.length() < 4L) return null
        return runCatching {
            val obj = JSONObject(metaFile.readText(Charsets.UTF_8))
            val jobId = obj.optString("jobId").trim()
            if (jobId.isEmpty()) return null
            ExportCheckpointMeta(
                jobId = jobId,
                baseName = obj.optString("baseName", "导出题库"),
                formatKey = obj.optString("formatKey", ExportFormat.MERGED_PDF.name),
                variantKey = obj.optString("variantKey", AnswerVariant.WITH_ANSWERS_RED.name),
                smartPagination = obj.optBoolean("smartPagination", true),
                totalQuestions = obj.optInt("totalQuestions", 0),
                completedQuestions = obj.optInt("completedQuestions", 0),
                stage = obj.optString("stage", "rendering"),
                updatedAtMs = obj.optLong("updatedAtMs", 0L)
            )
        }.getOrNull()
    }

    fun saveQuestions(filesDir: File, questions: List<QuestionItem>) {
        val dir = activeJobDir(filesDir).apply { mkdirs() }
        val arr = JSONArray()
        for (q in questions) {
            val optsArr = JSONArray()
            for (opt in q.options) {
                optsArr.put(
                    JSONObject().apply {
                        put("isTrue", opt.isTrue)
                        put("html", opt.html)
                    }
                )
            }
            arr.put(
                JSONObject().apply {
                    put("id", q.id)
                    put("questionType", q.questionType)
                    put("subjectHtml", q.subjectHtml)
                    put("answer", q.answer)
                    put("hasOptions", q.hasOptions)
                    put("options", optsArr)
                    put("subjectName", q.subjectName)
                    put("chapterName", q.chapterName)
                    put("analysisHtml", q.analysisHtml)
                    put("isChoice", q.isChoice)
                }
            )
        }
        writeTextAtomic(File(dir, QUESTIONS_FILE), arr.toString())
    }

    fun loadQuestions(filesDir: File): List<QuestionItem>? {
        val qFile = File(activeJobDir(filesDir), QUESTIONS_FILE)
        if (!qFile.isFile) return null
        return runCatching {
            val arr = JSONArray(qFile.readText(Charsets.UTF_8))
            List(arr.length()) { idx ->
                val o = arr.getJSONObject(idx)
                val optsJson = o.optJSONArray("options") ?: JSONArray()
                val opts = List(optsJson.length()) { oIdx ->
                    val oo = optsJson.getJSONObject(oIdx)
                    QuestionOption(
                        isTrue = oo.optBoolean("isTrue", false),
                        html = oo.optString("html", "")
                    )
                }
                QuestionItem(
                    id = o.getString("id"),
                    questionType = o.optString("questionType", "题目"),
                    subjectHtml = o.optString("subjectHtml", ""),
                    answer = o.optString("answer", ""),
                    hasOptions = o.optBoolean("hasOptions", opts.isNotEmpty()),
                    options = opts,
                    subjectName = o.optString("subjectName", "未分类学科"),
                    chapterName = o.optString("chapterName", "未分类章节"),
                    analysisHtml = o.optString("analysisHtml", ""),
                    isChoice = o.optBoolean("isChoice", false)
                )
            }
        }.getOrNull()?.takeIf { it.isNotEmpty() }
    }

    fun saveCachedImageMime(cacheDir: File, keyHex: String, mime: String) {
        writeTextAtomic(File(cacheDir, "$keyHex.mime"), mime)
    }

    fun loadCachedImage(cacheDir: File, keyHex: String): Pair<File, String>? {
        val binFile = File(cacheDir, "$keyHex.bin")
        val mimeFile = File(cacheDir, "$keyHex.mime")
        if (!binFile.isFile || binFile.length() <= 0L || !mimeFile.isFile) return null
        val mime = runCatching { mimeFile.readText(Charsets.UTF_8).trim() }.getOrNull().orEmpty()
        if (mime.isBlank()) return null
        return binFile to mime
    }

    fun saveGroupSha(groupsDir: File, groupIdx: Int, sha256: String) {
        writeTextAtomic(File(groupsDir, "grp_${groupIdx}.sha256"), sha256)
    }

    fun loadGroupSha(groupsDir: File, groupIdx: Int): String? {
        val shaFile = File(groupsDir, "grp_${groupIdx}.sha256")
        val pdfFile = File(groupsDir, "grp_${groupIdx}.pdf")
        if (!hasValidChunk(pdfFile) || !shaFile.isFile) return null
        val sha = runCatching { shaFile.readText(Charsets.UTF_8).trim() }.getOrNull().orEmpty()
        return sha.takeIf { it.length == 64 }
    }

    fun clearActiveCheckpoint(filesDir: File) {
        runCatching {
            val dir = activeJobDir(filesDir)
            if (dir.exists()) dir.deleteRecursively()
        }
    }
}
