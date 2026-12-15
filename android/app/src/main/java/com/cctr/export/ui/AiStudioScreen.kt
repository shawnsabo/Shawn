package com.cctr.export.ui

import android.Manifest
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.cctr.export.core.AiKnowledgeEngine
import com.cctr.export.core.AiScenarioPreset
import com.cctr.export.core.FormatConverter
import com.cctr.export.core.FusedLayoutMode
import com.cctr.export.core.QuestionItem

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun AiStudioStage(vm: MainViewModel, state: MainUiState, isTablet: Boolean) {
    val context = LocalContext.current
    val materialPicker = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.OpenMultipleDocuments()
    ) { uris ->
        if (uris.isNotEmpty()) vm.importAiMaterials(context, uris)
    }

    var showManualNoteDialog by remember { mutableStateOf(false) }
    var manualNoteTitle by remember { mutableStateOf("") }
    var manualNoteBody by remember { mutableStateOf("") }
    var showPasteReplyBox by remember { mutableStateOf(false) }
    var pastedReplyText by remember { mutableStateOf("") }
    var editTopicMode by remember { mutableStateOf(false) }
    var revealedOpenQids by remember { mutableStateOf<Set<String>>(emptySet()) }
    var confirmClearWs by remember { mutableStateOf(false) }
    var confirmResetQuiz by remember { mutableStateOf(false) }
    var showApiKey by remember { mutableStateOf(false) }

    if (confirmClearWs) {
        AlertDialog(
            onDismissRequest = { confirmClearWs = false },
            title = { Text("清空 AI 工作区") },
            text = { Text("确定清除当前已载入的题库、课堂笔记和考点复习进度吗？") },
            confirmButton = {
                TextButton(onClick = {
                    confirmClearWs = false
                    revealedOpenQids = emptySet()
                    vm.clearAiWorkspace()
                }) { Text("确认清空", color = CctrColors.AccentSeal) }
            },
            dismissButton = { TextButton(onClick = { confirmClearWs = false }) { Text("取消") } }
        )
    }
    if (confirmResetQuiz) {
        AlertDialog(
            onDismissRequest = { confirmResetQuiz = false },
            title = { Text("重置自测进度") },
            text = { Text("确定清空当前全部作答与错题记录吗？") },
            confirmButton = {
                TextButton(onClick = {
                    confirmResetQuiz = false
                    revealedOpenQids = emptySet()
                    vm.resetQuizProgress()
                }) { Text("确认重置", color = CctrColors.AccentSeal) }
            },
            dismissButton = { TextButton(onClick = { confirmResetQuiz = false }) { Text("取消") } }
        )
    }

    BackHandler(enabled = showManualNoteDialog || showPasteReplyBox || editTopicMode) {
        when {
            showManualNoteDialog -> showManualNoteDialog = false
            showPasteReplyBox -> showPasteReplyBox = false
            editTopicMode -> editTopicMode = false
        }
    }
    var draftTopicName by remember { mutableStateOf("") }
    var draftTopicImp by remember { mutableStateOf("核心高频") }
    var draftTopicSummary by remember { mutableStateOf("") }
    var draftTopicFormulas by remember { mutableStateOf("") }
    var followUpDrafts by remember { mutableStateOf<Map<String, String>>(emptyMap()) }

    Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(
            modifier = Modifier
                .fillMaxHeight()
                .then(if (isTablet) Modifier.widthIn(max = 1040.dp) else Modifier)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(if (isTablet) 22.dp else 14.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp)
        ) {
            state.aiToast?.let { toast ->
                val isErrToast = toast.startsWith("✗") || toast.contains("失败") || toast.contains("异常")
                Surface(
                    color = if (isErrToast) CctrColors.AccentSealSoft else CctrColors.StatusOkSoft,
                    border = BorderStroke(1.dp, (if (isErrToast) CctrColors.AccentSeal else CctrColors.StatusOk).copy(alpha = 0.4f)),
                    shape = RoundedCornerShape(8.dp),
                    modifier = Modifier.fillMaxWidth().clickable { vm.clearAiToast() }
                ) {
                    Text(
                        text = toast,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Medium,
                        color = if (isErrToast) CctrColors.AccentSeal else CctrColors.StatusOk,
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 9.dp)
                    )
                }
            }

            // ── 1. 导入题库、课堂讲义与板书照片 ──
            AiSectionCard(title = "① 导入题库与课堂板书 / 笔记", badge = state.aiPreprocess.summaryLine) {
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    AiActionChip("同步工作台题库", primary = true) { vm.syncWorkspaceToAiStudio() }
                    AiActionChip("导入题库 / 讲义 / 板书图片") {
                        materialPicker.launch(arrayOf("*/*"))
                    }
                    AiActionChip("+ 粘贴文字笔记") { showManualNoteDialog = !showManualNoteDialog }
                    AiActionChip("✨ 体验 5 道演示样题") { vm.loadDemoSampleQuestions(openAiTab = true) }
                    if (state.aiQuestions.isNotEmpty() || state.aiNotes.isNotEmpty()) {
                        AiActionChip("清空") { confirmClearWs = true }
                    }
                }

                if (showManualNoteDialog) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .background(CctrColors.BgSheetSoft, RoundedCornerShape(8.dp))
                            .padding(12.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        OutlinedTextField(
                            value = manualNoteTitle,
                            onValueChange = { manualNoteTitle = it },
                            label = { Text("笔记标题（可选）", fontSize = 12.sp) },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )
                        OutlinedTextField(
                            value = manualNoteBody,
                            onValueChange = { manualNoteBody = it },
                            label = { Text("输入老师划重点、公式或课堂笔记…", fontSize = 12.sp) },
                            minLines = 3,
                            modifier = Modifier.fillMaxWidth()
                        )
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            AiActionChip("保存笔记", primary = true) {
                                vm.addManualAiNote(manualNoteTitle, manualNoteBody)
                                manualNoteTitle = ""
                                manualNoteBody = ""
                                showManualNoteDialog = false
                            }
                            AiActionChip("收起") { showManualNoteDialog = false }
                        }
                    }
                }

                if (state.aiPreprocess.keyPhrases.isNotEmpty()) {
                    Row(
                        modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        state.aiPreprocess.keyPhrases.forEach { kw ->
                            Surface(
                                color = CctrColors.StatusOkSoft,
                                shape = RoundedCornerShape(99.dp)
                            ) {
                                Text(
                                    text = "高频词 · $kw",
                                    fontSize = 10.5.sp,
                                    color = CctrColors.StatusOk,
                                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp)
                                )
                            }
                        }
                    }
                }

                if (state.aiNotes.isNotEmpty()) {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        state.aiNotes.forEach { n ->
                            Surface(
                                color = CctrColors.BgSheetSoft,
                                border = BorderStroke(1.dp, CctrColors.BorderHairline),
                                shape = RoundedCornerShape(6.dp),
                                modifier = Modifier.fillMaxWidth()
                            ) {
                                Row(
                                    modifier = Modifier.padding(10.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                                ) {
                                    Surface(color = CctrColors.BgSubtle, shape = RoundedCornerShape(4.dp)) {
                                        Text(
                                            text = n.sourceType.uppercase(),
                                            fontSize = 10.sp,
                                            fontFamily = FontFamily.Monospace,
                                            fontWeight = FontWeight.Bold,
                                            color = CctrColors.InkPrimary,
                                            modifier = Modifier.padding(horizontal = 6.dp, vertical = 3.dp)
                                        )
                                    }
                                    Column(modifier = Modifier.weight(1f)) {
                                        Text(n.title, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, color = CctrColors.InkPrimary, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                        val sub = n.ocrSummary.ifBlank { n.rawText }.replace("\n", " ").take(65)
                                        Text(
                                            text = if (n.formulas.isNotEmpty()) "✓ ${n.formulas.size} 条公式 · $sub" else sub.ifBlank { "图片板书（可点右侧 AI 识图）" },
                                            fontSize = 11.sp,
                                            color = if (n.ocrSummary.isNotBlank()) CctrColors.StatusOk else CctrColors.InkMuted,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis
                                        )
                                    }
                                    if (state.aiEngineMode == 2) {
                                        Text(
                                            text = "识图提炼",
                                            fontSize = 11.sp,
                                            color = CctrColors.StatusOk,
                                            modifier = Modifier.clickable { vm.analyzeSingleNoteWithAi(n.id) }.padding(4.dp)
                                        )
                                    }
                                    Text(
                                        text = "移除",
                                        fontSize = 11.sp,
                                        color = CctrColors.AccentSeal,
                                        modifier = Modifier.clickable { vm.removeAiNote(n.id) }.padding(4.dp)
                                    )
                                }
                            }
                        }
                    }
                }
            }

            // ── 2. 四大复习场景 + 三种 AI 驱动引擎 ──
            AiSectionCard(title = "② 选择复习风格与 AI 整理引擎", badge = state.aiScenario.badge) {
                Row(
                    modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    AiScenarioPreset.entries.forEach { sc ->
                        val active = state.aiScenario == sc
                        Surface(
                            color = if (active) CctrColors.InkPrimary else CctrColors.BgSheetSoft,
                            border = BorderStroke(1.dp, if (active) CctrColors.InkPrimary else CctrColors.BorderHairline),
                            shape = RoundedCornerShape(99.dp),
                            modifier = Modifier.clickable { vm.setAiScenario(sc) }
                        ) {
                            Text(
                                text = sc.badge,
                                fontSize = 12.sp,
                                fontWeight = if (active) FontWeight.SemiBold else FontWeight.Normal,
                                color = if (active) CctrColors.BgSurface else CctrColors.InkPrimary,
                                modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp)
                            )
                        }
                    }
                }

                val modes = listOf("⚡ 秒速归类", "🚀 豆包/千问", "🔑 云端/局域网")
                Row(
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState())
                ) {
                    modes.forEachIndexed { idx, label ->
                        val sel = state.aiEngineMode == idx
                        Surface(
                            color = if (sel) CctrColors.StatusOkSoft else CctrColors.BgSheetSoft,
                            border = BorderStroke(1.dp, if (sel) CctrColors.StatusOk else CctrColors.BorderHairline),
                            shape = RoundedCornerShape(7.dp),
                            modifier = Modifier.clickable { vm.setAiEngineMode(idx) }
                        ) {
                            Box(contentAlignment = Alignment.Center, modifier = Modifier.padding(vertical = 9.dp, horizontal = 12.dp)) {
                                Text(
                                    text = label,
                                    fontSize = 11.5.sp,
                                    fontWeight = if (sel) FontWeight.Bold else FontWeight.Medium,
                                    color = if (sel) CctrColors.StatusOk else CctrColors.InkSecondary,
                                    maxLines = 1
                                )
                            }
                        }
                    }
                }

                when (state.aiEngineMode) {
                    0 -> {
                        Text(
                            "无需联网、零等待：内置分节 TF-IDF 语义聚类与子句级公式去重，立即生成结构化考点树。",
                            fontSize = 12.sp,
                            color = CctrColors.InkSecondary
                        )
                        AiActionChip("立即秒速生成考点大纲", primary = true) { vm.runOfflineAiFusion() }
                    }
                    1 -> {
                        Text(
                            "无需自己打字描述：点下方任意平台，系统自动复制带防幻觉约束的专业提示词并跳转，粘贴发送后把回复导回即可！",
                            fontSize = 12.sp,
                            color = CctrColors.InkSecondary
                        )
                        FlowRow(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            AiKnowledgeEngine.WEB_ASSISTANTS.forEach { target ->
                                AiActionChip("复制并打开 ${target.label}", primary = target.key == "doubao") {
                                    if (vm.copyPromptForWebAssistant(context)) {
                                        runCatching {
                                            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(target.url)))
                                        }
                                    }
                                }
                            }
                            AiActionChip("仅复制提示词") { vm.copyPromptForWebAssistant(context) }
                            AiActionChip("📋 从剪贴板一键导回回复") {
                                val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                                val clipTxt = cm.primaryClip?.getItemAt(0)?.coerceToText(context)?.toString().orEmpty()
                                if (clipTxt.isNotBlank()) vm.applyExternalAiReply(clipTxt)
                                else showPasteReplyBox = true
                            }
                            AiActionChip("手动粘贴回复") { showPasteReplyBox = !showPasteReplyBox }
                        }
                        if (showPasteReplyBox) {
                            OutlinedTextField(
                                value = pastedReplyText,
                                onValueChange = { pastedReplyText = it },
                                label = { Text("在此粘贴豆包 / 千问 / Kimi 返回的整理内容…", fontSize = 12.sp) },
                                minLines = 4,
                                modifier = Modifier.fillMaxWidth()
                            )
                            AiActionChip("解析并生成考点卡片", primary = true) {
                                vm.applyExternalAiReply(pastedReplyText)
                                showPasteReplyBox = false
                            }
                        }
                    }
                    else -> {
                        Text(
                            "支持局域网直连电脑端「知卷内置 AI / Ollama」（免 Key）或填写硅基流动 / 百炼 / DeepSeek / 豆包 API：",
                            fontSize = 11.5.sp,
                            color = CctrColors.InkSecondary
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            AiKnowledgeEngine.PROVIDER_PRESETS.forEach { p ->
                                val active = state.aiConfig.presetKey == p.key
                                AiActionChip(p.label.substringBefore("（"), primary = active) {
                                    vm.updateAiConfig(
                                        state.aiConfig.copy(
                                            presetKey = p.key,
                                            baseUrl = p.baseUrl,
                                            modelName = p.defaultModel
                                        )
                                    )
                                }
                            }
                        }
                        OutlinedTextField(
                            value = state.aiConfig.baseUrl,
                            onValueChange = { vm.updateAiConfig(state.aiConfig.copy(baseUrl = it)) },
                            label = { Text("接口地址 Base URL（如 http://192.168.1.x:端口/v1）", fontSize = 11.5.sp) },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                            OutlinedTextField(
                                value = state.aiConfig.modelName,
                                onValueChange = { vm.updateAiConfig(state.aiConfig.copy(modelName = it)) },
                                label = { Text("模型名称", fontSize = 11.5.sp) },
                                singleLine = true,
                                modifier = Modifier.weight(1f)
                            )
                            OutlinedTextField(
                                value = state.aiConfig.apiKey,
                                onValueChange = { vm.updateAiConfig(state.aiConfig.copy(apiKey = it)) },
                                label = { Text("API Key（局域网留空）", fontSize = 11.5.sp) },
                                visualTransformation = if (showApiKey) VisualTransformation.None else PasswordVisualTransformation(),
                                trailingIcon = {
                                    Text(
                                        text = if (showApiKey) "隐藏" else "显示",
                                        fontSize = 11.sp,
                                        color = CctrColors.InkSecondary,
                                        modifier = Modifier.clickable { showApiKey = !showApiKey }.padding(horizontal = 6.dp)
                                    )
                                },
                                singleLine = true,
                                modifier = Modifier.weight(1f)
                            )
                        }
                        AiActionChip(
                            label = if (state.aiBusy) "AI 正在精编中…" else "✨ 启动 AI 考点深度融合",
                            primary = true
                        ) {
                            if (!state.aiBusy) vm.runRemoteAiFusion()
                        }
                    }
                }

                if (state.aiBusy) {
                    LinearProgressIndicator(modifier = Modifier.fillMaxWidth(), color = CctrColors.StatusOk)
                }
                if (state.aiStatusMsg.isNotBlank()) {
                    val isStatusErr = state.aiStatusMsg.startsWith("✗") || state.aiStatusMsg.contains("失败")
                    Text(
                        state.aiStatusMsg,
                        fontSize = 11.5.sp,
                        color = if (isStatusErr) CctrColors.AccentSeal else CctrColors.InkSecondary
                    )
                }
            }

            // ── 3. 考点树审阅、交互刷题自测、AI 讲题与多格式导出 ──
            if (state.aiTopics.isNotEmpty()) {
                val activeIdx = state.aiActiveTopicIdx.coerceIn(0, state.aiTopics.lastIndex)
                val activeTopic = state.aiTopics[activeIdx]
                val qMap = remember(state.aiQuestions) { state.aiQuestions.associateBy { it.id } }
                val topicQuestions = activeTopic.questionIds.mapNotNull { qMap[it] }

                // 统计交互自测得分
                val totalQs = state.aiQuestions.size
                var judgedCount = 0
                var correctCount = 0
                val wrongQids = HashSet<String>()
                state.aiQuestions.forEach { q ->
                    if (q.options.isNotEmpty()) {
                        val picked = state.aiQuizPicks[q.id]
                        if (picked != null) {
                            judgedCount++
                            val tr = q.options.mapIndexedNotNull { i, o -> if (o.isTrue) i else null }
                            if (picked == tr) correctCount++ else wrongQids += q.id
                        }
                    } else {
                        val mk = state.aiQuizSelfMarks[q.id]
                        if (mk != null) {
                            judgedCount++
                            if (mk) correctCount++ else wrongQids += q.id
                        }
                    }
                }
                val visibleQuestions = if (state.aiWrongOnly) topicQuestions.filter { it.id in wrongQids } else topicQuestions

                AiSectionCard(
                    title = "③ 考点精讲 · 原生刷题自测 · 私教答疑",
                    badge = if (state.aiQuizMode) "已判分 $judgedCount/$totalQs · 正确 $correctCount · 错题 ${wrongQids.size}" else "共 ${state.aiTopics.size} 考点 / $totalQs 题"
                ) {
                    FlowRow(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        AiActionChip("📖 背题精讲", primary = !state.aiQuizMode) { vm.setAiQuizMode(false) }
                        AiActionChip("✍️ 刷题自测", primary = state.aiQuizMode) { vm.setAiQuizMode(true) }
                        AiActionChip("只刷错题 (${wrongQids.size})", primary = state.aiWrongOnly) {
                            vm.setAiWrongOnly(!state.aiWrongOnly)
                        }
                        if (state.aiQuizMode && judgedCount > 0) {
                            AiActionChip("重置判分") { confirmResetQuiz = true }
                        }
                        AiActionChip("+ 新增考点") { vm.addCustomAiTopic() }
                    }

                    // 横向考点切换胶囊栏
                    Row(
                        modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        state.aiTopics.forEachIndexed { idx, tp ->
                            val sel = idx == activeIdx
                            Surface(
                                color = if (sel) CctrColors.InkPrimary else CctrColors.BgSheetSoft,
                                border = BorderStroke(1.dp, if (sel) CctrColors.InkPrimary else CctrColors.BorderHairline),
                                shape = RoundedCornerShape(8.dp),
                                modifier = Modifier.clickable {
                                    editTopicMode = false
                                    vm.setAiActiveTopic(idx)
                                }
                            ) {
                                Text(
                                    text = "${idx + 1}. ${tp.name} (${tp.questionIds.size})",
                                    fontSize = 12.sp,
                                    fontWeight = if (sel) FontWeight.Bold else FontWeight.Normal,
                                    color = if (sel) CctrColors.BgSurface else CctrColors.InkPrimary,
                                    modifier = Modifier.padding(horizontal = 11.dp, vertical = 7.dp)
                                )
                            }
                        }
                    }

                    // 当前考点精要与编辑区
                    Surface(
                        color = CctrColors.BgSheetSoft,
                        border = BorderStroke(1.dp, CctrColors.BorderHairline),
                        shape = RoundedCornerShape(8.dp),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Text(
                                    text = "${activeTopic.name} · ${activeTopic.importance}",
                                    fontSize = 14.sp,
                                    fontWeight = FontWeight.Bold,
                                    color = CctrColors.InkPrimary,
                                    modifier = Modifier.weight(1f)
                                )
                                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                    AiActionChip("🎲 出 2 道变式题") { vm.generateVariantsForActiveTopic() }
                                    AiActionChip(if (editTopicMode) "保存 ✓" else "✎ 编辑") {
                                        if (!editTopicMode) {
                                            draftTopicName = activeTopic.name
                                            draftTopicImp = activeTopic.importance
                                            draftTopicSummary = activeTopic.summaryMd
                                            draftTopicFormulas = activeTopic.formulas.joinToString("\n")
                                            editTopicMode = true
                                        } else {
                                            vm.updateActiveTopic(draftTopicName, draftTopicImp, draftTopicSummary, draftTopicFormulas)
                                            editTopicMode = false
                                        }
                                    }
                                }
                            }

                            if (editTopicMode) {
                                OutlinedTextField(
                                    value = draftTopicName,
                                    onValueChange = { draftTopicName = it },
                                    label = { Text("考点名称", fontSize = 11.5.sp) },
                                    singleLine = true,
                                    modifier = Modifier.fillMaxWidth()
                                )
                                OutlinedTextField(
                                    value = draftTopicSummary,
                                    onValueChange = { draftTopicSummary = it },
                                    label = { Text("考点精要（支持 Markdown）", fontSize = 11.5.sp) },
                                    minLines = 3,
                                    modifier = Modifier.fillMaxWidth()
                                )
                                OutlinedTextField(
                                    value = draftTopicFormulas,
                                    onValueChange = { draftTopicFormulas = it },
                                    label = { Text("核心公式（每行一条）", fontSize = 11.5.sp) },
                                    minLines = 2,
                                    modifier = Modifier.fillMaxWidth()
                                )
                            } else {
                                Text(
                                    text = AiKnowledgeEngine.prettifyMathText(activeTopic.summaryMd).replace("**", ""),
                                    fontSize = 12.5.sp,
                                    color = CctrColors.InkPrimary,
                                    lineHeight = 19.sp
                                )
                                if (activeTopic.formulas.isNotEmpty()) {
                                    Surface(
                                        color = CctrColors.StatusOkSoft,
                                        shape = RoundedCornerShape(6.dp),
                                        modifier = Modifier.fillMaxWidth()
                                    ) {
                                        Column(modifier = Modifier.padding(9.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                                            Text("核心公式与结论：", fontSize = 11.5.sp, fontWeight = FontWeight.Bold, color = CctrColors.StatusOk)
                                            activeTopic.formulas.forEach { f ->
                                                Text("• ${AiKnowledgeEngine.prettifyMathText(f)}", fontSize = 12.sp, fontFamily = FontFamily.Monospace, color = CctrColors.InkPrimary)
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    // 配套真题与原生交互判分 + AI 讲题
                    if (visibleQuestions.isEmpty()) {
                        Text(
                            text = if (state.aiWrongOnly) "本考点下暂无错题记录。" else "本考点下暂无题目。",
                            fontSize = 12.sp,
                            color = CctrColors.InkMuted
                        )
                    } else {
                        visibleQuestions.forEachIndexed { qIdx, q ->
                            TopicQuestionCard(
                                qIdx = qIdx,
                                q = q,
                                quizMode = state.aiQuizMode,
                                picked = state.aiQuizPicks[q.id],
                                multiDraft = state.aiQuizMultiDraft[q.id].orEmpty(),
                                selfMark = state.aiQuizSelfMarks[q.id],
                                revealedOpen = q.id in revealedOpenQids,
                                explanation = state.aiExplanations[q.id],
                                followUpDraft = followUpDrafts[q.id].orEmpty(),
                                onFollowUpDraftChange = { followUpDrafts = followUpDrafts + (q.id to it) },
                                onPickOpt = { oi, isMulti -> vm.pickQuizOption(q.id, oi, isMulti) },
                                onConfirmMulti = { vm.confirmMultiQuiz(q.id) },
                                onRevealOpen = { revealedOpenQids = revealedOpenQids + q.id },
                                onMarkOpen = { ok -> vm.markOpenQuizQuestion(q.id, ok) },
                                onRedo = {
                                    revealedOpenQids = revealedOpenQids - q.id
                                    vm.resetSingleQuestionQuiz(q.id)
                                },
                                onExplain = { fu -> vm.explainQuestionWithTutor(q.id, fu) }
                            )
                        }
                    }
                }

                // ── 4. 制版导出融合讲义与交互刷题包 ──
                AiSectionCard(title = "④ 导出融合讲义与交互刷题包", badge = "直存 Download/CCTRExport") {
                    OutlinedTextField(
                        value = state.aiTitle,
                        onValueChange = { vm.setAiTitle(it) },
                        label = { Text("讲义标题", fontSize = 12.sp) },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        FusedLayoutMode.entries.forEach { lay ->
                            AiActionChip(lay.label, primary = state.aiFusedLayout == lay) {
                                vm.setAiFusedLayout(lay)
                            }
                        }
                    }
                    var pendingAiKind by rememberSaveable { mutableStateOf<String?>(null) }
                    var askedAiNotifPerm by rememberSaveable { mutableStateOf(false) }
                    val aiNotifPermLauncher = rememberLauncherForActivityResult(
                        ActivityResultContracts.RequestPermission()
                    ) { _ ->
                        val k = pendingAiKind
                        pendingAiKind = null
                        if (k != null) vm.exportAiBundle(k)
                    }
                    val exportAiBundle: (String) -> Unit = { kind ->
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                            !askedAiNotifPerm &&
                            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                        ) {
                            askedAiNotifPerm = true
                            pendingAiKind = kind
                            aiNotifPermLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                        } else {
                            vm.exportAiBundle(kind)
                        }
                    }

                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        AiActionChip("📄 导出融合 A4 PDF", primary = true) { exportAiBundle("pdf") }
                        AiActionChip("📝 导出可编辑 Word (.docx)") { exportAiBundle("docx") }
                        AiActionChip("📊 导出双表 Excel (.xlsx)") { exportAiBundle("xlsx") }
                        AiActionChip("🗂 导出 Anki 记忆卡 (.tsv)") { exportAiBundle("tsv") }
                        AiActionChip("🌐 导出离线交互刷题网页 (.html)") { exportAiBundle("html") }
                        AiActionChip("📓 导出 Markdown (.md)") { exportAiBundle("md") }
                        AiActionChip("🧩 导出知识图谱 (.json)") { exportAiBundle("json") }
                    }
                }
            }
        }
    }
}

