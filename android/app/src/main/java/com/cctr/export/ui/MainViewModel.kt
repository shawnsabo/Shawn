package com.cctr.export.ui

import android.app.Application
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.provider.OpenableColumns
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.cctr.export.core.AiKnowledgeEngine
import com.cctr.export.core.AiScenarioPreset
import com.cctr.export.core.AnswerVariant
import com.cctr.export.core.CaptchaOcr
import com.cctr.export.core.CctrApiClient
import com.cctr.export.core.ChapterItem
import com.cctr.export.core.ExportCheckpointMeta
import com.cctr.export.core.ExportCheckpointStore
import com.cctr.export.core.ExportFormat
import com.cctr.export.core.ExportTaskManager
import com.cctr.export.core.ExportedFileEntry
import com.cctr.export.core.FormatConverter
import com.cctr.export.core.FusedLayoutMode
import com.cctr.export.core.MobileAiConfig
import com.cctr.export.core.MobileKnowledgeTopic
import com.cctr.export.core.MobileNoteItem
import com.cctr.export.core.MobileResourceReclaimer
import com.cctr.export.core.PdfAndZipExporter
import com.cctr.export.core.PracticeItem
import com.cctr.export.core.PreprocessSummary
import com.cctr.export.core.QuestionItem
import com.cctr.export.core.QuestionOption
import com.cctr.export.core.QuestionTypeItem
import com.cctr.export.core.WebPlatformExtractor
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicLong

enum class SourceTab(val label: String) {
    CCTR("融智云考"),
    CHAOXING("学习通"),
    YUKETANG("雨课堂"),
    ZHIHUISHU("智慧树/MOOC"),
    LOCAL_FILE("本地文件")
}

data class SavedAccount(
    val schoolCode: String,
    val username: String
)

data class LogEntry(
    val id: Long,
    val text: String
)

data class SavedFileUi(
    val file: File,
    val name: String,
    val ext: String,
    val sizeKb: Long,
    val path: String
)

data class MainUiState(
    val darkMode: Boolean = false,
    val activeTab: Int = 0, // 0=题库制版, 1=AI备考, 2=审校日志, 3=我的文件
    val wizardStep: Int = 1, // 1=接入源, 2=选练习, 3=导出设置
    val sourceTab: SourceTab = SourceTab.CCTR,
    val yuketangPresetKey: String = "yuketang",
    val browserVisible: Boolean = false,
    val browserInitialUrl: String = "https://i.chaoxing.com",
    val browserNonce: Int = 0,
    val browserStatus: String = "请登录后进入具体作业/测验页再提取",
    val captureBusy: Boolean = false,
    val capturedCount: Int = 0,
    val importBusy: Boolean = false,
    val externalError: String? = null,
    val ocrReady: Boolean = false,
    val schoolCode: String = "",
    val username: String = "",
    val password: String = "",
    val savedAccounts: List<SavedAccount> = emptyList(),
    val captchaCode: String = "",
    val captchaBitmap: Bitmap? = null,
    val captchaLoading: Boolean = false,
    val captchaStatus: String = "正在获取验证码…",
    val captchaAutoRecognized: Boolean = false,
    val captchaError: String? = null,
    val loginBusy: Boolean = false,
    val loginError: String? = null,
    val practices: List<PracticeItem> = emptyList(),
    val practiceSearch: String = "",
    val selectedPracticeIds: Set<Int> = emptySet(),
    val chapters: List<ChapterItem> = emptyList(),
    val questionTypes: List<QuestionTypeItem> = emptyList(),
    val selectedChapterIds: Set<String> = emptySet(),
    val selectedTypeIds: Set<String> = emptySet(),
    val practicedOnly: Boolean = false,
    val smartPagination: Boolean = true,
    val answerVariant: AnswerVariant = AnswerVariant.WITH_ANSWERS_RED,
    val exportFormat: ExportFormat = ExportFormat.MERGED_PDF,
    val exporting: Boolean = false,
    val exportProgress: Float? = null,
    val exportProgressText: String = "",
    val exportEngineLabel: String = "",
    val exportResult: ExportedFileEntry? = null,
    val exportError: String? = null,
    val pendingCheckpoint: ExportCheckpointMeta? = null,
    val logs: List<LogEntry> = emptyList(),
    val savedFiles: List<SavedFileUi> = emptyList(),
    // ── v6.0 AI 备考工坊状态 ──
    val aiTitle: String = "知卷 AI 考点融合讲义",
    val aiQuestions: List<QuestionItem> = emptyList(),
    val aiNotes: List<MobileNoteItem> = emptyList(),
    val aiTopics: List<MobileKnowledgeTopic> = emptyList(),
    val aiActiveTopicIdx: Int = 0,
    val aiPreprocess: PreprocessSummary = PreprocessSummary(),
    val aiScenario: AiScenarioPreset = AiScenarioPreset.STANDARD,
    val aiEngineMode: Int = 0, // 0=秒速离线归类, 1=一键跳豆包/千问, 2=局域网/云端AI直连
    val aiConfig: MobileAiConfig = MobileAiConfig(),
    val aiBusy: Boolean = false,
    val aiStatusMsg: String = "",
    val aiExplanations: Map<String, String> = emptyMap(),
    val aiQuizMode: Boolean = false,
    val aiWrongOnly: Boolean = false,
    val aiQuizPicks: Map<String, List<Int>> = emptyMap(),
    val aiQuizMultiDraft: Map<String, List<Int>> = emptyMap(),
    val aiQuizSelfMarks: Map<String, Boolean> = emptyMap(),
    val aiFusedLayout: FusedLayoutMode = FusedLayoutMode.INLINE,
    val aiToast: String? = null
)

class MainViewModel(application: Application) : AndroidViewModel(application) {
    private val api = CctrApiClient()
    private val exporter = PdfAndZipExporter(application)
    private val prefs = application.getSharedPreferences("cctr_atelier_prefs", Context.MODE_PRIVATE)

    private val localBanks = ConcurrentHashMap<Int, List<QuestionItem>>()
    private val nextLocalBankId = AtomicInteger(-1)

    private val ocrMutex = Mutex()
    @Volatile
    private var ocrInstance: CaptchaOcr? = null
    @Volatile
    private var ocrInitAttempted = false

    private val nextLogId = AtomicLong(1L)
    private var lastProgressPushMs = 0L
    private var aiWorkJob: Job? = null
    private var persistJob: Job? = null
    private var ocrIdleReleaseJob: Job? = null

    private val _state = MutableStateFlow(
        MainUiState(
            darkMode = prefs.getBoolean("dark_mode", false),
            savedAccounts = loadSavedAccounts(),
            aiConfig = loadAiConfig()
        )
    )
    val state: StateFlow<MainUiState> = _state.asStateFlow()

    private var lastHandledExportSeq = -1L

    init {
        refreshSavedFiles()
        restoreWorkspaceFromDisk()
        refreshPendingCheckpoint()
        MobileResourceReclaimer.registerIdleReleaser("main_vm") {
            releaseOcrResources("系统空闲/内存回收")
            api.evictIdleConnections()
            exporter.evictIdleConnections()
            if (_state.value.wizardStep > 1 && _state.value.captchaBitmap != null) {
                _state.update { it.copy(captchaBitmap = null) }
            }
        }
        observeBackgroundExports()
    }

    private fun refreshPendingCheckpoint() {
        if (ExportTaskManager.state.value.active) return
        val meta = ExportCheckpointStore.loadMeta(getApplication<Application>().filesDir)
        _state.update { it.copy(pendingCheckpoint = meta) }
    }

    private fun observeBackgroundExports() {
        viewModelScope.launch {
            ExportTaskManager.state.collect { snap ->
                when (snap.kind) {
                    "bank" -> {
                        val isNewCompletion = !snap.active && snap.completionSeq > 0L && snap.completionSeq > lastHandledExportSeq
                        if (isNewCompletion) {
                            lastHandledExportSeq = snap.completionSeq
                            if (snap.result != null) {
                                refreshSavedFiles()
                            }
                        }
                        val nextCp = if (snap.active) null else ExportCheckpointStore.loadMeta(getApplication<Application>().filesDir)
                        _state.update { s ->
                            s.copy(
                                exporting = snap.active,
                                exportProgress = snap.progress,
                                exportProgressText = snap.progressText,
                                exportEngineLabel = snap.engineLabel,
                                pendingCheckpoint = nextCp,
                                exportResult = if (snap.result != null) snap.result else if (snap.active) null else s.exportResult,
                                exportError = when {
                                    snap.active -> null
                                    snap.error != null -> snap.error
                                    snap.cancelled -> "已取消后台导出"
                                    else -> s.exportError
                                }
                            )
                        }
                    }
                    "ai" -> {
                        val isNewCompletion = !snap.active && snap.completionSeq > 0L && snap.completionSeq > lastHandledExportSeq
                        _state.update { s ->
                            s.copy(
                                aiBusy = snap.active,
                                aiStatusMsg = snap.progressText
                            )
                        }
                        if (isNewCompletion) {
                            lastHandledExportSeq = snap.completionSeq
                            snap.aiSavedName?.let { savedName ->
                                refreshSavedFiles()
                                showAiToast("✓ 导出成功：$savedName（可在「我的文件」直接打开或分享）")
                            }
                        }
                    }
                }
            }
        }
        viewModelScope.launch {
            ExportTaskManager.logs.collect { msg -> appendLog(msg) }
        }
    }

