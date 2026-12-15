package com.cctr.export.core

import android.content.Context
import android.os.PowerManager
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.util.concurrent.atomic.AtomicLong

data class BackgroundExportSnapshot(
    val active: Boolean = false,
    val kind: String = "", // "bank" or "ai"
    val title: String = "",
    val progress: Float? = null,
    val progressText: String = "",
    val engineLabel: String = "",
    val result: ExportedFileEntry? = null,
    val error: String? = null,
    val aiSavedName: String? = null,
    val cancelled: Boolean = false,
    val completionSeq: Long = 0L
)

/**
 * 进程级静默导出与断点续跑任务管理器：
 * - 脱离 Activity / ViewModel 生命周期，支持 ForegroundService + START_REDELIVER_INTENT + WakeLock 护航
 * - 支持全量题库与分片级磁盘断点续跑，异常/退杀重开免重登直接续跑
 * - 任务前后主动释放手机端闲置内存、OCR 与连接池资源
 */
object ExportTaskManager {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)
    private val completionCounter = AtomicLong(0L)

    private val _state = MutableStateFlow(BackgroundExportSnapshot())
    val state: StateFlow<BackgroundExportSnapshot> = _state.asStateFlow()

    private val _logs = MutableSharedFlow<String>(extraBufferCapacity = 64)
    val logs: SharedFlow<String> = _logs.asSharedFlow()

    @Volatile
    private var activeJob: Job? = null
    @Volatile
    private var explicitCancelRequested = false
    @Volatile
    private var lastNotifyMs = 0L

    private fun pushLog(msg: String) {
        _logs.tryEmit(msg)
    }

    private fun acquireWakeLock(appCtx: Context): PowerManager.WakeLock? {
        return runCatching {
            val pm = appCtx.getSystemService(Context.POWER_SERVICE) as? PowerManager ?: return@runCatching null
            pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "ZhiJuan:BackgroundExport").apply {
                setReferenceCounted(false)
                acquire(15L * 60L * 1000L)
            }
        }.getOrNull()
    }

    private fun updateProgressAndNotification(
        appCtx: Context,
        title: String,
        text: String,
        fraction: Float?,
        engineLabel: String?,
        force: Boolean = false
    ) {
        val now = System.currentTimeMillis()
        if (!force && now - lastNotifyMs < 220L) return
        lastNotifyMs = now
        _state.update { s ->
            if (!s.active) s
            else s.copy(
                progress = fraction?.coerceIn(0f, 1f) ?: s.progress,
                progressText = text,
                engineLabel = engineLabel ?: s.engineLabel
            )
        }
        val notifTitle = if (!engineLabel.isNullOrBlank()) "$title · $engineLabel" else title
        ExportForegroundService.startOrUpdate(appCtx, notifTitle, text, fraction, isInitialStart = false)
    }

    fun startBankExportWithCheckpoint(
        context: Context,
        baseName: String,
        format: ExportFormat,
        variant: AnswerVariant,
        smartPagination: Boolean,
        initialText: String,
        preloadedQuestions: List<QuestionItem>? = null,
        fetchQuestions: suspend (onFetchProgress: (String, Float) -> Unit) -> List<QuestionItem>
    ) {
        val appCtx = context.applicationContext
        if (_state.value.active) return

        explicitCancelRequested = false
        lastNotifyMs = 0L
        _state.value = BackgroundExportSnapshot(
            active = true,
            kind = "bank",
            title = baseName,
            progress = 0.02f,
            progressText = initialText,
            engineLabel = "",
            completionSeq = completionCounter.get()
        )
        ExportForegroundService.startOrUpdate(appCtx, "正在静默制版：$baseName", initialText, 0.02f, isInitialStart = true)

        activeJob = scope.launch {
            val wl = acquireWakeLock(appCtx)
            try {
                // 启动重负载导出前，主动卸载闲置 OCR 与连接池腾出手机内存
                MobileResourceReclaimer.releaseIdleResources(appCtx, "before_export")

                val questions = preloadedQuestions ?: fetchQuestions { msg, frac ->
                    updateProgressAndNotification(appCtx, "正在读取题库：$baseName", msg, frac, null)
                }

                // 持久化完整题库和元信息，作为磁盘断点的第一级保险（后续分片直接跳过抓题与登录）
                val existingMeta = if (preloadedQuestions != null) ExportCheckpointStore.loadMeta(appCtx.filesDir) else null
                val meta = existingMeta ?: ExportCheckpointMeta(
                    jobId = "job_${System.currentTimeMillis()}",
                    baseName = baseName,
                    formatKey = format.name,
                    variantKey = variant.name,
                    smartPagination = smartPagination,
                    totalQuestions = questions.size,
                    completedQuestions = 0,
                    stage = "rendering",
                    updatedAtMs = System.currentTimeMillis()
                )
                ExportCheckpointStore.saveQuestions(appCtx.filesDir, questions)
                ExportCheckpointStore.saveMeta(appCtx.filesDir, meta)

                val appExporter = PdfAndZipExporter(appCtx)
                val entry = try {
                    when (format) {
                        ExportFormat.MERGED_PDF -> appExporter.exportMergedPdfWithEngine(
                            questions = questions,
                            variant = variant,
                            baseName = baseName,
                            smartPagination = smartPagination,
                            checkpointFilesDir = appCtx.filesDir
                        ) { msg, frac, engine ->
                            updateProgressAndNotification(
                                appCtx,
                                "正在静默制版：$baseName",
                                msg,
                                frac,
                                engine,
                                force = frac != null && frac >= 0.90f
                            )
                        }
                        ExportFormat.CATEGORIZED_ZIP -> appExporter.exportCategorizedZipWithEngine(
                            questions = questions,
                            variant = variant,
                            baseName = baseName,
                            smartPagination = smartPagination,
                            checkpointFilesDir = appCtx.filesDir
                        ) { msg, frac, engine ->
                            updateProgressAndNotification(
                                appCtx,
                                "正在静默制版：$baseName",
                                msg,
                                frac,
                                engine,
                                force = frac != null && frac >= 0.90f
                            )
                        }
                        else -> {
                            val res = appExporter.exportFormattedFile(questions, format, variant, baseName) { msg, frac ->
                                updateProgressAndNotification(appCtx, "正在转换：$baseName", msg, frac, "快捷格式直出")
                            }
                            ExportCheckpointStore.clearActiveCheckpoint(appCtx.filesDir)
                            res
                        }
                    }
                } finally {
                    appExporter.evictIdleConnections()
                }

                val seq = completionCounter.incrementAndGet()
                _state.value = BackgroundExportSnapshot(
                    active = false,
                    kind = "bank",
                    title = baseName,
                    progress = 1f,
                    progressText = "导出完成：${entry.name}（共 ${entry.questionCount} 题）",
                    engineLabel = _state.value.engineLabel,
                    result = entry,
                    completionSeq = seq
                )
                pushLog("✓ 导出成功：${entry.name}（${entry.sizeBytes / 1024} KB）")
                ExportForegroundService.notifyFinished(
                    appCtx,
                    success = true,
                    title = "知卷 · 题库导出完成",
                    message = "${entry.name}（共 ${entry.questionCount} 题）已存至 Download/CCTRExport"
                )
            } catch (_: CancellationException) {
                if (explicitCancelRequested) {
                    ExportCheckpointStore.clearActiveCheckpoint(appCtx.filesDir)
                }
                val seq = completionCounter.incrementAndGet()
                val msg = if (explicitCancelRequested) "已取消后台导出并清理缓存" else "后台任务被系统暂停，已保存断点可继续"
                _state.value = BackgroundExportSnapshot(
                    active = false,
                    kind = "bank",
                    title = baseName,
                    progress = null,
                    progressText = msg,
                    cancelled = explicitCancelRequested,
                    error = if (explicitCancelRequested) null else msg,
                    completionSeq = seq
                )
                pushLog(msg)
            } catch (e: Exception) {
                val msg = e.message ?: "导出失败"
                val seq = completionCounter.incrementAndGet()
                val hasCheckpoint = ExportCheckpointStore.loadMeta(appCtx.filesDir) != null
                val fullMsg = if (hasCheckpoint) "$msg（已保留断点，可点击继续续跑）" else msg
                _state.value = BackgroundExportSnapshot(
                    active = false,
                    kind = "bank",
                    title = baseName,
                    progress = null,
                    progressText = "导出中断：$fullMsg",
                    error = fullMsg,
                    completionSeq = seq
                )
                pushLog("✗ 导出中断：$fullMsg")
                ExportForegroundService.notifyFinished(
                    appCtx,
                    success = false,
                    title = "知卷 · 导出中断（已保存断点）",
                    message = fullMsg
                )
            } finally {
                activeJob = null
                runCatching { if (wl?.isHeld == true) wl.release() }
                ExportForegroundService.stop(appCtx)
                MobileResourceReclaimer.releaseIdleResources(appCtx, "after_export")
            }
        }
    }

    fun resumeFromCheckpoint(context: Context): Boolean {
        val appCtx = context.applicationContext
        if (_state.value.active) return false
        val meta = ExportCheckpointStore.loadMeta(appCtx.filesDir) ?: return false
        val questions = ExportCheckpointStore.loadQuestions(appCtx.filesDir) ?: return false
        val format = ExportFormat.entries.firstOrNull { it.name == meta.formatKey } ?: ExportFormat.MERGED_PDF
        val variant = AnswerVariant.entries.firstOrNull { it.name == meta.variantKey } ?: AnswerVariant.WITH_ANSWERS_RED
        pushLog("↻ 从磁盘断点恢复导出：「${meta.baseName}」（已保存 ${meta.completedQuestions}/${meta.totalQuestions} 题）")
        startBankExportWithCheckpoint(
            context = appCtx,
            baseName = meta.baseName,
            format = format,
            variant = variant,
            smartPagination = meta.smartPagination,
            initialText = "正在从断点续跑（跳过已完成的 ${meta.completedQuestions}/${meta.totalQuestions} 题）…",
            preloadedQuestions = questions,
            fetchQuestions = { questions }
        )
        return true
    }

    fun discardCheckpoint(context: Context) {
        ExportCheckpointStore.clearActiveCheckpoint(context.applicationContext.filesDir)
    }

    fun startAiBundleExport(
        context: Context,
        title: String,
        initialText: String,
        task: suspend (onProgress: (String, Float?) -> Unit) -> String
    ) {
        val appCtx = context.applicationContext
        if (_state.value.active) return

        explicitCancelRequested = false
        lastNotifyMs = 0L
        _state.value = BackgroundExportSnapshot(
            active = true,
            kind = "ai",
            title = title,
            progress = 0.08f,
            progressText = initialText,
            engineLabel = "AI 融合出版",
            completionSeq = completionCounter.get()
        )
        ExportForegroundService.startOrUpdate(appCtx, "正在静默导出讲义：$title", initialText, 0.08f, isInitialStart = true)

        activeJob = scope.launch {
            val wl = acquireWakeLock(appCtx)
            try {
                MobileResourceReclaimer.releaseIdleResources(appCtx, "before_export")
                val savedName = task { msg, frac ->
                    updateProgressAndNotification(
                        appCtx,
                        "正在导出：$title",
                        msg,
                        frac,
                        "AI 融合出版",
                        force = frac != null && frac >= 0.90f
                    )
                }
                val seq = completionCounter.incrementAndGet()
                _state.value = BackgroundExportSnapshot(
                    active = false,
                    kind = "ai",
                    title = title,
                    progress = 1f,
                    progressText = "✓ 已导出至 Download/CCTRExport：$savedName",
                    aiSavedName = savedName,
                    completionSeq = seq
                )
                pushLog("✓ 融合讲义已导出：$savedName")
                ExportForegroundService.notifyFinished(
                    appCtx,
                    success = true,
                    title = "知卷 · AI 融合讲义导出完成",
                    message = "$savedName 已存至 Download/CCTRExport"
                )
            } catch (_: CancellationException) {
                val seq = completionCounter.incrementAndGet()
                _state.value = BackgroundExportSnapshot(
                    active = false,
                    kind = "ai",
                    title = title,
                    progress = null,
                    progressText = "已取消讲义导出",
                    cancelled = true,
                    completionSeq = seq
                )
                pushLog("已取消 AI 讲义导出")
            } catch (e: Exception) {
                val msg = e.message ?: "导出失败"
                val seq = completionCounter.incrementAndGet()
                _state.value = BackgroundExportSnapshot(
                    active = false,
                    kind = "ai",
                    title = title,
                    progress = null,
                    progressText = "✗ 导出失败：$msg",
                    error = msg,
                    completionSeq = seq
                )
                pushLog("✗ AI 讲义导出失败：$msg")
                ExportForegroundService.notifyFinished(
                    appCtx,
                    success = false,
                    title = "知卷 · AI 讲义导出失败",
                    message = msg
                )
            } finally {
                activeJob = null
                runCatching { if (wl?.isHeld == true) wl.release() }
                ExportForegroundService.stop(appCtx)
                MobileResourceReclaimer.releaseIdleResources(appCtx, "after_export")
            }
        }
    }

    fun cancelCurrentExport(context: Context) {
        explicitCancelRequested = true
        activeJob?.cancel()
        ExportCheckpointStore.clearActiveCheckpoint(context.applicationContext.filesDir)
        ExportForegroundService.stop(context.applicationContext)
    }

    fun pauseForSystemTimeout(context: Context) {
        explicitCancelRequested = false
        activeJob?.cancel()
        ExportForegroundService.stop(context.applicationContext)
    }

    fun clearOutcome() {
        _state.update { s ->
            if (s.active) s else BackgroundExportSnapshot(completionSeq = s.completionSeq)
        }
    }
}