@Composable
private fun TopicQuestionCard(
    qIdx: Int,
    q: QuestionItem,
    quizMode: Boolean,
    picked: List<Int>?,
    multiDraft: List<Int>,
    selfMark: Boolean?,
    revealedOpen: Boolean,
    explanation: String?,
    followUpDraft: String,
    onFollowUpDraftChange: (String) -> Unit,
    onPickOpt: (Int, Boolean) -> Unit,
    onConfirmMulti: () -> Unit,
    onRevealOpen: () -> Unit,
    onMarkOpen: (Boolean) -> Unit,
    onRedo: () -> Unit,
    onExplain: (String) -> Unit
) {
    val isMulti = q.questionType.contains("多选") || q.questionType.contains("不定项") || q.options.count { it.isTrue } > 1
    val answered = (q.options.isNotEmpty() && picked != null) || (q.options.isEmpty() && selfMark != null)
    val showAns = !quizMode || picked != null || selfMark != null || (q.options.isEmpty() && revealedOpen)

    Surface(
        color = CctrColors.BgSurface,
        border = BorderStroke(1.dp, CctrColors.BorderHairline),
        shape = RoundedCornerShape(8.dp),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = "第 ${qIdx + 1} 题 · ${q.questionType}",
                    fontSize = 11.5.sp,
                    fontFamily = FontFamily.Monospace,
                    fontWeight = FontWeight.Bold,
                    color = CctrColors.StatusOk
                )
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    if (quizMode && answered) {
                        AiActionChip("↻ 重做") { onRedo() }
                    }
                    AiActionChip("✨ AI 讲透") { onExplain("") }
                }
            }

            Text(
                text = AiKnowledgeEngine.prettifyMathText(FormatConverter.htmlToPlainText(q.subjectHtml)),
                fontSize = 13.sp,
                color = CctrColors.InkPrimary,
                lineHeight = 19.sp
            )

            q.options.forEachIndexed { oIdx, opt ->
                val isSelectedDraft = oIdx in multiDraft
                val isPicked = picked?.contains(oIdx) == true
                val bg = when {
                    showAns && opt.isTrue -> CctrColors.StatusOkSoft
                    showAns && isPicked && !opt.isTrue -> CctrColors.AccentSealSoft
                    quizMode && !showAns && isSelectedDraft -> CctrColors.BgSubtle
                    else -> CctrColors.BgSheetSoft
                }
                val borderCol = when {
                    showAns && opt.isTrue -> CctrColors.StatusOk
                    showAns && isPicked && !opt.isTrue -> CctrColors.AccentSeal
                    quizMode && !showAns && isSelectedDraft -> CctrColors.InkPrimary
                    else -> CctrColors.BorderHairline
                }
                val markTag = when {
                    showAns && opt.isTrue -> " ✓"
                    showAns && isPicked && !opt.isTrue -> " ✗"
                    else -> ""
                }
                Surface(
                    color = bg,
                    border = BorderStroke(1.dp, borderCol),
                    shape = RoundedCornerShape(6.dp),
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable(enabled = quizMode && picked == null) { onPickOpt(oIdx, isMulti) }
                ) {
                    Text(
                        text = "${'A' + oIdx}. ${AiKnowledgeEngine.prettifyMathText(FormatConverter.htmlToPlainText(opt.html))}$markTag",
                        fontSize = 12.5.sp,
                        color = CctrColors.InkPrimary,
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 7.dp)
                    )
                }
            }

            if (quizMode && q.options.isNotEmpty() && isMulti && picked == null) {
                AiActionChip("确认多选答案", primary = true) { onConfirmMulti() }
            }
            if (quizMode && q.options.isEmpty() && selfMark == null) {
                if (!revealedOpen) {
                    AiActionChip("👁 查看参考答案", primary = true) { onRevealOpen() }
                } else {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        AiActionChip("✅ 我答对了", primary = true) { onMarkOpen(true) }
                        AiActionChip("❌ 记入错题本") { onMarkOpen(false) }
                    }
                }
            }

            if (showAns) {
                Text(
                    text = "答案：${AiKnowledgeEngine.prettifyMathText(FormatConverter.htmlToPlainText(q.answer))}",
                    fontSize = 12.sp,
                    fontWeight = FontWeight.Bold,
                    color = CctrColors.AccentSeal
                )
                if (q.analysisHtml.isNotBlank()) {
                    Text(
                        text = "解析：${AiKnowledgeEngine.prettifyMathText(FormatConverter.htmlToPlainText(q.analysisHtml))}",
                        fontSize = 11.5.sp,
                        color = CctrColors.InkSecondary
                    )
                }
            }

            if (explanation != null) {
                Surface(
                    color = CctrColors.BgSheetSoft,
                    border = BorderStroke(1.dp, CctrColors.StatusOk.copy(alpha = 0.35f)),
                    shape = RoundedCornerShape(7.dp),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(modifier = Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text("👩‍🏫 知卷私教精讲", fontSize = 11.5.sp, fontWeight = FontWeight.Bold, color = CctrColors.StatusOk)
                        Text(explanation.replace("**", ""), fontSize = 12.sp, color = CctrColors.InkPrimary, lineHeight = 18.sp)
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                            OutlinedTextField(
                                value = followUpDraft,
                                onValueChange = onFollowUpDraftChange,
                                placeholder = { Text("还有哪步不懂？继续追问…", fontSize = 11.5.sp) },
                                singleLine = true,
                                modifier = Modifier.weight(1f)
                            )
                            AiActionChip("追问", primary = true) {
                                if (followUpDraft.isNotBlank()) {
                                    val qTxt = followUpDraft
                                    onFollowUpDraftChange("")
                                    onExplain(qTxt)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun AiSectionCard(
    title: String,
    badge: String,
    content: @Composable () -> Unit
) {
    Surface(
        color = CctrColors.BgSurface,
        shape = RoundedCornerShape(9.dp),
        border = BorderStroke(1.dp, CctrColors.BorderHairline),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(title, fontSize = 14.5.sp, fontWeight = FontWeight.Bold, color = CctrColors.InkPrimary, modifier = Modifier.weight(1f))
                Spacer(Modifier.width(8.dp))
                Text(badge, fontSize = 10.5.sp, fontFamily = FontFamily.Monospace, color = CctrColors.StatusOk, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Box(modifier = Modifier.fillMaxWidth().height(1.dp).background(CctrColors.BorderHairline))
            content()
        }
    }
}

@Composable
private fun AiActionChip(
    label: String,
    primary: Boolean = false,
    onClick: () -> Unit
) {
    Surface(
        color = if (primary) CctrColors.InkPrimary else CctrColors.BgSheetSoft,
        border = BorderStroke(1.dp, if (primary) CctrColors.InkPrimary else CctrColors.LineStrong),
        shape = RoundedCornerShape(6.dp),
        modifier = Modifier.clickable(onClick = onClick)
    ) {
        Text(
            text = label,
            fontSize = 12.sp,
            fontWeight = FontWeight.SemiBold,
            color = if (primary) CctrColors.BgSurface else CctrColors.InkPrimary,
            modifier = Modifier.padding(horizontal = 11.dp, vertical = 7.dp)
        )
    }
}