    fun toggleDarkMode() {
        val next = !_state.value.darkMode
        prefs.edit().putBoolean("dark_mode", next).apply()
        _state.update { it.copy(darkMode = next) }
    }

    fun clearAiToast() = _state.update { it.copy(aiToast = null) }

    private fun showAiToast(msg: String) {
        _state.update { it.copy(aiToast = msg) }
        appendLog(msg)
    }

    private fun loadAiConfig(): MobileAiConfig {
        return MobileAiConfig(
            presetKey = prefs.getString("ai_preset", "lan_zhijuan") ?: "lan_zhijuan",
            baseUrl = prefs.getString("ai_base_url", "http://192.168.1.100:11434/v1") ?: "http://192.168.1.100:11434/v1",
            apiKey = prefs.getString("ai_api_key", "") ?: "",
            modelName = prefs.getString("ai_model", "qwen3_1.7b") ?: "qwen3_1.7b"
        )
    }

    fun updateAiConfig(next: MobileAiConfig) {
        prefs.edit()
            .putString("ai_preset", next.presetKey)
            .putString("ai_base_url", next.baseUrl)
            .putString("ai_api_key", next.apiKey)
            .putString("ai_model", next.modelName)
            .apply()
        _state.update { it.copy(aiConfig = next) }
    }

    private suspend fun getOrInitOcr(): CaptchaOcr? {
        ocrInstance?.let {
            scheduleOcrAutoRelease()
            return it
        }
        if (ocrInitAttempted) return null
        return ocrMutex.withLock {
            ocrInstance?.let {
                scheduleOcrAutoRelease()
                return@withLock it
            }
            if (ocrInitAttempted) return@withLock null
            ocrInitAttempted = true
            val created = withContext(Dispatchers.IO) {
                runCatching { CaptchaOcr(getApplication()) }.getOrNull()
            }
            ocrInstance = created
            if (created != null) {
                _state.update { it.copy(ocrReady = true) }
                appendLog("✓ 端侧 OCR 引擎就绪（${created.acceleratorName} · 闲置 45s 自动释放）")
                scheduleOcrAutoRelease()
            }
            created
        }
    }

    private fun scheduleOcrAutoRelease() {
        ocrIdleReleaseJob?.cancel()
        ocrIdleReleaseJob = viewModelScope.launch {
            delay(45_000L)
            releaseOcrResources("闲置超时自动释放")
        }
    }

    private fun releaseOcrResources(reason: String) {
        ocrIdleReleaseJob?.cancel()
        ocrIdleReleaseJob = null
        val inst = ocrInstance ?: return
        ocrInstance = null
        ocrInitAttempted = false
        runCatching { inst.close() }
        _state.update { it.copy(ocrReady = false) }
        if (reason.isNotBlank()) {
            appendLog("♻ 已自动释放端侧 OCR 模型内存（$reason）")
        }
    }

    private fun loadSavedAccounts(): List<SavedAccount> {
        val raw = prefs.getString("saved_accounts", "[]") ?: "[]"
        val arr = runCatching { JSONArray(raw) }.getOrNull() ?: return emptyList()
        val out = mutableListOf<SavedAccount>()
        for (i in 0 until arr.length()) {
            val obj = arr.optJSONObject(i) ?: continue
            val sc = obj.optString("school").trim()
            val un = obj.optString("username").trim()
            if (sc.isNotEmpty() && un.isNotEmpty()) {
                out += SavedAccount(sc, un)
            }
        }
        return out.take(6)
    }

    private fun persistSavedAccounts(list: List<SavedAccount>) {
        val arr = JSONArray()
        list.take(6).forEach { acc ->
            arr.put(JSONObject().apply {
                put("school", acc.schoolCode)
                put("username", acc.username)
            })
        }
        prefs.edit().putString("saved_accounts", arr.toString()).apply()
    }

    fun applySavedAccount(acc: SavedAccount) {
        _state.update { it.copy(schoolCode = acc.schoolCode, username = acc.username, loginError = null) }
    }

    fun removeSavedAccount(acc: SavedAccount) {
        val updated = _state.value.savedAccounts.filterNot { it.schoolCode == acc.schoolCode && it.username == acc.username }
        persistSavedAccounts(updated)
        _state.update { it.copy(savedAccounts = updated) }
    }

    private fun rememberAccount(school: String, username: String) {
        val s = school.trim()
        val u = username.trim()
        if (s.isEmpty() || u.isEmpty()) return
        val updated = (listOf(SavedAccount(s, u)) + _state.value.savedAccounts.filterNot {
            it.schoolCode == s && it.username == u
        }).take(6)
        persistSavedAccounts(updated)
        _state.update { it.copy(savedAccounts = updated) }
    }

    private fun appendLog(msg: String) {
        val ts = SimpleDateFormat("HH:mm:ss", Locale.CHINA).format(Date())
        val entry = LogEntry(id = nextLogId.getAndIncrement(), text = "[$ts] $msg")
        _state.update { s -> s.copy(logs = (s.logs + entry).takeLast(120)) }
    }

    private fun updateExportProgressThrottled(text: String, fraction: Float?, force: Boolean = false) {
        val now = System.currentTimeMillis()
        if (!force && now - lastProgressPushMs < 200L) return
        lastProgressPushMs = now
        _state.update { s ->
            s.copy(
                exportProgressText = text,
                exportProgress = fraction?.coerceIn(0f, 1f) ?: s.exportProgress
            )
        }
    }

    fun setTab(tab: Int) {
        if (tab == 3) refreshSavedFiles()
        _state.update { it.copy(activeTab = tab) }
    }

    fun setSourceTab(tab: SourceTab) {
        _state.update { it.copy(sourceTab = tab, externalError = null, loginError = null) }
        if (tab == SourceTab.CCTR && _state.value.captchaBitmap == null && !_state.value.captchaLoading) {
            loadCaptcha()
        }
    }

    fun ensureCaptchaIfNeeded() {
        val s = _state.value
        if (s.sourceTab == SourceTab.CCTR && s.captchaBitmap == null && !s.captchaLoading && s.captchaError == null) {
            loadCaptcha()
        }
    }

    fun setYuketangPreset(key: String) {
        _state.update { it.copy(yuketangPresetKey = key) }
    }

    fun updateBrowserPageHint(rawJson: String) {
        if (_state.value.captureBusy) return
        runCatching {
            val o = JSONObject(rawJson)
            val c = o.optInt("count", 0)
            if (c > 0) {
                _state.update { it.copy(browserStatus = "✓ 检测到当前页约 $c 道题，点击右上角「提取本页」即可捕获") }
            }
        }
    }

    fun openPlatformBrowser(presetKey: String) {
        val preset = WebPlatformExtractor.PLATFORM_PRESETS.firstOrNull { it.key == presetKey }
            ?: WebPlatformExtractor.PLATFORM_PRESETS.first()
        _state.update {
            it.copy(
                browserVisible = true,
                browserInitialUrl = preset.url,
                browserNonce = it.browserNonce + 1,
                browserStatus = "正在打开 ${preset.label}，登录后进入作业/测验页提取",
                externalError = null
            )
        }
    }

    fun finishBrowserCaptureAndProceed() {
        _state.update { s ->
            s.copy(
                browserVisible = false,
                wizardStep = if (s.practices.isNotEmpty()) 2 else s.wizardStep
            )
        }
    }

    fun closePlatformBrowser() {
        _state.update { it.copy(browserVisible = false) }
    }

    fun setWizardStep(step: Int) {
        if (step > 1 && _state.value.practices.isEmpty()) return
        if (step == 3 && _state.value.selectedPracticeIds.isEmpty()) return
        _state.update { it.copy(wizardStep = step) }
    }

