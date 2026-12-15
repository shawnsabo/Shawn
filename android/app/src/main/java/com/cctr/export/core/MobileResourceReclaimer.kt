package com.cctr.export.core

import android.content.ComponentCallbacks2
import android.content.Context
import java.io.File
import java.util.concurrent.ConcurrentHashMap

/**
 * 移动端自动资源回收器：
 * 响应内存紧张信号、应用切后台、任务结束与最近任务滑除，主动卸载 ONNX 模型、回收 HTTP 连接池、
 * 并清理强杀遗留的临时分片目录（绝不误删 filesDir/export_checkpoints 断点目录）。
 */
object MobileResourceReclaimer {
    private val releasers = ConcurrentHashMap<String, () -> Unit>()

    @Volatile
    var isExportActiveProvider: () -> Boolean = { false }

    fun registerIdleReleaser(key: String, releaser: () -> Unit) {
        releasers[key] = releaser
    }

    fun unregisterIdleReleaser(key: String) {
        releasers.remove(key)
    }

    fun triggerRegisteredReleasers() {
        releasers.values.forEach { block ->
            runCatching { block.invoke() }
        }
    }

    fun cleanupOrphanedTempCaches(cacheDir: File, isExportActive: Boolean): Int {
        if (isExportActive || !cacheDir.isDirectory) return 0
        var removed = 0
        cacheDir.listFiles()?.forEach { child ->
            val name = child.name
            if (name.startsWith("pdf_chunks_") || name.startsWith("zip_chunks_") || name.startsWith("ai_pdf_")) {
                if (runCatching { child.deleteRecursively() }.getOrDefault(false)) {
                    removed++
                }
            }
        }
        return removed
    }

    fun releaseIdleResources(context: Context, reason: String) {
        val active = isExportActiveProvider()
        triggerRegisteredReleasers()
        runCatching { AiKnowledgeEngine.evictIdleConnections() }
        if (!active) {
            runCatching { cleanupOrphanedTempCaches(context.applicationContext.cacheDir, isExportActive = false) }
        }
        if (reason == "low_memory" || reason == "task_removed" || reason == "after_export") {
            runCatching { System.gc() }
        }
    }

    @Suppress("DEPRECATION")
    fun onMemoryTrim(context: Context, level: Int) {
        when (level) {
            ComponentCallbacks2.TRIM_MEMORY_UI_HIDDEN,
            ComponentCallbacks2.TRIM_MEMORY_RUNNING_MODERATE,
            ComponentCallbacks2.TRIM_MEMORY_RUNNING_LOW,
            ComponentCallbacks2.TRIM_MEMORY_RUNNING_CRITICAL,
            ComponentCallbacks2.TRIM_MEMORY_BACKGROUND,
            ComponentCallbacks2.TRIM_MEMORY_MODERATE,
            ComponentCallbacks2.TRIM_MEMORY_COMPLETE -> {
                val reason = if (level >= ComponentCallbacks2.TRIM_MEMORY_COMPLETE) "low_memory" else "trim_$level"
                releaseIdleResources(context, reason)
            }
        }
    }
}