    fun signOut() {
        // 仅退出融智云考登录态，保留用户辛苦抓取/导入的本地题库条目
        val retainedLocal = _state.value.practices.filter { it.courseId == "__local_bank__" }
        val retainedIds = _state.value.selectedPracticeIds.filter { id -> retainedLocal.any { it.id == id } }.toSet()
        _state.update {
            it.copy(
                wizardStep = if (retainedLocal.isNotEmpty()) 2 else 1,
                password = "",
                captchaCode = "",
                practices = retainedLocal,
                practiceSearch = "",
                selectedPracticeIds = retainedIds,
                chapters = emptyList(),
                questionTypes = emptyList(),
                selectedChapterIds = emptySet(),
                selectedTypeIds = emptySet(),
                capturedCount = retainedLocal.size,
                exportResult = null,
                exportError = null,
                exportProgress = null,
                exportProgressText = "",
                loginError = null,
                externalError = null
            )
        }
        if (_state.value.sourceTab == SourceTab.CCTR) {
            loadCaptcha()
        }
        schedulePersistWorkspace()
    }

    fun clearLogs() = _state.update { it.copy(logs = emptyList()) }

    fun updateSchoolCode(v: String) = _state.update { it.copy(schoolCode = v) }
    fun updateUsername(v: String) = _state.update { it.copy(username = v) }
    fun updatePassword(v: String) = _state.update { it.copy(password = v) }
    fun updateCaptchaCode(v: String) = _state.update { it.copy(captchaCode = v) }
    fun updatePracticeSearch(q: String) = _state.update { it.copy(practiceSearch = q) }
    fun setAnswerVariant(v: AnswerVariant) = _state.update { it.copy(answerVariant = v) }
    fun setExportFormat(f: ExportFormat) = _state.update { it.copy(exportFormat = f) }
    fun setPracticedOnly(only: Boolean) = _state.update { it.copy(practicedOnly = only) }
    fun setSmartPagination(enabled: Boolean) = _state.update { it.copy(smartPagination = enabled) }

    fun loadCaptcha() {
        if (_state.value.captchaLoading) return
        _state.update {
            it.copy(
                captchaLoading = true,
                captchaStatus = "正在获取并自动识别…",
                captchaAutoRecognized = false,
                captchaError = null
            )
        }
        viewModelScope.launch {
            try {
                val (bmp, recognized) = withContext(Dispatchers.IO) {
                    val ocr = getOrInitOcr()
                    var bestBytes = ByteArray(0)
                    var bestCode = ""
                    val tries = if (ocr != null) 3 else 1
                    for (attempt in 1..tries) {
                        val bytes = api.fetchCaptcha()
                        bestBytes = bytes
                        val code = ocr?.recognize(bytes).orEmpty()
                        if (code.length == 4) {
                            bestCode = code
                            break
                        }
                    }
                    val decodedBmp = BitmapFactory.decodeByteArray(bestBytes, 0, bestBytes.size)
                        ?: error("验证码图片解码失败")
                    decodedBmp to bestCode
                }
                _state.update {
                    it.copy(
                        captchaBitmap = bmp,
                        captchaCode = recognized,
                        captchaLoading = false,
                        captchaAutoRecognized = recognized.length == 4,
                        captchaStatus = if (recognized.length == 4) "✓ 已自动识别" else "请手动输入右侧字符"
                    )
                }
                appendLog(
                    if (recognized.length == 4) "✓ 验证码已获取并自动识别为 $recognized"
                    else "✓ 验证码图片已显示（等待手动输入）"
                )
            } catch (e: Exception) {
                _state.update {
                    it.copy(
                        captchaLoading = false,
                        captchaError = e.message ?: "获取验证码失败",
                        captchaStatus = "获取失败，点击重试"
                    )
                }
                appendLog("✗ 验证码获取失败：${e.message}")
            }
        }
    }

    fun loginAndLoadPractices() {
        val s = _state.value
        if (s.schoolCode.isBlank() || s.username.isBlank() || s.password.isBlank() || s.captchaCode.isBlank()) {
            _state.update { it.copy(loginError = "请填写学校代码、账号、密码和验证码") }
            return
        }
        _state.update { it.copy(loginBusy = true, loginError = null) }
        viewModelScope.launch {
            try {
                val list = withContext(Dispatchers.IO) {
                    api.login(s.schoolCode, s.username, s.password, s.captchaCode)
                    api.getPracticeList()
                }
                val unique = list.distinctBy { "${it.lessonName}|${it.practiceName}" }
                    .sortedWith(compareBy({ it.lessonName }, { it.practiceName }))
                rememberAccount(s.schoolCode, s.username)
                releaseOcrResources("登录成功立即释放")
                _state.update {
                    it.copy(
                        loginBusy = false,
                        captchaBitmap = null,
                        practices = unique,
                        selectedPracticeIds = unique.map { p -> p.id }.toSet(),
                        wizardStep = 2
                    )
                }
                appendLog("✓ 登录成功，共读取 ${unique.size} 个练习")
            } catch (e: Exception) {
                _state.update { it.copy(loginBusy = false, loginError = e.message ?: "登录失败", captchaCode = "") }
                appendLog("✗ 登录失败：${e.message}")
                loadCaptcha()
            }
        }
    }

    fun ingestCapturedWebPayload(rawJson: String) {
        if (_state.value.captureBusy) return
        _state.update { it.copy(captureBusy = true, browserStatus = "正在提取并解密混淆汉字…") }
        viewModelScope.launch {
            try {
                val (title, questions) = withContext(Dispatchers.Default) {
                    val ocr = getOrInitOcr()
                    WebPlatformExtractor.parseCapturedPayload(rawJson) { png ->
                        ocr?.recognizeSingleGlyph(png).orEmpty()
                    }
                }
                val bankId = nextLocalBankId.getAndDecrement()
                localBanks[bankId] = questions
                val sourceName = questions.firstOrNull()?.subjectName ?: "网页捕获"
                val newPractice = PracticeItem(
                    id = bankId,
                    courseId = "__local_bank__",
                    practiseId = bankId.toString(),
                    teacherId = sourceName,
                    lessonName = sourceName,
                    practiceName = title,
                    teacherName = sourceName,
                    finishTime = "",
                    questionCount = questions.size
                )
                _state.update { s ->
                    s.copy(
                        captureBusy = false,
                        capturedCount = s.capturedCount + 1,
                        practices = s.practices + newPractice,
                        selectedPracticeIds = s.selectedPracticeIds + bankId,
                        browserStatus = "✓ 已加入「$title」(${questions.size} 题)，可继续抓取或点右侧完成"
                    )
                }
                schedulePersistWorkspace()
                appendLog("✓ 网页捕获成功：「$title」（${questions.size} 题 · $sourceName）")
            } catch (e: Exception) {
                _state.update {
                    it.copy(
                        captureBusy = false,
                        browserStatus = "✗ ${e.message ?: "未检测到题目节点"}"
                    )
                }
                appendLog("✗ 网页提取失败：${e.message}")
            }
        }
    }

    private fun queryUriDisplayName(context: Context, uri: Uri): String {
        context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) {
                val idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                if (idx >= 0) return c.getString(idx).orEmpty()
            }
        }
        return uri.lastPathSegment?.substringAfterLast('/')?.ifBlank { "导入题库.txt" } ?: "导入题库.txt"
    }

    fun importUriFiles(context: Context, uris: List<Uri>) {
        if (uris.isEmpty() || _state.value.importBusy) return
        _state.update { it.copy(importBusy = true, externalError = null) }
        viewModelScope.launch {
            try {
                val added = withContext(Dispatchers.IO) {
                    val out = mutableListOf<PracticeItem>()
                    for (uri in uris) {
                        val name = queryUriDisplayName(context, uri)
                        val bytes = context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                            ?: error("无法读取文件：$name")
                        val (title, qs) = FormatConverter.importFromBytes(name, bytes)
                        val bankId = nextLocalBankId.getAndDecrement()
                        localBanks[bankId] = qs
                        val extLabel = name.substringAfterLast('.', "FILE").uppercase()
                        out += PracticeItem(
                            id = bankId,
                            courseId = "__local_bank__",
                            practiseId = bankId.toString(),
                            teacherId = extLabel,
                            lessonName = "本地导入 ($extLabel)",
                            practiceName = title,
                            teacherName = extLabel,
                            finishTime = "",
                            questionCount = qs.size
                        )
                        appendLog("✓ 导入题库：「$name」共 ${qs.size} 题")
                    }
                    out
                }
                _state.update { s ->
                    s.copy(
                        importBusy = false,
                        practices = s.practices + added,
                        selectedPracticeIds = s.selectedPracticeIds + added.map { it.id },
                        wizardStep = 2
                    )
                }
                schedulePersistWorkspace()
            } catch (e: Exception) {
                _state.update {
                    it.copy(
                        importBusy = false,
                        externalError = e.message ?: "导入失败"
                    )
                }
                appendLog("✗ 导入失败：${e.message}")
            }
        }
    }

    fun togglePractice(id: Int) {
        _state.update { s ->
            val next = s.selectedPracticeIds.toMutableSet()
            if (!next.add(id)) next.remove(id)
            s.copy(selectedPracticeIds = next)
        }
    }

    fun toggleSelectAllPractices() {
        _state.update { s ->
            val allIds = s.practices.map { it.id }.toSet()
            val next = if (s.selectedPracticeIds.size == allIds.size) emptySet() else allIds
            s.copy(selectedPracticeIds = next)
        }
    }

    fun proceedToExportSettings() {
        val s = _state.value
        val selected = s.practices.filter { it.id in s.selectedPracticeIds }
        if (selected.isEmpty()) {
            _state.update { it.copy(exportError = "请至少选择一个练习") }
            return
        }
        viewModelScope.launch {
            val first = selected.first()
            val (chapters, qtypes) = if (first.courseId == "__local_bank__") {
                val qs = selected.flatMap { localBanks[it.id].orEmpty() }
                val ch = qs.map { it.chapterName }.distinct().map { ChapterItem(it, "__local_bank__", it) }
                val qt = qs.map { it.questionType }.distinct().map { QuestionTypeItem(it, it, it) }
                ch to qt
            } else {
                withContext(Dispatchers.IO) {
                    runCatching { api.getChapterAndQuestionTypes(first) }
                        .getOrElse { emptyList<ChapterItem>() to emptyList<QuestionTypeItem>() }
                }
            }
            _state.update {
                it.copy(
                    chapters = chapters,
                    questionTypes = qtypes,
                    selectedChapterIds = emptySet(),
                    selectedTypeIds = emptySet(),
                    exportError = null,
                    wizardStep = 3
                )
            }
        }
    }

    fun toggleChapter(id: String) {
        _state.update { s ->
            val next = s.selectedChapterIds.toMutableSet()
            if (!next.add(id)) next.remove(id)
            s.copy(selectedChapterIds = next)
        }
    }

    fun toggleType(id: String) {
        _state.update { s ->
            val next = s.selectedTypeIds.toMutableSet()
            if (!next.add(id)) next.remove(id)
            s.copy(selectedTypeIds = next)
        }
    }

    fun cancelExport() {
        ExportTaskManager.cancelCurrentExport(getApplication())
    }

    fun resumePendingExport() {
        if (ExportTaskManager.resumeFromCheckpoint(getApplication())) {
            _state.update { it.copy(pendingCheckpoint = null, exportError = null) }
        }
    }

    fun discardPendingExport() {
        ExportTaskManager.discardCheckpoint(getApplication())
        _state.update { it.copy(pendingCheckpoint = null, exportError = null) }
        appendLog("已清理未完成的后台导出断点缓存")
    }

    fun startExport() {
        val s = _state.value
        if (s.exporting || ExportTaskManager.state.value.active) return
        val selected = s.practices.filter { it.id in s.selectedPracticeIds }
        if (selected.isEmpty()) return

        val filterChapters = s.chapters.filter { it.id in s.selectedChapterIds }
        val filterTypes = s.questionTypes.filter { (it.questionTypeId.ifBlank { it.id }) in s.selectedTypeIds }
        val baseName = if (selected.size == 1) selected.first().practiceName else "多平台题库导出_${selected.size}份"
        val format = s.exportFormat
        val variant = s.answerVariant
        val smartPagination = s.smartPagination
        val practicedOnly = s.practicedOnly
        val localSnapshot = selected
            .filter { it.courseId == "__local_bank__" }
            .associate { it.id to localBanks[it.id].orEmpty() }
        val apiRef = api

        appendLog("开始后台静默导出 ${selected.size} 个练习（格式：${format.label} · 支持断点续跑）")
        ExportTaskManager.startBankExportWithCheckpoint(
            context = getApplication(),
            baseName = baseName,
            format = format,
            variant = variant,
            smartPagination = smartPagination,
            initialText = "正在读取与整合 ${selected.size} 项题库…"
        ) { onFetchProgress ->
            fetchSelectedPracticeQuestionsWith(
                apiClient = apiRef,
                localMap = localSnapshot,
                selected = selected,
                filterChapters = filterChapters,
                filterTypes = filterTypes,
                practicedOnly = practicedOnly,
                onProgress = onFetchProgress
            )
        }
    }

    private fun ensureUniqueQuestionIds(existing: List<QuestionItem>, incoming: List<QuestionItem>, nsPrefix: String): List<QuestionItem> {
        val seen = existing.map { it.id }.toHashSet()
        return incoming.map { q ->
            if (seen.add(q.id)) {
                q
            } else {
                var nid = "${nsPrefix}:${q.id}"
                var seq = 2
                while (!seen.add(nid)) {
                    nid = "${nsPrefix}_${seq}:${q.id}"
                    seq++
                }
                q.copy(id = nid)
            }
        }
    }

    private suspend fun fetchSelectedPracticeQuestionsWith(
        apiClient: CctrApiClient,
        localMap: Map<Int, List<QuestionItem>>,
        selected: List<PracticeItem>,
        filterChapters: List<ChapterItem> = emptyList(),
        filterTypes: List<QuestionTypeItem> = emptyList(),
        practicedOnly: Boolean = false,
        onProgress: (String, Float) -> Unit
    ): List<QuestionItem> = withContext(Dispatchers.IO) {
        val sem = Semaphore(4)
        val done = AtomicInteger(0)
        val totalPractices = selected.size.coerceAtLeast(1)
        val chNames = filterChapters.map { it.name }.toSet()
        val qtNames = filterTypes.map { it.name }.toSet()
        val perPractice = coroutineScope {
            selected.map { p ->
                async(Dispatchers.IO) {
                    sem.withPermit {
                        val qs = if (p.courseId == "__local_bank__") {
                            var raw = localMap[p.id].orEmpty()
                            if (chNames.isNotEmpty()) raw = raw.filter { it.chapterName in chNames }
                            if (qtNames.isNotEmpty()) raw = raw.filter { it.questionType in qtNames }
                            raw
                        } else {
                            apiClient.queryQuestions(p, filterChapters, filterTypes, practicedOnly)
                        }
                        val finishedCount = done.incrementAndGet()
                        onProgress(
                            "已整合 $finishedCount/$totalPractices 项题库…",
                            0.02f + 0.25f * finishedCount / totalPractices
                        )
                        (p.practiseId.ifBlank { p.id.toString() }) to qs
                    }
                }
            }.awaitAll()
        }
        val merged = ArrayList<QuestionItem>()
        for ((ns, qs) in perPractice) {
            merged.addAll(ensureUniqueQuestionIds(merged, qs, ns))
        }
        merged
    }

    private suspend fun fetchSelectedPracticeQuestions(
        selected: List<PracticeItem>,
        filterChapters: List<ChapterItem> = emptyList(),
        filterTypes: List<QuestionTypeItem> = emptyList(),
        practicedOnly: Boolean = false
    ): List<QuestionItem> = fetchSelectedPracticeQuestionsWith(
        apiClient = api,
        localMap = localBanks,
        selected = selected,
        filterChapters = filterChapters,
        filterTypes = filterTypes,
        practicedOnly = practicedOnly,
        onProgress = { msg, frac ->
            updateExportProgressThrottled(msg, frac, force = frac >= 0.26f)
        }
    )

    // ── v6.0 AI 备考工坊交互动作 & 本地工作区持久化 ─────────────────────────────────

    private fun workspaceFile(): File = File(getApplication<Application>().filesDir, "zhijuan_workspace.json")

    private fun schedulePersistWorkspace() {
        persistJob?.cancel()
        persistJob = viewModelScope.launch {
            delay(300L)
            persistWorkspaceNow()
        }
    }

    private suspend fun persistWorkspaceNow() = withContext(Dispatchers.IO) {
        runCatching {
            val s = _state.value
            val localPractices = s.practices.filter { it.courseId == "__local_bank__" }
            val hasAi = s.aiQuestions.isNotEmpty() || s.aiNotes.isNotEmpty() || s.aiTopics.isNotEmpty()
            val file = workspaceFile()
            if (!hasAi && localPractices.isEmpty()) {
                if (file.exists()) file.delete()
                return@runCatching
            }
            val root = JSONObject()
            if (hasAi) {
                val gBytes = AiKnowledgeEngine.exportKnowledgeGraphJson(s.aiTitle, s.aiTopics, s.aiQuestions, s.aiNotes)
                root.put("aiGraph", JSONObject(String(gBytes, Charsets.UTF_8)))
            }
            root.put("aiQuizMode", s.aiQuizMode)
            root.put("aiQuizPicks", JSONObject().apply {
                s.aiQuizPicks.forEach { (k, v) -> put(k, JSONArray(v)) }
            })
            root.put("aiQuizSelfMarks", JSONObject().apply {
                s.aiQuizSelfMarks.forEach { (k, v) -> put(k, v) }
            })
            root.put("aiExplanations", JSONObject().apply {
                s.aiExplanations.forEach { (k, v) ->
                    if (!v.startsWith("✨ 老师正在")) put(k, v)
                }
            })
            val banksArr = JSONArray()
            localPractices.forEach { p ->
                val qs = localBanks[p.id] ?: emptyList()
                val qArr = JSONArray()
                qs.forEach { q ->
                    qArr.put(JSONObject().apply {
                        put("id", q.id)
                        put("question_type", q.questionType)
                        put("subject_html", q.subjectHtml)
                        put("answer", q.answer)
                        put("subject_name", q.subjectName)
                        put("chapter_name", q.chapterName)
                        put("analysis_html", q.analysisHtml)
                        put("is_choice", q.isChoice)
                        put("options", JSONArray().apply {
                            q.options.forEach { o -> put(JSONObject().put("is_true", o.isTrue).put("html", o.html)) }
                        })
                    })
                }
                banksArr.put(JSONObject().apply {
                    put("id", p.id)
                    put("lessonName", p.lessonName)
                    put("practiceName", p.practiceName)
                    put("teacherName", p.teacherName)
                    put("questions", qArr)
                })
            }
            root.put("localBanks", banksArr)
            val tmp = File(file.parentFile, "${file.name}.tmp")
            tmp.writeText(root.toString(), Charsets.UTF_8)
            if (!tmp.renameTo(file)) {
                tmp.copyTo(file, overwrite = true)
                tmp.delete()
            }
        }
    }

    private fun restoreWorkspaceFromDisk() {
        viewModelScope.launch(Dispatchers.IO) {
            runCatching {
                val file = workspaceFile()
                if (!file.isFile) return@runCatching
                val root = JSONObject(file.readText(Charsets.UTF_8))
                val restoredPractices = mutableListOf<PracticeItem>()
                val banksArr = root.optJSONArray("localBanks") ?: JSONArray()
                var minId = -1
                for (i in 0 until banksArr.length()) {
                    val bo = banksArr.optJSONObject(i) ?: continue
                    val bid = bo.optInt("id", nextLocalBankId.getAndDecrement())
                    if (bid <= minId) minId = bid - 1
                    val qArr = bo.optJSONArray("questions") ?: JSONArray()
                    val qList = (0 until qArr.length()).mapNotNull { qi ->
                        val qo = qArr.optJSONObject(qi) ?: return@mapNotNull null
                        val oArr = qo.optJSONArray("options") ?: JSONArray()
                        val opts = (0 until oArr.length()).mapNotNull { oi ->
                            val oo = oArr.optJSONObject(oi) ?: return@mapNotNull null
                            QuestionOption(isTrue = oo.optBoolean("is_true", false), html = oo.optString("html"))
                        }
                        QuestionItem(
                            id = qo.optString("id", "b_${bid}_$qi"),
                            questionType = qo.optString("question_type", "单选题"),
                            subjectHtml = qo.optString("subject_html"),
                            answer = qo.optString("answer"),
                            hasOptions = opts.isNotEmpty(),
                            options = opts,
                            subjectName = qo.optString("subject_name", "本地题库"),
                            chapterName = qo.optString("chapter_name", "未分类章节"),
                            analysisHtml = qo.optString("analysis_html"),
                            isChoice = qo.optBoolean("is_choice", false)
                        )
                    }
                    if (qList.isNotEmpty()) {
                        localBanks[bid] = qList
                        val lname = bo.optString("lessonName", "本地导入")
                        val pname = bo.optString("practiceName", "恢复题库")
                        val tname = bo.optString("teacherName", lname)
                        restoredPractices += PracticeItem(
                            id = bid,
                            courseId = "__local_bank__",
                            practiseId = bid.toString(),
                            teacherId = tname,
                            lessonName = lname,
                            practiceName = pname,
                            teacherName = tname,
                            finishTime = "",
                            questionCount = qList.size
                        )
                    }
                }
                nextLocalBankId.updateAndGet { cur -> minOf(cur, minId) }

                val aiObj = root.optJSONObject("aiGraph")
                val graph = aiObj?.let { AiKnowledgeEngine.parseKnowledgeGraphJson(it.toString()) }
                val picks = mutableMapOf<String, List<Int>>()
                root.optJSONObject("aiQuizPicks")?.let { po ->
                    po.keys().forEach { k ->
                        val arr = po.optJSONArray(k) ?: return@forEach
                        picks[k] = (0 until arr.length()).map { arr.optInt(it) }
                    }
                }
                val marks = mutableMapOf<String, Boolean>()
                root.optJSONObject("aiQuizSelfMarks")?.let { mo ->
                    mo.keys().forEach { k -> marks[k] = mo.optBoolean(k) }
                }
                val exps = mutableMapOf<String, String>()
                root.optJSONObject("aiExplanations")?.let { eo ->
                    eo.keys().forEach { k -> exps[k] = eo.optString(k) }
                }
                val prep = if (graph != null && (graph.questions.isNotEmpty() || graph.notes.isNotEmpty())) {
                    AiKnowledgeEngine.analyzePreprocess(graph.questions, graph.notes)
                } else PreprocessSummary()

                _state.update { s ->
                    s.copy(
                        practices = if (restoredPractices.isNotEmpty() && s.practices.isEmpty()) restoredPractices else s.practices,
                        selectedPracticeIds = if (restoredPractices.isNotEmpty() && s.practices.isEmpty()) restoredPractices.map { it.id }.toSet() else s.selectedPracticeIds,
                        aiTitle = graph?.title ?: s.aiTitle,
                        aiQuestions = graph?.questions ?: s.aiQuestions,
                        aiNotes = graph?.notes ?: s.aiNotes,
                        aiTopics = graph?.topics ?: s.aiTopics,
                        aiPreprocess = prep,
                        aiQuizMode = root.optBoolean("aiQuizMode", s.aiQuizMode),
                        aiQuizPicks = picks,
                        aiQuizSelfMarks = marks,
                        aiExplanations = exps
                    )
                }
            }
        }
    }

    private fun refreshAiPreprocess(qs: List<QuestionItem>, notes: List<MobileNoteItem>) {
        viewModelScope.launch {
            val rep = withContext(Dispatchers.Default) { AiKnowledgeEngine.analyzePreprocess(qs, notes) }
            _state.update { it.copy(aiQuestions = qs, aiNotes = notes, aiPreprocess = rep) }
            schedulePersistWorkspace()
        }
    }

    fun setAiTitle(v: String) {
        _state.update { it.copy(aiTitle = v) }
        schedulePersistWorkspace()
    }
    fun setAiScenario(sc: AiScenarioPreset) = _state.update { it.copy(aiScenario = sc) }
    fun setAiEngineMode(mode: Int) = _state.update { it.copy(aiEngineMode = mode) }
    fun setAiActiveTopic(idx: Int) = _state.update { it.copy(aiActiveTopicIdx = idx.coerceAtLeast(0)) }
    fun setAiQuizMode(quiz: Boolean) {
        _state.update { it.copy(aiQuizMode = quiz) }
        schedulePersistWorkspace()
    }
    fun setAiWrongOnly(wrongOnly: Boolean) = _state.update { it.copy(aiWrongOnly = wrongOnly) }
    fun setAiFusedLayout(lay: FusedLayoutMode) = _state.update { it.copy(aiFusedLayout = lay) }

    fun loadDemoSampleQuestions(openAiTab: Boolean = true) {
        aiWorkJob?.cancel()
        aiWorkJob = viewModelScope.launch {
            val demoQs = listOf(
                QuestionItem(
                    id = "demo_calc_01",
                    questionType = "单选题",
                    subjectHtml = "已知函数 f(x) 在 x = 0 处连续，且 lim_{x->0} f(x)/x = 2，则 f'(0) 的值为（ ）。",
                    answer = "C",
                    hasOptions = true,
                    options = listOf(
                        QuestionOption(false, "0"),
                        QuestionOption(false, "1"),
                        QuestionOption(true, "2"),
                        QuestionOption(false, "不存在")
                    ),
                    subjectName = "高等数学演示库",
                    chapterName = "第一章 极限与导数",
                    analysisHtml = "由连续性知 f(0) = 0，因此导数定义 lim [f(x)-f(0)]/x = 2。",
                    isChoice = true
                ),
                QuestionItem(
                    id = "demo_ds_02",
                    questionType = "单选题",
                    subjectHtml = "对包含 n 个顶点的连通无向图进行深度优先搜索（DFS），若采用邻接表存储，其时间复杂度为（ ）。",
                    answer = "B",
                    hasOptions = true,
                    options = listOf(
                        QuestionOption(false, "O(n^2)"),
                        QuestionOption(true, "O(n + e)"),
                        QuestionOption(false, "O(n log n)"),
                        QuestionOption(false, "O(e log n)")
                    ),
                    subjectName = "数据结构演示库",
                    chapterName = "图与遍历算法",
                    analysisHtml = "邻接表遍历每个顶点与每条边各访问常数次，总复杂度 O(|V|+|E|)。",
                    isChoice = true
                ),
                QuestionItem(
                    id = "demo_net_03",
                    questionType = "多选题",
                    subjectHtml = "以下关于 TCP 协议拥塞控制机制的描述，正确的有（ ）。",
                    answer = "ABD",
                    hasOptions = true,
                    options = listOf(
                        QuestionOption(true, "慢开始阶段拥塞窗口 cwnd 按指数规律增长"),
                        QuestionOption(true, "收到三个重复 ACK 时触发快重传与快恢复"),
                        QuestionOption(false, "TCP 流量控制和拥塞控制使用完全相同的窗口发送指令"),
                        QuestionOption(true, "拥塞避免阶段每个 RTT 使 cwnd 线性加 1")
                    ),
                    subjectName = "计算机网络演示库",
                    chapterName = "传输层拥塞控制",
                    analysisHtml = "流量控制针对接收方缓存（rwnd），拥塞控制针对全网链路负载（cwnd）。",
                    isChoice = true
                ),
                QuestionItem(
                    id = "demo_os_04",
                    questionType = "判断题",
                    subjectHtml = "在操作系统的页面置换算法中，LRU（最近最久未使用）算法属于堆栈式算法，不会出现 Belady 异常。",
                    answer = "正确",
                    hasOptions = true,
                    options = listOf(
                        QuestionOption(true, "正确"),
                        QuestionOption(false, "错误")
                    ),
                    subjectName = "操作系统演示库",
                    chapterName = "虚拟内存管理",
                    analysisHtml = "栈算法满足包含性质，分配更多物理块时缺页率单调不增。",
                    isChoice = true
                ),
                QuestionItem(
                    id = "demo_la_05",
                    questionType = "简答题",
                    subjectHtml = "简述线性代数中实对称矩阵的两个核心正交性质，并说明其几何意义。",
                    answer = "① 实对称矩阵的特征值全部为实数；② 属于不同特征值的特征向量彼此正交，且必可正交对角化。",
                    hasOptions = false,
                    options = emptyList(),
                    subjectName = "线性代数演示库",
                    chapterName = "特征值与二次型",
                    analysisHtml = "几何上对应正交变换将二次型旋转至主轴坐标系，消去交叉项。",
                    isChoice = false
                )
            )
            val demoNote = MobileNoteItem(
                id = "demo_note_01",
                title = "考前冲刺高频结论笔记",
                sourceType = "md",
                rawText = "# 考前核心要点汇总\n- 极限与导数：利用 f(0)=0 判定分段/比值极限处的导数定义。\n- 图遍历复杂度：邻接表为 O(n+e)，邻接矩阵为 O(n^2)。\n- TCP 拥塞控制：慢开始指数增长，快重传触发快恢复。",
                formulas = listOf("f'(0) = lim (f(x)-f(0))/x", "T_DFS = O(n + e)"),
                suggestedTopic = "考前核心要点"
            )
            val bankId = nextLocalBankId.getAndDecrement()
            localBanks[bankId] = demoQs
            val pract = PracticeItem(
                id = bankId,
                courseId = "__local_bank__",
                practiseId = "demo_5q",
                teacherId = "演示样题",
                lessonName = "演示样题",
                practiceName = "知卷 5 题融合演示库",
                teacherName = "演示样题",
                finishTime = "",
                questionCount = demoQs.size
            )
            val (rep, topics) = withContext(Dispatchers.Default) {
                AiKnowledgeEngine.analyzePreprocess(demoQs, listOf(demoNote)) to
                    AiKnowledgeEngine.offlineClassifyAndFuse(demoQs, listOf(demoNote))
            }
            _state.update { s ->
                val keptPractices = s.practices.filterNot { it.practiseId == "demo_5q" } + pract
                s.copy(
                    practices = keptPractices,
                    selectedPracticeIds = setOf(bankId),
                    wizardStep = if (!openAiTab) 2 else s.wizardStep,
                    activeTab = if (openAiTab) 1 else s.activeTab,
                    aiTitle = "知卷 5 题融合演示讲义",
                    aiQuestions = demoQs,
                    aiNotes = listOf(demoNote),
                    aiTopics = topics,
                    aiActiveTopicIdx = 0,
                    aiPreprocess = rep,
                    aiQuizMode = true,
                    aiWrongOnly = false,
                    aiQuizPicks = emptyMap(),
                    aiQuizMultiDraft = emptyMap(),
                    aiQuizSelfMarks = emptyMap(),
                    aiStatusMsg = "✓ 已载入 5 道演示样题与课堂笔记，可直接体验刷题或导出！"
                )
            }
            schedulePersistWorkspace()
            showAiToast("✓ 已载入 5 道演示样题，无需登录即可体验全部功能")
        }
    }

    fun syncWorkspaceToAiStudio() {
        val s = _state.value
        val selected = s.practices.filter { it.id in s.selectedPracticeIds }.ifEmpty { s.practices }
        if (selected.isEmpty()) {
            showAiToast("请先在「题库制版」连接或导入题库")
            return
        }
        aiWorkJob?.cancel()
        _state.update { it.copy(aiBusy = true, aiStatusMsg = "正在同步工作台题库到 AI 备考工坊…", activeTab = 1) }
        aiWorkJob = viewModelScope.launch {
            try {
                val qs = fetchSelectedPracticeQuestions(selected)
                val title = if (selected.size == 1) selected.first().practiceName else "综合题库 (${selected.size}份)"
                val rep = withContext(Dispatchers.Default) { AiKnowledgeEngine.analyzePreprocess(qs, _state.value.aiNotes) }
                val topics = withContext(Dispatchers.Default) { AiKnowledgeEngine.offlineClassifyAndFuse(qs, _state.value.aiNotes) }
                _state.update {
                    it.copy(
                        aiBusy = false,
                        aiTitle = title,
                        aiQuestions = qs,
                        aiTopics = topics,
                        aiActiveTopicIdx = 0,
                        aiPreprocess = rep,
                        aiStatusMsg = "✓ 已同步 ${qs.size} 道题并自动完成 ${topics.size} 个考点归类"
                    )
                }
                schedulePersistWorkspace()
            } catch (e: Exception) {
                _state.update { it.copy(aiBusy = false, aiStatusMsg = "✗ 同步失败：${e.message}") }
            }
        }
    }

    fun importAiMaterials(context: Context, uris: List<Uri>) {
        if (uris.isEmpty() || _state.value.aiBusy) return
        _state.update { it.copy(aiBusy = true, aiStatusMsg = "正在智能分流题库与课堂资料/板书…") }
        viewModelScope.launch {
            try {
                var curQs = _state.value.aiQuestions
                var curNotes = _state.value.aiNotes
                var curTitle = _state.value.aiTitle
                var restoredTopics: List<MobileKnowledgeTopic> = emptyList()
                withContext(Dispatchers.IO) {
                    for (uri in uris) {
                        val name = queryUriDisplayName(context, uri)
                        val bytes = context.contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: continue
                        val ext = name.substringAfterLast('.', "").lowercase()
                        if (ext in setOf("xlsx", "tsv", "csv")) {
                            val (t, importedQs) = FormatConverter.importFromBytes(name, bytes)
                            curQs = curQs + ensureUniqueQuestionIds(curQs, importedQs, ext)
                            if (t.isNotBlank()) curTitle = t
                        } else if (ext == "json") {
                            val txt = String(bytes, Charsets.UTF_8)
                            val graph = AiKnowledgeEngine.parseKnowledgeGraphJson(txt)
                            if (graph != null) {
                                // 无损恢复完整知识图谱（题目 + 板书笔记 + 考点大纲），避免循环外覆盖丢题丢图
                                curTitle = graph.title.ifBlank { curTitle }
                                if (graph.questions.isNotEmpty()) curQs = graph.questions
                                if (graph.notes.isNotEmpty()) curNotes = graph.notes
                                restoredTopics = graph.topics
                                continue
                            } else {
                                val (t, importedQs) = FormatConverter.importFromBytes(name, bytes)
                                curQs = curQs + ensureUniqueQuestionIds(curQs, importedQs, "json")
                                if (t.isNotBlank()) curTitle = t
                            }
                        } else {
                            // 尝试判断是否为纯题库文件，否则作为课堂讲义/PPT/PDF/板书图片导入
                            val maybeBank = if (ext in setOf("md", "txt", "docx")) {
                                runCatching { FormatConverter.importFromBytes(name, bytes) }.getOrNull()
                                    ?.takeIf { it.second.size >= 2 }
                            } else null
                            if (maybeBank != null) {
                                curQs = curQs + ensureUniqueQuestionIds(curQs, maybeBank.second, ext)
                                if (maybeBank.first.isNotBlank()) curTitle = maybeBank.first
                            } else {
                                val note = AiKnowledgeEngine.importNoteFromBytes(name, bytes) { pdfBytes ->
                                    exporter.extractPdfText(pdfBytes)
                                }
                                curNotes = curNotes + note
                            }
                        }
                    }
                }
                val rep = withContext(Dispatchers.Default) { AiKnowledgeEngine.analyzePreprocess(curQs, curNotes) }
                val fused = when {
                    restoredTopics.isNotEmpty() -> restoredTopics
                    curQs.isNotEmpty() -> withContext(Dispatchers.Default) { AiKnowledgeEngine.offlineClassifyAndFuse(curQs, curNotes) }
                    else -> _state.value.aiTopics
                }
                _state.update {
                    it.copy(
                        aiBusy = false,
                        aiTitle = curTitle,
                        aiQuestions = curQs,
                        aiNotes = curNotes,
                        aiTopics = fused,
                        aiActiveTopicIdx = 0,
                        aiPreprocess = rep,
                        aiStatusMsg = "✓ 导入完成：当前共 ${curQs.size} 题 · ${curNotes.size} 份课堂资料"
                    )
                }
                schedulePersistWorkspace()
            } catch (e: Exception) {
                _state.update { it.copy(aiBusy = false, aiStatusMsg = "✗ 资料导入失败：${e.message}") }
            }
        }
    }

    fun addManualAiNote(title: String, content: String) {
        if (content.isBlank()) return
        val cleaned = AiKnowledgeEngine.cleanNoteText(content)
        val (tp, fs, kps) = AiKnowledgeEngine.extractNoteStructure(cleaned, title.ifBlank { "随堂重点笔记" })
        val note = MobileNoteItem(
            id = "note_${System.nanoTime()}",
            title = title.ifBlank { tp },
            sourceType = "md",
            rawText = cleaned,
            formulas = fs,
            keyPoints = kps,
            suggestedTopic = tp
        )
        val nextNotes = _state.value.aiNotes + note
        refreshAiPreprocess(_state.value.aiQuestions, nextNotes)
        showAiToast("✓ 已添加文字笔记「${note.title}」")
    }

    fun removeAiNote(noteId: String) {
        val nextNotes = _state.value.aiNotes.filterNot { it.id == noteId }
        refreshAiPreprocess(_state.value.aiQuestions, nextNotes)
    }

    fun clearAiWorkspace() {
        aiWorkJob?.cancel()
        _state.update {
            it.copy(
                aiBusy = false,
                aiQuestions = emptyList(),
                aiNotes = emptyList(),
                aiTopics = emptyList(),
                aiActiveTopicIdx = 0,
                aiPreprocess = PreprocessSummary(),
                aiExplanations = emptyMap(),
                aiQuizPicks = emptyMap(),
                aiQuizMultiDraft = emptyMap(),
                aiQuizSelfMarks = emptyMap(),
                aiWrongOnly = false,
                aiStatusMsg = "已清空 AI 工作区"
            )
        }
        schedulePersistWorkspace()
    }

    fun analyzeSingleNoteWithAi(noteId: String) {
        val s = _state.value
        val note = s.aiNotes.firstOrNull { it.id == noteId } ?: return
        _state.update { it.copy(aiBusy = true, aiStatusMsg = "AI 正在识图/提炼「${note.title}」…") }
        viewModelScope.launch {
            try {
                val updated = withContext(Dispatchers.IO) {
                    AiKnowledgeEngine.analyzeNoteWithAi(note, s.aiConfig)
                }
                val nextNotes = _state.value.aiNotes.map { if (it.id == noteId) updated else it }
                val rep = AiKnowledgeEngine.analyzePreprocess(_state.value.aiQuestions, nextNotes)
                _state.update {
                    it.copy(
                        aiBusy = false,
                        aiNotes = nextNotes,
                        aiPreprocess = rep,
                        aiStatusMsg = "✓ 已完成「${updated.title}」提炼（${updated.formulas.size} 条公式）"
                    )
                }
            } catch (e: Exception) {
                _state.update { it.copy(aiBusy = false, aiStatusMsg = "✗ 识图需配置局域网或云端视觉模型：${e.message}") }
            }
        }
    }

    fun runOfflineAiFusion() {
        val s = _state.value
        if (s.aiQuestions.isEmpty()) {
            showAiToast("请先导入题库或从工作台同步练习")
            return
        }
        aiWorkJob?.cancel()
        aiWorkJob = viewModelScope.launch {
            val topics = withContext(Dispatchers.Default) {
                AiKnowledgeEngine.offlineClassifyAndFuse(s.aiQuestions, s.aiNotes)
            }
            _state.update {
                it.copy(
                    aiTopics = topics,
                    aiActiveTopicIdx = 0,
                    aiStatusMsg = "✓ 秒速完成 ${topics.size} 个考点与 ${s.aiNotes.size} 份资料融合"
                )
            }
            schedulePersistWorkspace()
        }
    }

    fun runRemoteAiFusion() {
        val s = _state.value
        if (s.aiQuestions.isEmpty()) {
            showAiToast("请先导入题库或从工作台同步练习")
            return
        }
        aiWorkJob?.cancel()
        _state.update { it.copy(aiBusy = true, aiStatusMsg = "正在连接 AI 引擎精编讲义…") }
        aiWorkJob = viewModelScope.launch {
            try {
                val topics = withContext(Dispatchers.IO) {
                    AiKnowledgeEngine.aiClassifyAndFuse(s.aiQuestions, s.aiNotes, s.aiConfig, s.aiScenario) { msg ->
                        _state.update { st -> st.copy(aiStatusMsg = msg) }
                    }
                }
                _state.update {
                    it.copy(
                        aiBusy = false,
                        aiTopics = topics,
                        aiActiveTopicIdx = 0,
                        aiStatusMsg = "✓ AI 已完成 ${topics.size} 个核心考点的精讲生成"
                    )
                }
                schedulePersistWorkspace()
            } catch (e: Exception) {
                _state.update { it.copy(aiBusy = false, aiStatusMsg = "✗ AI 连接失败：${e.message}") }
            }
        }
    }

    fun copyPromptForWebAssistant(context: Context): Boolean {
        val s = _state.value
        if (s.aiQuestions.isEmpty()) {
            showAiToast("请先导入题库后再复制提示词")
            return false
        }
        val prompt = AiKnowledgeEngine.buildWorkbenchPrompt(s.aiTitle, s.aiQuestions, s.aiNotes, s.aiScenario)
        val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("知卷AI备考提示词", prompt))
        showAiToast("✓ 已复制免打字提示词（${s.aiScenario.badge}），粘贴发送即可！")
        return true
    }

    fun applyExternalAiReply(rawText: String) {
        val s = _state.value
        if (s.aiQuestions.isEmpty()) {
            showAiToast("请先导入题库")
            return
        }
        aiWorkJob?.cancel()
        aiWorkJob = viewModelScope.launch {
            try {
                val topics = withContext(Dispatchers.Default) {
                    AiKnowledgeEngine.parseExternalAiReply(rawText, s.aiQuestions, s.aiNotes)
                }
                _state.update {
                    it.copy(
                        aiTopics = topics,
                        aiActiveTopicIdx = 0,
                        aiStatusMsg = "✓ 已解析回填 ${topics.size} 个考点（${s.aiQuestions.size} 题全部归位）"
                    )
                }
                schedulePersistWorkspace()
                showAiToast("✓ 已成功导入 AI 整理的 ${topics.size} 个考点！")
            } catch (e: Exception) {
                showAiToast("✗ ${e.message ?: "回复解析失败"}")
            }
        }
    }

    fun updateActiveTopic(name: String, importance: String, summaryMd: String, formulasText: String) {
        _state.update { s ->
            if (s.aiActiveTopicIdx !in s.aiTopics.indices) return@update s
            val fs = formulasText.lines().map { it.trim() }.filter { it.isNotEmpty() }
            val next = s.aiTopics.toMutableList()
            next[s.aiActiveTopicIdx] = next[s.aiActiveTopicIdx].copy(
                name = name.ifBlank { next[s.aiActiveTopicIdx].name },
                importance = importance,
                summaryMd = summaryMd,
                formulas = AiKnowledgeEngine.dedupeMathFormulas(fs, 10)
            )
            s.copy(aiTopics = next)
        }
        schedulePersistWorkspace()
    }

    fun addCustomAiTopic() {
        _state.update { s ->
            val newTp = MobileKnowledgeTopic(
                id = "tp_custom_${System.nanoTime()}",
                name = "自定义考点 ${s.aiTopics.size + 1}",
                importance = "重要掌握",
                summaryMd = "- **核心要点**：在此补充老师划重点内容。"
            )
            s.copy(aiTopics = s.aiTopics + newTp, aiActiveTopicIdx = s.aiTopics.size)
        }
        schedulePersistWorkspace()
    }

    fun explainQuestionWithTutor(qid: String, followUp: String = "") {
        val s = _state.value
        val q = s.aiQuestions.firstOrNull { it.id == qid } ?: return
        val tp = s.aiTopics.getOrNull(s.aiActiveTopicIdx)
        _state.update { it.copy(aiExplanations = it.aiExplanations + (qid to "✨ 老师正在为你梳理推导思路…")) }
        viewModelScope.launch {
            val text = withContext(Dispatchers.IO) {
                AiKnowledgeEngine.explainQuestion(
                    question = q,
                    topic = tp,
                    followUp = followUp,
                    config = s.aiConfig,
                    useRemoteAi = (s.aiEngineMode == 2)
                )
            }
            _state.update { it.copy(aiExplanations = it.aiExplanations + (qid to text)) }
            schedulePersistWorkspace()
        }
    }

    fun generateVariantsForActiveTopic() {
        val s = _state.value
        val tp = s.aiTopics.getOrNull(s.aiActiveTopicIdx) ?: return
        val targetTopicId = tp.id
        val qMap = s.aiQuestions.associateBy { it.id }
        val seeds = tp.questionIds.mapNotNull { qMap[it] }
        if (seeds.isEmpty()) {
            showAiToast("当前考点下暂无母题")
            return
        }
        aiWorkJob?.cancel()
        _state.update { it.copy(aiBusy = true, aiStatusMsg = "正在围绕「${tp.name}」命制并验算变式题…") }
        aiWorkJob = viewModelScope.launch {
            val variants = withContext(Dispatchers.IO) {
                AiKnowledgeEngine.generateTopicVariants(tp, seeds, s.aiConfig, useRemoteAi = (s.aiEngineMode == 2))
            }
            if (variants.isEmpty()) {
                _state.update { it.copy(aiBusy = false, aiStatusMsg = "未生成有效变式题") }
                return@launch
            }
            _state.update { st ->
                val nextQs = st.aiQuestions + variants
                val nextTopics = st.aiTopics.toMutableList()
                val idx = nextTopics.indexOfFirst { it.id == targetTopicId }
                if (idx !in nextTopics.indices) {
                    return@update st.copy(aiBusy = false, aiStatusMsg = "原目标考点已被移除，已取消追加变式题")
                }
                nextTopics[idx] = nextTopics[idx].copy(questionIds = nextTopics[idx].questionIds + variants.map { it.id })
                st.copy(
                    aiBusy = false,
                    aiQuestions = nextQs,
                    aiTopics = nextTopics,
                    aiStatusMsg = "✓ 已新增 ${variants.size} 道变式练习题"
                )
            }
            schedulePersistWorkspace()
            showAiToast("✓ 已为「${tp.name}」新增 ${variants.size} 道变式题！")
        }
    }

    // ── 原生交互刷题自测判分 ──
    fun pickQuizOption(qid: String, optIdx: Int, isMulti: Boolean) {
        _state.update { s ->
            if (!isMulti) {
                s.copy(aiQuizPicks = s.aiQuizPicks + (qid to listOf(optIdx)))
            } else {
                if (qid in s.aiQuizPicks) return@update s
                val cur = (s.aiQuizMultiDraft[qid] ?: emptyList()).toMutableSet()
                if (!cur.add(optIdx)) cur.remove(optIdx)
                s.copy(aiQuizMultiDraft = s.aiQuizMultiDraft + (qid to cur.sorted()))
            }
        }
        schedulePersistWorkspace()
    }

    fun confirmMultiQuiz(qid: String) {
        _state.update { s ->
            val draft = s.aiQuizMultiDraft[qid].orEmpty()
            if (draft.isEmpty()) s else s.copy(aiQuizPicks = s.aiQuizPicks + (qid to draft.sorted()))
        }
        schedulePersistWorkspace()
    }

    fun markOpenQuizQuestion(qid: String, correct: Boolean) {
        _state.update { it.copy(aiQuizSelfMarks = it.aiQuizSelfMarks + (qid to correct)) }
        schedulePersistWorkspace()
    }

    fun resetSingleQuestionQuiz(qid: String) {
        _state.update {
            it.copy(
                aiQuizPicks = it.aiQuizPicks - qid,
                aiQuizMultiDraft = it.aiQuizMultiDraft - qid,
                aiQuizSelfMarks = it.aiQuizSelfMarks - qid
            )
        }
        schedulePersistWorkspace()
    }

    fun resetQuizProgress() {
        _state.update {
            it.copy(
                aiQuizPicks = emptyMap(),
                aiQuizMultiDraft = emptyMap(),
                aiQuizSelfMarks = emptyMap(),
                aiWrongOnly = false
            )
        }
        schedulePersistWorkspace()
    }

    // ── AI 融合讲义多格式导出 (PDF / Word / 交互 HTML / Markdown / JSON) ──
    fun exportAiBundle(kind: String) {
        val s = _state.value
        if (s.aiTopics.isEmpty() || s.aiBusy || ExportTaskManager.state.value.active) {
            if (ExportTaskManager.state.value.active) {
                showAiToast("后台已有制版任务运行中，请稍候")
            } else {
                showAiToast("请先生成考点目录后再导出")
            }
            return
        }
        val aiTitle = s.aiTitle
        val aiTopics = s.aiTopics
        val aiQuestions = s.aiQuestions
        val aiNotes = s.aiNotes
        val variant = s.answerVariant
        val layout = s.aiFusedLayout
        val exporterRef = exporter

        ExportTaskManager.startAiBundleExport(
            context = getApplication(),
            title = aiTitle,
            initialText = "正在制版导出 AI 复习成品…"
        ) { pushProgress ->
            when (kind) {
                "pdf" -> {
                    val html = withContext(Dispatchers.Default) {
                        AiKnowledgeEngine.buildFusedTopicHtml(
                            aiTitle, aiTopics, aiQuestions, aiNotes, variant, layout
                        )
                    }
                    val entry = exporterRef.exportCustomHtmlToPdf(html, aiTitle, aiQuestions.size) { msg, frac ->
                        pushProgress(msg, frac)
                    }
                    entry.name
                }
                "docx" -> withContext(Dispatchers.Default) {
                    val bytes = AiKnowledgeEngine.exportFusedDocx(aiTitle, aiTopics, aiQuestions, variant)
                    exporterRef.saveRawExportBytes(
                        bytes, aiTitle, "融合讲义", "docx",
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        aiQuestions.size
                    ).name
                }
                "html" -> withContext(Dispatchers.Default) {
                    val bytes = AiKnowledgeEngine.exportInteractiveQuizHtml(aiTitle, aiTopics, aiQuestions)
                    exporterRef.saveRawExportBytes(bytes, aiTitle, "交互刷题讲义", "html", "text/html", aiQuestions.size).name
                }
                "md" -> withContext(Dispatchers.Default) {
                    val bytes = AiKnowledgeEngine.exportFusedMarkdown(aiTitle, aiTopics, aiQuestions, variant)
                    exporterRef.saveRawExportBytes(bytes, aiTitle, "融合讲义", "md", "text/markdown", aiQuestions.size).name
                }
                "xlsx" -> withContext(Dispatchers.Default) {
                    val bytes = AiKnowledgeEngine.exportFusedXlsx(aiTitle, aiTopics, aiQuestions, variant)
                    exporterRef.saveRawExportBytes(
                        bytes, aiTitle, "考点双表融合", "xlsx",
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        aiQuestions.size
                    ).name
                }
                "tsv" -> withContext(Dispatchers.Default) {
                    val bytes = AiKnowledgeEngine.exportFusedAnkiTsv(aiTitle, aiTopics, aiQuestions)
                    exporterRef.saveRawExportBytes(bytes, aiTitle, "Anki记忆卡", "tsv", "text/tab-separated-values", aiQuestions.size).name
                }
                else -> withContext(Dispatchers.Default) {
                    val bytes = AiKnowledgeEngine.exportKnowledgeGraphJson(aiTitle, aiTopics, aiQuestions, aiNotes)
                    exporterRef.saveRawExportBytes(bytes, aiTitle, "知识图谱", "json", "application/json", aiQuestions.size).name
                }
            }
        }
    }

    fun refreshSavedFiles() {
        viewModelScope.launch {
            val items = withContext(Dispatchers.IO) {
                exporter.listSavedExports().map { file ->
                    SavedFileUi(
                        file = file,
                        name = file.name,
                        ext = file.extension.uppercase().ifBlank { "FILE" },
                        sizeKb = file.length() / 1024L,
                        path = file.absolutePath
                    )
                }
            }
            _state.update { it.copy(savedFiles = items) }
        }
    }

    override fun onCleared() {
        MobileResourceReclaimer.unregisterIdleReleaser("main_vm")
        releaseOcrResources("")
        api.evictIdleConnections()
        exporter.evictIdleConnections()
        super.onCleared()
    }
}
