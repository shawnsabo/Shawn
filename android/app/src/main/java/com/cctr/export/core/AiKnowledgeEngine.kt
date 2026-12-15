package com.cctr.export.core

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import org.w3c.dom.Element
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.util.Base64
import java.util.concurrent.TimeUnit
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream
import javax.xml.parsers.DocumentBuilderFactory
import kotlin.math.ln
import kotlin.math.pow
import kotlin.math.sqrt

data class WebAssistantTarget(
    val key: String,
    val label: String,
    val url: String
)

data class AiProviderPresetItem(
    val key: String,
    val label: String,
    val baseUrl: String,
    val defaultModel: String
)

/**
 * 移动端（Android & HarmonyOS 兼容层）AI 考点精编、板书识图、私教讲题、变式出题与多格式出版引擎。
 * 与桌面端 v6.0 黄金基线保持 100% 算法同源：
 * - LaTeX 与数学符号规范化美化（≥、≤、↔、→、×、ω、π、下标）
 * - 子句级数学公式去重与跨章节板书条目分节隔离
 * - 3-Shingle 近似重题检测 + TF-IDF 语义聚类
 * - 千问 / 豆包 / Kimi / 元宝 免打字提示词组装与回复回填解析（100% 零漏题兜底）
 * - 局域网桌面内置 AI (llama-server / Ollama) 与 OpenAI 兼容多模态接口直连 + CoT 变式题代数验算守卫
 */
object AiKnowledgeEngine {

    val WEB_ASSISTANTS = listOf(
        WebAssistantTarget("doubao", "豆包 AI", "https://www.doubao.com/chat/"),
        WebAssistantTarget("qianwen", "通义千问", "https://tongyi.aliyun.com/qianwen/"),
        WebAssistantTarget("kimi", "Kimi 智能助手", "https://kimi.moonshot.cn/"),
        WebAssistantTarget("yuanbao", "腾讯元宝", "https://yuanbao.tencent.com/chat")
    )

    val PROVIDER_PRESETS = listOf(
        AiProviderPresetItem(
            "lan_zhijuan",
            "局域网直连电脑「知卷内置 AI / Ollama」（免 Key）",
            "http://192.168.1.100:11434/v1",
            "qwen3_1.7b"
        ),
        AiProviderPresetItem(
            "siliconflow",
            "硅基流动 SiliconFlow（支持免费 Qwen3）",
            "https://api.siliconflow.cn/v1",
            "Qwen/Qwen3-8B"
        ),
        AiProviderPresetItem(
            "dashscope",
            "阿里云百炼（通义千问 Qwen-Plus / VL）",
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "qwen-plus"
        ),
        AiProviderPresetItem(
            "deepseek",
            "DeepSeek 官方开放平台",
            "https://api.deepseek.com/v1",
            "deepseek-chat"
        ),
        AiProviderPresetItem(
            "volcengine",
            "字节火山方舟（豆包大模型）",
            "https://ark.cn-beijing.volces.com/api/v3",
            "doubao-1-5-pro-32k-250115"
        )
    )

    private val SUBSCRIPT_DIGITS = charArrayOf('₀', '₁', '₂', '₃', '₄', '₅', '₆', '₇', '₈', '₉')
    private val GENERIC_CHAPTERS = setOf("", "未分类章节", "未分类", "全部题目", "默认章节", "无章节", "其他")
    private val STOP_WORDS = setOf(
        "的", "了", "是", "在", "和", "与", "或", "及", "对", "中", "有", "为", "下", "上",
        "下列", "关于", "说法", "正确", "错误", "属于", "不是", "哪些", "哪项", "什么", "如果",
        "已知", "其中", "可以", "不能", "需要", "通过", "进行", "一个", "一种", "单选题", "多选题",
        "判断题", "填空题", "简答题", "计算题", "选择题", "问答题", "本题", "答案", "解析"
    )

    private val LATEX_REPLACEMENTS = listOf(
        "\\geq" to "≥", "\\ge" to "≥", "\\leq" to "≤", "\\le" to "≤",
        "\\neq" to "≠", "\\ne" to "≠", "\\approx" to "≈", "\\equiv" to "≡",
        "\\times" to "×", "\\cdot" to "·", "\\div" to "÷", "\\pm" to "±",
        "\\infty" to "∞", "\\leftrightarrow" to "↔", "\\Leftrightarrow" to "⇔",
        "\\rightarrow" to "→", "\\to" to "→", "\\Rightarrow" to "⇒",
        "\\alpha" to "α", "\\beta" to "β", "\\gamma" to "γ", "\\delta" to "δ",
        "\\theta" to "θ", "\\lambda" to "λ", "\\mu" to "μ", "\\pi" to "π",
        "\\sigma" to "σ", "\\tau" to "τ", "\\phi" to "φ", "\\omega" to "ω",
        "\\Omega" to "Ω", "\\Delta" to "Δ", "\\sum" to "∑", "\\int" to "∫"
    )

    private val SECTION_HEAD_RE = Regex("^(?:#{1,3}\\s+(.+)|((?:第[一二三四五六七八九十\\d]+[章节讲课部分]|专题[一二三四五六七八九十\\d]+)\\s*[:：·\\s]*.+))$")
    private val NUMBERED_POINT_RE = Regex("^\\d{1,2}[.、)]\\s*([^:：]{2,20})[:：]\\s*(.+)$")
    private val FORMULA_OPERATOR_RE = Regex("[=≈≥≤↔⇔∝→<>]")
    private val HTTP_CLIENT by lazy {
        OkHttpClient.Builder()
            .connectTimeout(20, TimeUnit.SECONDS)
            .readTimeout(95, TimeUnit.SECONDS)
            .writeTimeout(30, TimeUnit.SECONDS)
            .build()
    }

    fun evictIdleConnections() {
        runCatching { HTTP_CLIENT.connectionPool.evictAll() }
    }

    // ── 1. Math & LaTeX Normalization + Clause Deduplication ───────────────────

    fun prettifyMathText(raw: String): String {
        if (raw.isEmpty()) return ""
        var s = raw
            .replace(Regex("""\\\(\s*"""), "")
            .replace(Regex("""\s*\\\)"""), "")
            .replace(Regex("""\\\[\s*"""), "")
            .replace(Regex("""\s*\\\]"""), "")
            .replace(Regex("""\$\$([^$]+)\$\$"""), "$1")
            .replace(Regex("""\$([^$\n]{1,120})\$"""), "$1")
            .replace(Regex("""\\(?:text|mathrm|mathbf)\{([^{}]*)\}"""), "$1")
        repeat(2) {
            s = Regex("""\\frac\{([^{}]+)\}\{([^{}]+)\}""").replace(s) { m ->
                val num = m.groupValues[1].trim()
                val den = m.groupValues[2].trim()
                val ns = if (Regex("[+\\-\\s]").containsMatchIn(num)) "($num)" else num
                val singleTokenDen = Regex("^(?:[0-9]+|[A-Za-zα-ωΑ-Ω])$").matches(den)
                val ds = if (!singleTokenDen) "($den)" else den
                "$ns/$ds"
            }
        }
        s = Regex("""\\sqrt\{([^{}]+)\}""").replace(s, "√($1)")
        s = Regex("""\\lim_\{([^{}]+)\}""").replace(s, "lim($1)")
        for ((src, dst) in LATEX_REPLACEMENTS) {
            s = s.replace(src, dst)
        }
        s = s.replace("\\log", "log").replace("\\lg", "lg").replace("\\ln", "ln")
            .replace("\\sin", "sin").replace("\\cos", "cos").replace("\\tan", "tan")
        s = Regex("""_(?:\{([0-9]+)\}|([0-9]))(?![0-9])""").replace(s) { m ->
            val digits = m.groupValues[1].ifEmpty { m.groupValues[2] }
            digits.map { ch -> if (ch in '0'..'9') SUBSCRIPT_DIGITS[ch - '0'] else ch }.joinToString("")
        }
        s = Regex("""_\{([^{}]+)\}""").replace(s, "_$1")
        s = Regex("""\^\{([^{}]+)\}""").replace(s, "^($1)")
        s = s.replace("<->", "↔").replace(">=", "≥").replace("<=", "≤")
        s = Regex("""(?<![<=\-])->(?![>])""").replace(s, "→")
        return s
    }

    private fun formulaClauseKeys(formula: String): List<String> {
        val cfClean = prettifyMathText(formula).replace(Regex("""\[[^\]]*\]"""), "")
        val parts = cfClean.split(Regex("[;；,，]+")).map { it.trim() }.filter { it.isNotEmpty() }
        val keys = mutableListOf<String>()
        for (p in parts) {
            if (!FORMULA_OPERATOR_RE.containsMatchIn(p)) continue
            val k = p.lowercase()
                .replace('₀', '0').replace('₁', '1').replace('₂', '2')
                .replace(Regex("_(?:max|min)\\b"), "")
                .replace(Regex("(?:max|min)\\b"), "")
                .replace(Regex("[\\s()_·*]+"), "")
            if (k.length >= 3) keys.add(k)
        }
        if (keys.isEmpty()) {
            val fb = cfClean.lowercase().replace(Regex("[\\s()_·*]+"), "")
            if (fb.length >= 3) keys.add(fb)
        }
        return keys
    }

    fun dedupeMathFormulas(rawFormulas: List<String>, limit: Int = 8): List<String> {
        val out = mutableListOf<String>()
        val covered = LinkedHashSet<String>()
        val stripPrefixRe = Regex("""^(?:\d{1,2}[.、)]\s*)?[\u4e00-\u9fffA-Za-z\s]{1,12}[:：]\s*""")
        for (raw in rawFormulas) {
            var cf = prettifyMathText(raw.trim())
            cf = stripPrefixRe.replace(cf, "").trim()
            if (cf.length !in 3..90 || !FORMULA_OPERATOR_RE.containsMatchIn(cf)) continue
            val cjkCount = cf.count { it in '\u4e00'..'\u9fff' }
            if (cjkCount > 12) continue
            val ckeys = formulaClauseKeys(cf)
            if (ckeys.isEmpty()) continue
            val allCovered = ckeys.all { ck ->
                ck in covered || covered.any { ex ->
                    (ck.contains(ex) || ex.contains(ck)) && minOf(ck.length, ex.length) >= 5
                }
            }
            if (allCovered) continue
            out.add(cf)
            covered.addAll(ckeys)
            if (out.size >= limit) break
        }
        return out
    }

    // ── 2. Note Cleaning, Structure Extraction & Multimodal File Ingestion ─────

    fun cleanNoteText(rawText: String): String {
        if (rawText.isBlank()) return ""
        val lines = rawText.replace("\r\n", "\n").replace('\r', '\n').lines()
        val freq = HashMap<String, Int>()
        for (ln in lines) {
            val t = ln.trim()
            if (t.length in 4..45) freq[t] = (freq[t] ?: 0) + 1
        }
        val pageNoRe = Regex("""^(?:第\s*\d+\s*页(?:\s*[/共]\s*\d+\s*页?)?|Page\s*\d+(?:\s*of\s*\d+)?|\d+\s*/\s*\d+)$""", RegexOption.IGNORE_CASE)
        val filtered = lines.map { it.trimEnd() }.filterNot { ln ->
            val t = ln.trim()
            pageNoRe.matches(t) || ((freq[t] ?: 0) >= 3 && !t.startsWith("#") && !FORMULA_OPERATOR_RE.containsMatchIn(t))
        }
        val sb = StringBuilder()
        for (ln in filtered) {
            val t = ln.trim()
            if (t.isEmpty()) {
                if (!sb.endsWith("\n\n") && sb.isNotEmpty()) sb.append("\n\n")
                continue
            }
            if (sb.isNotEmpty() && !sb.endsWith("\n")) {
                val prev = sb.last()
                val cur = t.first()
                val isPrevCjk = prev in '\u4e00'..'\u9fff'
                val isCurCjk = cur in '\u4e00'..'\u9fff'
                val isListOrHead = t.startsWith("#") || t.startsWith("-") || t.startsWith("*") || Regex("""^\d+[.、)]""").containsMatchIn(t)
                if (isPrevCjk && isCurCjk && !isListOrHead) {
                    sb.append(t)
                } else {
                    sb.append('\n').append(t)
                }
            } else {
                sb.append(t)
            }
        }
        return sb.toString().trim()
    }

    fun extractNoteStructure(text: String, fallbackTitle: String = "课堂资料"): Triple<String, List<String>, List<String>> {
        val cleaned = cleanNoteText(text)
        var topic = fallbackTitle
        val formulas = mutableListOf<String>()
        val keyPoints = mutableListOf<String>()
        for (ln in cleaned.lines()) {
            val s = ln.trim()
            if (s.isEmpty()) continue
            if (s.startsWith("#")) {
                val h = s.trimStart('#').trim()
                if (h.isNotEmpty() && topic == fallbackTitle) topic = h.take(36)
                continue
            }
            if (FORMULA_OPERATOR_RE.containsMatchIn(s) && s.length in 4..95) {
                formulas.add(s.removePrefix("-").removePrefix("*").trim())
            }
            if (s.startsWith("-") || s.startsWith("*") || s.contains("重点") || s.contains("注意") || s.contains("易错") || s.contains("核心") || NUMBERED_POINT_RE.matches(s)) {
                keyPoints.add(prettifyMathText(s.removePrefix("-").removePrefix("*").trim()).take(140))
            }
        }
        return Triple(topic, dedupeMathFormulas(formulas, 8), keyPoints.distinct().take(8))
    }

    fun importNoteFromBytes(fileName: String, bytes: ByteArray, pdfTextExtractor: ((ByteArray) -> String)? = null): MobileNoteItem {
        val ext = fileName.substringAfterLast('.', "").lowercase()
        val baseTitle = fileName.substringBeforeLast('.').ifBlank { "课堂笔记" }
        val id = "note_${System.nanoTime()}"
        return when (ext) {
            "png", "jpg", "jpeg", "webp", "bmp" -> {
                val mime = if (ext == "png") "image/png" else "image/jpeg"
                val uri = "data:$mime;base64," + Base64.getEncoder().encodeToString(bytes)
                MobileNoteItem(id = id, title = baseTitle, sourceType = "image", imageDataUri = uri, suggestedTopic = baseTitle)
            }
            "docx" -> {
                val raw = extractXmlTextFromZip(bytes, prefix = "word/document.xml", tagLocal = "t")
                val cleaned = cleanNoteText(raw)
                val (tp, fs, kps) = extractNoteStructure(cleaned, baseTitle)
                MobileNoteItem(id = id, title = baseTitle, sourceType = "docx", rawText = cleaned, formulas = fs, keyPoints = kps, suggestedTopic = tp)
            }
            "pptx" -> {
                val raw = extractXmlTextFromZip(bytes, prefix = "ppt/slides/slide", tagLocal = "t")
                val cleaned = cleanNoteText(raw)
                val (tp, fs, kps) = extractNoteStructure(cleaned, baseTitle)
                MobileNoteItem(id = id, title = baseTitle, sourceType = "pptx", rawText = cleaned, formulas = fs, keyPoints = kps, suggestedTopic = tp)
            }
            "pdf" -> {
                val raw = pdfTextExtractor?.invoke(bytes).orEmpty()
                val cleaned = cleanNoteText(raw)
                val (tp, fs, kps) = extractNoteStructure(cleaned, baseTitle)
                MobileNoteItem(id = id, title = baseTitle, sourceType = "pdf", rawText = cleaned, formulas = fs, keyPoints = kps, suggestedTopic = tp)
            }
            else -> {
                val raw = String(bytes, Charsets.UTF_8)
                val cleaned = cleanNoteText(raw)
                val (tp, fs, kps) = extractNoteStructure(cleaned, baseTitle)
                MobileNoteItem(id = id, title = baseTitle, sourceType = ext.ifBlank { "md" }, rawText = cleaned, formulas = fs, keyPoints = kps, suggestedTopic = tp)
            }
        }
    }

        private fun safeReadZipXmlBounded(zis: ZipInputStream, totalUsed: IntArray): ByteArray {
            val baos = java.io.ByteArrayOutputStream()
            val buf = ByteArray(8192)
            var entryBytes = 0
            val maxEntry = 12 * 1024 * 1024
            val maxTotal = 28 * 1024 * 1024
            while (true) {
                val n = zis.read(buf)
                if (n <= 0) break
                entryBytes += n
                totalUsed[0] += n
                require(entryBytes <= maxEntry && totalUsed[0] <= maxTotal) {
                    "笔记文档体积超出安全上限"
                }
                baos.write(buf, 0, n)
            }
            return baos.toByteArray()
        }

        private fun extractXmlTextFromZip(zipBytes: ByteArray, prefix: String, tagLocal: String): String {
        val entries = sortedMapOf<String, ByteArray>()
        val totalUsed = intArrayOf(0)
        ZipInputStream(ByteArrayInputStream(zipBytes)).use { zis ->
            while (true) {
                val e = zis.nextEntry ?: break
                if (!e.isDirectory && e.name.startsWith(prefix) && e.name.endsWith(".xml")) {
                    entries[e.name] = safeReadZipXmlBounded(zis, totalUsed)
                }
            }
        }
        val dbf = DocumentBuilderFactory.newInstance().apply {
            isNamespaceAware = true
            runCatching { setFeature("http://apache.org/xml/features/disallow-doctype-decl", true) }
            runCatching { setFeature("http://xml.org/sax/features/external-general-entities", false) }
            runCatching { setFeature("http://xml.org/sax/features/external-parameter-entities", false) }
            runCatching { isXIncludeAware = false }
            runCatching { isExpandEntityReferences = false }
        }
        val lines = mutableListOf<String>()
        for ((name, xmlBytes) in entries) {
            runCatching {
                val doc = dbf.newDocumentBuilder().parse(ByteArrayInputStream(xmlBytes))
                if (prefix.startsWith("ppt/")) {
                    val slideIdx = Regex("""slide(\d+)""").find(name)?.groupValues?.get(1) ?: ""
                    val nodes = doc.getElementsByTagNameNS("*", tagLocal)
                    val sb = StringBuilder()
                    for (i in 0 until nodes.length) {
                        val v = nodes.item(i).textContent?.trim().orEmpty()
                        if (v.isNotEmpty()) sb.append(v).append(' ')
                    }
                    if (sb.isNotEmpty()) lines.add("[幻灯片 $slideIdx] ${sb.toString().trim()}")
                } else {
                    val paras = doc.getElementsByTagNameNS("*", "p")
                    for (pIdx in 0 until paras.length) {
                        val pEl = paras.item(pIdx) as? Element ?: continue
                        val runs = pEl.getElementsByTagNameNS("*", tagLocal)
                        val sb = StringBuilder()
                        for (rIdx in 0 until runs.length) {
                            sb.append(runs.item(rIdx).textContent.orEmpty())
                        }
                        val line = sb.toString().trim()
                        if (line.isNotEmpty()) lines.add(line)
                    }
                }
            }
        }
        return lines.joinToString("\n")
    }

    // ── 3. Tokenization, Near-Duplicate Detection & Section-Scoped TF-IDF ──────

    fun tokenizeZh(text: String): List<String> {
        val lower = text.lowercase()
        val tokens = mutableListOf<String>()
        for (m in Regex("[a-z0-9_+#]{2,}").findAll(lower)) {
            val w = m.value
            if (w !in STOP_WORDS) tokens.add(w)
        }
        for (m in Regex("[\\u4e00-\\u9fff]{2,}").findAll(lower)) {
            val seg = m.value
            if (seg.length <= 4) {
                if (seg !in STOP_WORDS) tokens.add(seg)
            } else {
                for (i in 0..seg.length - 2) {
                    val bi = seg.substring(i, i + 2)
                    if (bi !in STOP_WORDS) tokens.add(bi)
                }
                for (i in 0..seg.length - 3) {
                    val tri = seg.substring(i, i + 3)
                    if (tri !in STOP_WORDS) tokens.add(tri)
                }
            }
        }
        return tokens
    }

    fun analyzePreprocess(questions: List<QuestionItem>, notes: List<MobileNoteItem>): PreprocessSummary {
        // 3-Shingle + Token Jaccard 近似重题统计
        val shinglesList = questions.map { q ->
            val norm = FormatConverter.htmlToPlainText(q.subjectHtml)
                .replace(Regex("""^(?:第?\s*\d+\s*[题.、)）]|\[\s*[^]]+\s*])\s*"""), "")
                .replace(Regex("""[\s，。？！、；：""''（）(),.?]+"""), "")
                .lowercase()
            val sh = HashSet<String>()
            if (norm.length >= 3) {
                for (i in 0..norm.length - 3) sh.add(norm.substring(i, i + 3))
            } else if (norm.isNotEmpty()) sh.add(norm)
            sh to tokenizeZh(norm).toSet()
        }
        var nearDupCount = 0
        for (i in shinglesList.indices) {
            val (sA, tA) = shinglesList[i]
            if (sA.isEmpty()) continue
            for (j in 0 until i) {
                val (sB, tB) = shinglesList[j]
                if (sB.isEmpty()) continue
                val interS = sA.count { it in sB }.toDouble()
                val unionS = (sA.size + sB.size - interS).coerceAtLeast(1.0)
                val interT = tA.count { it in tB }.toDouble()
                val unionT = (tA.size + tB.size - interT).coerceAtLeast(1.0)
                if (interS / unionS >= 0.72 || (tA.size >= 4 && interT / unionT >= 0.76)) {
                    nearDupCount++
                    break
                }
            }
        }
        val phraseFreq = HashMap<String, Int>()
        for (q in questions) {
            for (tk in tokenizeZh(FormatConverter.htmlToPlainText(q.subjectHtml)).distinct()) {
                if (tk.length in 2..8) phraseFreq[tk] = (phraseFreq[tk] ?: 0) + 1
            }
        }
        for (n in notes) {
            for (tk in tokenizeZh(n.ocrSummary.ifBlank { n.rawText }).distinct()) {
                if (tk.length in 2..8) phraseFreq[tk] = (phraseFreq[tk] ?: 0) + 2
            }
        }
        val topPhrases = phraseFreq.entries
            .sortedByDescending { it.value }
            .map { it.key }
            .take(6)
        val totalFormulas = notes.flatMap { it.formulas }.size
        val imgNotes = notes.count { it.sourceType == "image" }
        val summary = buildString {
            append("已就绪：${questions.size} 题")
            if (nearDupCount > 0) append("（检测到 $nearDupCount 道近似重题）")
            if (notes.isNotEmpty()) append(" · ${notes.size} 份资料")
            if (imgNotes > 0) append("（含 $imgNotes 张板书）")
            if (totalFormulas > 0) append(" · 提炼 $totalFormulas 条公式")
        }
        return PreprocessSummary(
            questionCount = questions.size,
            nearDuplicateCount = nearDupCount,
            noteCount = notes.size,
            imageNoteCount = imgNotes,
            formulaCount = totalFormulas,
            keyPhrases = topPhrases,
            summaryLine = summary
        )
    }

    private data class NoteSection(
        val noteId: String,
        val noteTitle: String,
        val heading: String,
        val body: String,
        val formulas: List<String>,
        val keyPoints: List<String>
    )

    private fun splitNoteSections(note: MobileNoteItem): List<NoteSection> {
        val txt = note.rawText.ifBlank { note.ocrSummary }.trim()
        if (txt.isEmpty()) {
            return listOf(
                NoteSection(
                    noteId = note.id,
                    noteTitle = note.title,
                    heading = note.suggestedTopic.ifBlank { note.title },
                    body = "",
                    formulas = dedupeMathFormulas(note.formulas, 8),
                    keyPoints = note.keyPoints.take(8)
                )
            )
        }
        var rawSecs = mutableListOf<Pair<String, List<String>>>()
        var curHead = note.suggestedTopic.ifBlank { note.title }
        var curLines = mutableListOf<String>()
        for (ln in txt.lines()) {
            val s = ln.trim()
            val m = if (s.isNotEmpty()) SECTION_HEAD_RE.matchEntire(s) else null
            if (m != null) {
                if (curLines.any { it.isNotBlank() }) rawSecs.add(curHead to curLines)
                curHead = (m.groupValues[1].ifBlank { m.groupValues[2] }.ifBlank { s }).trim().take(42)
                curLines = mutableListOf()
            } else {
                curLines.add(ln)
            }
        }
        if (curLines.any { it.isNotBlank() }) rawSecs.add(curHead to curLines)

        if (rawSecs.size <= 1) {
            val numbered = mutableListOf<Pair<String, List<String>>>()
            for (ln in txt.lines()) {
                val s = ln.trim()
                val mp = NUMBERED_POINT_RE.matchEntire(s)
                if (mp != null) numbered.add(mp.groupValues[1].trim() to listOf(s))
            }
            if (numbered.size >= 2) rawSecs = numbered
        }

        if (rawSecs.size <= 1) {
            val (_, fs, kps) = extractNoteStructure(txt, curHead)
            return listOf(
                NoteSection(
                    noteId = note.id,
                    noteTitle = note.title,
                    heading = curHead,
                    body = note.ocrSummary.ifBlank { txt }.take(800),
                    formulas = dedupeMathFormulas(note.formulas + fs, 8),
                    keyPoints = (note.keyPoints + kps).distinct().take(8)
                )
            )
        }
        return rawSecs.mapNotNull { (head, lns) ->
            val bodyStr = lns.joinToString("\n").trim()
            if (bodyStr.isEmpty()) null else {
                val (_, fs, kps) = extractNoteStructure("# $head\n$bodyStr", head)
                NoteSection(
                    noteId = note.id,
                    noteTitle = note.title,
                    heading = head,
                    body = bodyStr.take(800),
                    formulas = fs,
                    keyPoints = kps
                )
            }
        }
    }

    data class RestoredKnowledgeGraph(
        val title: String,
        val questions: List<QuestionItem>,
        val notes: List<MobileNoteItem>,
        val topics: List<MobileKnowledgeTopic>
    )

    class TfidfIndex(candidates: List<Triple<String, String, String>>) {
        private val cids = mutableListOf<String>()
        private val postings = HashMap<String, MutableList<Pair<Int, Double>>>()
        private val idf = HashMap<String, Double>()
        private val defaultIdf: Double

        init {
            val rawVecs = ArrayList<HashMap<String, Double>>(candidates.size)
            val df = HashMap<String, Int>()
            for ((cid, titleBoost, body) in candidates) {
                val vec = HashMap<String, Double>()
                for (t in tokenizeZh(body)) vec[t] = (vec[t] ?: 0.0) + 1.0
                if (titleBoost.isNotEmpty()) {
                    for (t in tokenizeZh(titleBoost)) vec[t] = (vec[t] ?: 0.0) + 2.2
                }
                cids.add(cid)
                rawVecs.add(vec)
                for (t in vec.keys) df[t] = (df[t] ?: 0) + 1
            }
            val nDocs = rawVecs.size.coerceAtLeast(1)
            defaultIdf = ln((nDocs + 1.0) / 1.0) + 1.0
            for ((tok, cnt) in df) {
                idf[tok] = ln((nDocs + 1.0) / (cnt + 0.5)) + 1.0
            }
            for (docIdx in rawVecs.indices) {
                val vec = rawVecs[docIdx]
                if (vec.isEmpty()) continue
                var sq = 0.0
                val weighted = HashMap<String, Double>(vec.size)
                for ((tok, tfVal) in vec) {
                    val w = (1.0 + ln(tfVal)) * (idf[tok] ?: defaultIdf)
                    weighted[tok] = w
                    sq += w * w
                }
                val norm = sqrt(sq).coerceAtLeast(1e-9)
                for ((tok, w) in weighted) {
                    postings.getOrPut(tok) { mutableListOf() }.add(docIdx to (w / norm))
                }
            }
        }

        fun scoreAll(query: String): Map<String, Double> {
            if (cids.isEmpty()) return emptyMap()
            val qTokens = tokenizeZh(query)
            if (qTokens.isEmpty()) return emptyMap()
            val qTf = HashMap<String, Double>()
            for (t in qTokens) qTf[t] = (qTf[t] ?: 0.0) + 1.0
            var qSq = 0.0
            val qW = HashMap<String, Double>(qTf.size)
            for ((t, c) in qTf) {
                val w = (1.0 + ln(c)) * (idf[t] ?: defaultIdf)
                qW[t] = w
                qSq += w * w
            }
            val qNorm = sqrt(qSq).coerceAtLeast(1e-9)
            val dots = HashMap<Int, Double>()
            for ((t, qw) in qW) {
                val plist = postings[t] ?: continue
                val qn = qw / qNorm
                for ((docIdx, dn) in plist) {
                    dots[docIdx] = (dots[docIdx] ?: 0.0) + qn * dn
                }
            }
            val res = HashMap<String, Double>(dots.size)
            for ((idx, sim) in dots) res[cids[idx]] = sim
            return res
        }

        fun bestMatch(query: String): Pair<String?, Double> {
            val scores = scoreAll(query)
            if (scores.isEmpty()) return (cids.firstOrNull() to 0.0)
            var bestId: String? = null
            var bestSim = -1.0
            for ((cid, sim) in scores) {
                if (sim > bestSim) {
                    bestSim = sim
                    bestId = cid
                }
            }
            return bestId to bestSim.coerceAtLeast(0.0)
        }
    }

    fun tfidfMatchBest(query: String, candidates: List<Triple<String, String, String>>): Pair<String?, Double> {
        if (candidates.isEmpty()) return null to 0.0
        return TfidfIndex(candidates).bestMatch(query)
    }

    private fun extractKeyphrases(texts: List<String>, topK: Int = 18): List<String> {
        val funcSplitRe = Regex("(?:关于|下列|说法|正确|错误|满足|违背|决定|消除|引入|导致|混淆|结合|可知|属于|不是|具有|采用|通过|实现|进行|分析)|[的了在是和与及或把被将对为于中上下第个种类题选有而其之这那每各都也仅只就并但若则等以从到由按使让给向]+")
        val suffixRe = Regex("(?:定理|变换|公式|协议|算法|方程|矩阵|函数|模型|分析|频率|频谱|原理|控制|容量|机制|效应|曲线|电路|响应|信号|滤波|滤波器|极点|调制)$")
        val pureCjkRe = Regex("^[\\u4e00-\\u9fff]+$")
        val tf = HashMap<String, Int>()
        val df = HashMap<String, Int>()
        val naturalSet = HashSet<String>()

        for (raw in texts) {
            if (raw.isBlank()) continue
            val docTerms = HashSet<String>()
            for (m in Regex("[A-Za-z][A-Za-z0-9_+-]{1,18}").findAll(raw)) {
                val t = m.value
                if (t.lowercase() !in STOP_WORDS) {
                    tf[t] = (tf[t] ?: 0) + 1
                    docTerms.add(t)
                    naturalSet.add(t)
                }
            }
            for (cm in Regex("[\\u4e00-\\u9fff]{2,}").findAll(raw)) {
                for (segRaw in cm.value.split(funcSplitRe)) {
                    val seg = segRaw.trim()
                    if (seg.length < 2) continue
                    if (seg.length <= 7) {
                        if (seg !in STOP_WORDS) {
                            tf[seg] = (tf[seg] ?: 0) + 1
                            docTerms.add(seg)
                            naturalSet.add(seg)
                        }
                    } else {
                        for (sub in listOf(seg.take(4), seg.takeLast(4))) {
                            if (sub.length >= 2 && sub !in STOP_WORDS) {
                                tf[sub] = (tf[sub] ?: 0) + 1
                                docTerms.add(sub)
                            }
                        }
                    }
                }
            }
            for (t in docTerms) df[t] = (df[t] ?: 0) + 1
        }
        val scored = tf.entries.map { (term, cnt) ->
            val dCnt = df[term] ?: 0
            val isCjk = pureCjkRe.matches(term)
            val natBonus = if (term in naturalSet) 1.45 else 1.0
            val lenBonus = if (isCjk && term.length in 3..6) 1.25 else 1.0
            val sfxBonus = if (isCjk && suffixRe.containsMatchIn(term)) 1.35 else 1.0
            (cnt * (1.0 + 0.35 * dCnt) * natBonus * lenBonus * sfxBonus) to term
        }.sortedWith(compareByDescending<Pair<Double, String>> { it.first }.thenByDescending { it.second.length })

        val selected = mutableListOf<String>()
        for ((_, cand) in scored) {
            val cl = cand.lowercase()
            if (selected.any { s -> cl == s.lowercase() || cl in s.lowercase() || s.lowercase() in cl }) continue
            selected.add(cand)
            if (selected.size >= topK) break
        }
        return selected
    }

    private fun clusterUncategorizedQuestions(uncat: List<QuestionItem>): Map<String, List<QuestionItem>> {
        if (uncat.size <= 1) return mapOf("核心综合考点" to uncat)
        val stemPairs = uncat.map { q ->
            q to "${FormatConverter.htmlToPlainText(q.subjectHtml)} ${FormatConverter.htmlToPlainText(q.answer).take(60)}"
        }
        val stemTexts = stemPairs.map { it.second }
        val candidates = extractKeyphrases(stemTexts, topK = 24)
        val minHits = if (uncat.size < 6) 1 else 2
        val maxHits = if (uncat.size < 6) uncat.size else maxOf(3, (uncat.size * 0.55).toInt())
        val maxAnchors = if (uncat.size < 6) 3 else 7
        val anchors = candidates.filter { term ->
            val tl = term.lowercase()
            val hits = stemTexts.count { tl in it.lowercase() }
            hits in minHits..maxHits
        }.take(maxAnchors)
        if (anchors.size < 2) {
            val label = anchors.firstOrNull()?.let { "专题：$it" } ?: "核心综合考点"
            return mapOf(label to uncat)
        }
        val anchorIdx = TfidfIndex(anchors.map { Triple("专题：$it", it, it) })
        val buckets = LinkedHashMap<String, MutableList<QuestionItem>>()
        for ((q, st) in stemPairs) {
            val (bestCid, sim) = anchorIdx.bestMatch(st)
            val key = if (bestCid != null && sim >= 0.08) bestCid else "核心综合考点"
            buckets.getOrPut(key) { mutableListOf() }.add(q)
        }
        return buckets
    }

    fun offlineClassifyAndFuse(
        questions: List<QuestionItem>,
        notes: List<MobileNoteItem>
    ): List<MobileKnowledgeTopic> {
        val qPlain = questions.associate { q ->
            q.id to Triple(
                FormatConverter.htmlToPlainText(q.subjectHtml),
                FormatConverter.htmlToPlainText(q.answer),
                FormatConverter.htmlToPlainText(q.analysisHtml)
            )
        }
        val allSections = notes.flatMap { splitNoteSections(it) }
        val secCandidates = allSections.mapIndexed { idx, s ->
            Triple("sec_$idx", "${s.heading} ${s.formulas.joinToString(" ")}", "${s.body} ${s.keyPoints.joinToString(" ")}")
        }
        val secIndex = TfidfIndex(secCandidates)
        val groups = LinkedHashMap<String, MutableList<QuestionItem>>()
        val pendingUncat = mutableListOf<QuestionItem>()
        for (q in questions) {
            val ch = q.chapterName.trim()
            if (ch !in GENERIC_CHAPTERS) {
                groups.getOrPut(ch) { mutableListOf() }.add(q)
            } else {
                pendingUncat.add(q)
            }
        }

        val stillUncat = mutableListOf<QuestionItem>()
        if (pendingUncat.isNotEmpty() && groups.isNotEmpty()) {
            val chapIdx = TfidfIndex(
                groups.map { (cname, gqs) ->
                    val blob = gqs.take(10).joinToString(" ") { gq ->
                        val p = qPlain[gq.id]
                        "${(p?.first ?: "").take(150)} ${(p?.second ?: "").take(60)}"
                    }
                    Triple(cname, cname, blob)
                }
            )
            for (q in pendingUncat) {
                val p = qPlain[q.id]
                val qTxt = "${p?.first ?: ""} ${p?.second ?: ""} ${p?.third ?: ""}"
                val (bestChap, sim) = chapIdx.bestMatch(qTxt)
                if (bestChap != null && sim >= 0.03) {
                    groups.getOrPut(bestChap) { mutableListOf() }.add(q)
                } else {
                    stillUncat.add(q)
                }
            }
        } else {
            stillUncat.addAll(pendingUncat)
        }

        val trulyUncat = mutableListOf<QuestionItem>()
        if (stillUncat.isNotEmpty() && secCandidates.isNotEmpty()) {
            for (q in stillUncat) {
                val p = qPlain[q.id]
                val qTxt = "${p?.first ?: ""} ${p?.second ?: ""} ${p?.third ?: ""}"
                val (bestSid, sim) = secIndex.bestMatch(qTxt)
                if (bestSid != null && sim >= 0.08) {
                    val sec = allSections[bestSid.removePrefix("sec_").toInt()]
                    groups.getOrPut(sec.heading.ifBlank { sec.noteTitle }) { mutableListOf() }.add(q)
                } else {
                    trulyUncat.add(q)
                }
            }
        } else {
            trulyUncat.addAll(stillUncat)
        }
        if (trulyUncat.isNotEmpty()) {
            for ((cname, sub) in clusterUncategorizedQuestions(trulyUncat)) {
                groups.getOrPut(cname) { mutableListOf() }.addAll(sub)
            }
        }

        val highThresh = if (questions.size <= 20) maxOf(4, (questions.size + 2) / 3) else maxOf(8, questions.size / 4)
        val topics = groups.entries.mapIndexed { idx, (tname, qList) ->
            val tQuery = "$tname " + qList.take(12).joinToString(" ") { gq ->
                val p = qPlain[gq.id]
                "${(p?.first ?: "").take(120)} ${(p?.second ?: "").take(40)}"
            }
            val secScores = if (allSections.isNotEmpty()) secIndex.scoreAll(tQuery) else emptyMap()
            val matchedSecs = allSections.filterIndexed { sIdx, sec ->
                (sec.heading.length >= 3 && (sec.heading in tname || tname in sec.heading)) ||
                    (secScores["sec_$sIdx"] ?: 0.0) >= 0.11
            }
            val summaryLines = mutableListOf("本考点共汇集 **${qList.size}** 道配套真题。")
            val formulas = mutableListOf<String>()
            val matchedNoteIds = mutableListOf<String>()
            for (sec in matchedSecs) {
                if (sec.noteId !in matchedNoteIds) matchedNoteIds.add(sec.noteId)
                val snippet = sec.body.ifBlank { sec.keyPoints.take(6).joinToString("\n") { "- $it" } }.trim().take(520)
                if (snippet.isNotEmpty()) {
                    summaryLines.add("**课堂讲义《${sec.heading}》精要：**\n${prettifyMathText(snippet)}")
                }
                formulas.addAll(sec.formulas)
            }
            for (n in notes) {
                if (n.sourceType == "image" && n.imageDataUri.isNotEmpty() && n.id !in matchedNoteIds) {
                    if (listOf("黑板", "板书", "重点", "总览", "公式").any { it in n.title } || tname in n.title) {
                        matchedNoteIds.add(n.id)
                    }
                }
            }
            val imp = when {
                qList.size >= highThresh -> "核心高频"
                qList.size >= 3 -> "重要掌握"
                else -> "基础了解"
            }
            MobileKnowledgeTopic(
                id = "tp_${idx + 1}",
                name = tname,
                importance = imp,
                summaryMd = summaryLines.joinToString("\n\n"),
                formulas = dedupeMathFormulas(formulas, 8),
                noteIds = matchedNoteIds,
                questionIds = qList.map { it.id }
            )
        }.toMutableList()

        // 跨章节板书公式按专题二次精准路由，杜绝跨章串公式
        if (topics.size >= 2 && notes.isNotEmpty()) {
            val topicIdx = TfidfIndex(
                topics.map { tp ->
                    val qBlob = tp.questionIds.take(10).joinToString(" ") { qid ->
                        val p = qPlain[qid]
                        "${(p?.first ?: "").take(140)} ${(p?.second ?: "").take(60)}"
                    }
                    Triple(tp.id, tp.name, "$qBlob ${tp.summaryMd.take(300)}")
                }
            )
            for (n in notes) {
                for (nf in n.formulas) {
                    val (bestTid, sim) = topicIdx.bestMatch(prettifyMathText(nf))
                    if (bestTid != null && sim >= 0.05) {
                        val tIdx = topics.indexOfFirst { it.id == bestTid }
                        if (tIdx >= 0) {
                            val cur = topics[tIdx]
                            topics[tIdx] = cur.copy(formulas = dedupeMathFormulas(cur.formulas + nf, 8))
                        }
                    }
                }
            }
        }
        return topics
    }

    // ── 4. One-Tap Prompt Handoff (千问/豆包/Kimi/元宝) & External Reply Parser ─

    fun buildWorkbenchPrompt(
        title: String,
        questions: List<QuestionItem>,
        notes: List<MobileNoteItem>,
        scenario: AiScenarioPreset
    ): String {
        val sb = StringBuilder()
        sb.appendLine("${scenario.role}（当前模式：${scenario.badge}）。")
        sb.appendLine("请将以下《$title》的课堂笔记与全部题库（Q1 ~ Q${questions.size}）按核心考点分类精讲，${scenario.instruction}")
        sb.appendLine("严禁遗漏任何题号（可用 \"Q1-Q5\" 区间简写），严禁编造材料外错误数值，严格保持「最小/最大」与不等号方向一致！")
        sb.appendLine("请直接输出一个 ```json 代码块，格式如下：")
        sb.appendLine("""{"topics":[{"name":"考点名称","importance":"核心高频","summary_md":"- **核心原理**：...\n- **解题抓手**：...\n- **高频避坑**：...","formulas":["核心公式1"],"questions":["Q1-Q3","Q5"]}]}""")
        sb.appendLine()
        if (notes.isNotEmpty()) {
            sb.appendLine("【课堂笔记与板书提炼】")
            notes.forEachIndexed { idx, n ->
                val digest = n.ocrSummary.ifBlank { n.rawText }.take(900)
                sb.appendLine("--- 资料 ${idx + 1}：《${n.title}》 ---")
                if (digest.isNotBlank()) sb.appendLine(digest)
                if (n.formulas.isNotEmpty()) sb.appendLine("公式：${n.formulas.joinToString("；")}")
            }
            sb.appendLine()
        }
        sb.appendLine("【待整理题库（共 ${questions.size} 题）】")
        questions.forEachIndexed { i, q ->
            val stem = FormatConverter.htmlToPlainText(q.subjectHtml).replace("\n", " ").take(180)
            val ans = FormatConverter.htmlToPlainText(q.answer).replace("\n", " ").take(60)
            val chapTag = if (q.chapterName !in GENERIC_CHAPTERS) "[${q.chapterName}]" else ""
            sb.appendLine("[Q${i + 1}] $chapTag(${q.questionType}) $stem | 答：$ans")
        }
        return sb.toString()
    }

    fun repairLlmJsonString(raw: String): String {
        var s = raw.replace(Regex("<think>[\\s\\S]*?</think>", RegexOption.IGNORE_CASE), "").trim()
        val fence = Regex("```(?:json)?\\s*([\\s\\S]*?)```", RegexOption.IGNORE_CASE).find(s)
        if (fence != null) s = fence.groupValues[1].trim()
        val startObj = s.indexOf('{')
        val startArr = s.indexOf('[')
        val start = listOf(startObj, startArr).filter { it >= 0 }.minOrNull() ?: return s
        val end = maxOf(s.lastIndexOf('}'), s.lastIndexOf(']'))
        if (end > start) s = s.substring(start, end + 1)

        // 修复 JSON 字符串内未转义的 LaTeX 反斜杠（如 \ge, \frac, \times, \( ）与裸换行
        val out = StringBuilder(s.length + 32)
        var inStr = false
        var i = 0
        while (i < s.length) {
            val c = s[i]
            if (!inStr) {
                if (c == '"') inStr = true
                out.append(c)
                i++
                continue
            }
            if (c == '"') {
                inStr = false
                out.append(c)
                i++
            } else if (c == '\n') {
                out.append("\\n")
                i++
            } else if (c == '\r') {
                i++
            } else if (c == '\t') {
                out.append("\\t")
                i++
            } else if (c == '\\' && i + 1 < s.length) {
                val nxt = s[i + 1]
                val after = if (i + 2 < s.length) s[i + 2] else ' '
                val isLatexWord = nxt in "bfnrt" && after.isLetter()
                if (nxt in listOf('"', '\\', '/') || (nxt in "bfnrt" && !isLatexWord) || (nxt == 'u' && i + 5 < s.length)) {
                    out.append(c).append(nxt)
                    i += 2
                } else {
                    out.append("\\\\")
                    i++
                }
            } else {
                out.append(c)
                i++
            }
        }
        return out.toString()
    }

    fun parseExternalAiReply(
        rawReply: String,
        questions: List<QuestionItem>,
        notes: List<MobileNoteItem>
    ): List<MobileKnowledgeTopic> {
        require(rawReply.isNotBlank()) { "未检测到有效 AI 回复内容" }
        val qByIdx = questions.mapIndexed { idx, q -> (idx + 1) to q.id }.toMap()
        val qIdsSet = questions.map { it.id }.toSet()
        val assigned = LinkedHashSet<String>()
        val topics = mutableListOf<MobileKnowledgeTopic>()

        fun resolveRefs(refs: List<String>): List<String> {
            val out = mutableListOf<String>()
            for (r in refs) {
                val rangeM = Regex("""Q?\s*(\d+)\s*[-~至到]\s*Q?\s*(\d+)""", RegexOption.IGNORE_CASE).find(r)
                if (rangeM != null) {
                    val a = rangeM.groupValues[1].toIntOrNull() ?: continue
                    val b = rangeM.groupValues[2].toIntOrNull() ?: continue
                    for (n in minOf(a, b)..maxOf(a, b)) {
                        qByIdx[n]?.let { out.add(it) }
                    }
                    continue
                }
                for (m in Regex("""(?:Q|第)\s*(\d+)""", RegexOption.IGNORE_CASE).findAll(r)) {
                    qByIdx[m.groupValues[1].toIntOrNull() ?: 0]?.let { out.add(it) }
                }
                val pureNum = r.trim().toIntOrNull()
                if (pureNum != null) qByIdx[pureNum]?.let { out.add(it) }
                if (r.trim() in qIdsSet) out.add(r.trim())
            }
            return out.distinct()
        }

        val repaired = repairLlmJsonString(rawReply)
        runCatching {
            val arr = if (repaired.trimStart().startsWith("[")) JSONArray(repaired)
            else JSONObject(repaired).optJSONArray("topics")
            if (arr != null) {
                for (i in 0 until arr.length()) {
                    val o = arr.optJSONObject(i) ?: continue
                    val name = o.optString("name").trim().ifBlank { "核心考点 ${i + 1}" }
                    val imp = o.optString("importance", "核心高频").split("|").first().trim()
                    val sum = prettifyMathText(o.optString("summary_md").ifBlank { o.optString("summary") }.trim())
                    val fsArr = o.optJSONArray("formulas")
                    val fs = mutableListOf<String>()
                    if (fsArr != null) {
                        for (k in 0 until fsArr.length()) fs.add(fsArr.optString(k))
                    }
                    val qArr = o.optJSONArray("questions") ?: o.optJSONArray("question_ids")
                    val refs = mutableListOf<String>()
                    if (qArr != null) {
                        for (k in 0 until qArr.length()) refs.add(qArr.optString(k))
                    }
                    val qids = resolveRefs(refs).filter { assigned.add(it) }
                    topics.add(
                        MobileKnowledgeTopic(
                            id = "tp_ext_${i + 1}",
                            name = name,
                            importance = if (imp in setOf("核心高频", "重要掌握", "基础了解")) imp else "核心高频",
                            summaryMd = sum,
                            formulas = dedupeMathFormulas(fs, 8),
                            noteIds = notes.map { it.id }.take(2),
                            questionIds = qids
                        )
                    )
                }
            }
        }

        // Markdown 标题回退解析
        if (topics.isEmpty()) {
            val blocks = rawReply.split(Regex("(?m)^#{1,3}\\s+")).drop(1)
            blocks.forEachIndexed { idx, blk ->
                val firstNl = blk.indexOf('\n')
                val head = (if (firstNl >= 0) blk.substring(0, firstNl) else blk).trim().take(32)
                val body = (if (firstNl >= 0) blk.substring(firstNl + 1) else "").trim()
                val qids = resolveRefs(listOf(body)).filter { assigned.add(it) }
                topics.add(
                    MobileKnowledgeTopic(
                        id = "tp_md_${idx + 1}",
                        name = head.ifBlank { "考点 ${idx + 1}" },
                        importance = "核心高频",
                        summaryMd = prettifyMathText(body.take(900)),
                        formulas = extractNoteStructure(body).second,
                        questionIds = qids
                    )
                )
            }
        }
        require(topics.isNotEmpty()) { "未能从回复中识别出考点结构，请确认复制了完整 AI 回复" }

        // 100% 零漏题语义路由兜底
        val missing = questions.filter { it.id !in assigned }
        if (missing.isNotEmpty()) {
            val topicIdx = TfidfIndex(topics.map { Triple(it.id, it.name, "${it.summaryMd} ${it.formulas.joinToString(" ")}") })
            for (mq in missing) {
                val (bestId, _) = topicIdx.bestMatch(
                    "${FormatConverter.htmlToPlainText(mq.subjectHtml)} ${FormatConverter.htmlToPlainText(mq.answer)}"
                )
                val tIdx = topics.indexOfFirst { it.id == bestId }.coerceAtLeast(0)
                val cur = topics[tIdx]
                topics[tIdx] = cur.copy(questionIds = cur.questionIds + mq.id)
            }
        }
        return topics
    }

    // ── 5. Multimodal Cloud / LAN AI Client + Tutor + CoT Variant Guard ───────

    private fun isPrivateOrLocalHttpUrl(urlStr: String): Boolean {
        val host = runCatching { java.net.URI(urlStr).host?.lowercase().orEmpty() }.getOrDefault("")
        if (host == "localhost" || host == "127.0.0.1" || host == "::1" || host.endsWith(".local")) return true
        if (host.startsWith("10.") || host.startsWith("192.168.")) return true
        val m = Regex("""^172\.(\d+)\.""").find(host)
        if (m != null) {
            val second = m.groupValues[1].toIntOrNull() ?: 0
            if (second in 16..31) return true
        }
        return false
    }

    private fun callChatCompletions(
        config: MobileAiConfig,
        messages: JSONArray,
        jsonMode: Boolean = false
    ): String {
        val base = config.baseUrl.trim().trimEnd('/')
        require(base.startsWith("http://") || base.startsWith("https://")) { "请填写合法的 AI 服务地址（http/https）" }
        if (base.startsWith("http://") && !isPrivateOrLocalHttpUrl(base)) {
            error("出于安全考虑，公网 AI 接口必须使用 https:// 加密连接（仅局域网 192.168.x.x / localhost 允许 http://）")
        }
        val endpoint = if (base.endsWith("/chat/completions")) base
        else if (base.endsWith("/v1") || base.contains("/api/v3")) "$base/chat/completions"
        else "$base/v1/chat/completions"

        val payload = JSONObject().apply {
            put("model", config.modelName.ifBlank { "qwen3_1.7b" })
            put("messages", messages)
            put("temperature", 0.2)
            if (jsonMode) {
                put("response_format", JSONObject().put("type", "json_object"))
            }
        }
        val reqBuilder = Request.Builder()
            .url(endpoint)
            .post(payload.toString().toRequestBody("application/json; charset=utf-8".toMediaType()))
        if (config.apiKey.isNotBlank()) {
            reqBuilder.header("Authorization", "Bearer ${config.apiKey.trim()}")
        }
        HTTP_CLIENT.newCall(reqBuilder.build()).execute().use { resp ->
            val bodyStr = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) {
                if (jsonMode && resp.code in listOf(400, 422)) {
                    return callChatCompletions(config, messages, jsonMode = false)
                }
                error("AI 接口响应异常 (HTTP ${resp.code})：${bodyStr.take(160)}")
            }
            val json = JSONObject(bodyStr)
            val content = json.optJSONArray("choices")
                ?.optJSONObject(0)
                ?.optJSONObject("message")
                ?.optString("content")
                .orEmpty()
            return content.replace(Regex("<think>[\\s\\S]*?</think>", RegexOption.IGNORE_CASE), "").trim()
        }
    }

    fun analyzeNoteWithAi(note: MobileNoteItem, config: MobileAiConfig): MobileNoteItem {
        val contentArr = JSONArray()
        if (note.sourceType == "image" && note.imageDataUri.isNotEmpty()) {
            contentArr.put(
                JSONObject().put("type", "text").put(
                    "text",
                    "请完整识别这张课堂黑板/课件图片中的文字、数学公式与核心考点，严格只输出 JSON：" +
                        """{"suggested_topic":"所属考点(6~16字)","ocr_summary":"清晰分点Markdown摘要","formulas":["核心公式1"]}"""
                )
            )
            contentArr.put(
                JSONObject().put("type", "image_url")
                    .put("image_url", JSONObject().put("url", note.imageDataUri))
            )
        } else {
            contentArr.put(
                JSONObject().put("type", "text").put(
                    "text",
                    "请提炼以下课堂资料的核心考点、精要摘要与公式，严格只输出 JSON：" +
                        """{"suggested_topic":"所属考点","ocr_summary":"分点摘要","formulas":["公式1"]}""" +
                        "\n\n【资料内容】\n${note.rawText.take(3000)}"
                )
            )
        }
        val msgs = JSONArray().put(JSONObject().put("role", "user").put("content", contentArr))
        val raw = callChatCompletions(config, msgs, jsonMode = note.sourceType != "image")
        val repaired = repairLlmJsonString(raw)
        return runCatching {
            val o = JSONObject(repaired)
            val fs = mutableListOf<String>()
            o.optJSONArray("formulas")?.let { arr ->
                for (i in 0 until arr.length()) fs.add(arr.optString(i))
            }
            val sum = prettifyMathText(o.optString("ocr_summary").trim())
            note.copy(
                suggestedTopic = o.optString("suggested_topic").trim().ifBlank { note.suggestedTopic },
                ocrSummary = sum.ifBlank { prettifyMathText(raw) },
                formulas = dedupeMathFormulas(note.formulas + fs, 8)
            )
        }.getOrElse {
            note.copy(ocrSummary = prettifyMathText(raw.take(1200)))
        }
    }

    fun aiClassifyAndFuse(
        questions: List<QuestionItem>,
        notes: List<MobileNoteItem>,
        config: MobileAiConfig,
        scenario: AiScenarioPreset,
        onProgress: (String) -> Unit = {}
    ): List<MobileKnowledgeTopic> {
        val baseTopics = offlineClassifyAndFuse(questions, notes)
        val qMap = questions.associateBy { it.id }
        return baseTopics.mapIndexed { idx, tp ->
            onProgress("AI 正在精讲考点 (${idx + 1}/${baseTopics.size})：${tp.name}…")
            val sampleTxt = tp.questionIds.mapNotNull { qMap[it] }.take(6).joinToString("\n") { q ->
                "- [${q.questionType}] ${FormatConverter.htmlToPlainText(q.subjectHtml).take(110)} [答:${FormatConverter.htmlToPlainText(q.answer).take(45)}]"
            }
            val prompt = buildString {
                appendLine("${scenario.role}（模式：${scenario.badge}）。")
                appendLine("请严格围绕当前唯一考点《${tp.name}》撰写考前精讲，严禁混入其他章节概念，严格保持「最小/最大」与不等号方向一致！${scenario.instruction}")
                appendLine("""严格只输出 JSON：{"name":"精准考点标题","importance":"核心高频|重要掌握|基础了解","summary_md":"- **核心原理**：...\n- **解题抓手**：...\n- **高频避坑**：...","formulas":["公式1"]}""")
                appendLine("【本节已知讲义】\n${tp.summaryMd.take(550)}")
                if (tp.formulas.isNotEmpty()) appendLine("【已知公式】${tp.formulas.joinToString("；")}")
                appendLine("【配套真题】\n$sampleTxt")
            }
            runCatching {
                val msgs = JSONArray().put(JSONObject().put("role", "user").put("content", prompt))
                val out = callChatCompletions(config, msgs, jsonMode = true)
                val obj = JSONObject(repairLlmJsonString(out))
                val sum = prettifyMathText(obj.optString("summary_md").trim())
                    .replace(Regex("""\s*,?\s*"?formulas"?\s*:\s*\[[\s\S]*$"""), "")
                    .trim()
                val aiFs = mutableListOf<String>()
                obj.optJSONArray("formulas")?.let { arr ->
                    for (k in 0 until arr.length()) aiFs.add(arr.optString(k))
                }
                tp.copy(
                    summaryMd = if (sum.length >= 20 && !sum.startsWith("{")) sum else tp.summaryMd,
                    formulas = dedupeMathFormulas(tp.formulas + aiFs, 8)
                )
            }.getOrDefault(tp)
        }
    }

    fun explainQuestion(
        question: QuestionItem,
        topic: MobileKnowledgeTopic?,
        followUp: String = "",
        config: MobileAiConfig?,
        useRemoteAi: Boolean
    ): String {
        val stem = prettifyMathText(FormatConverter.htmlToPlainText(question.subjectHtml))
        val opts = question.options.mapIndexed { i, o -> "${'A' + i}. ${prettifyMathText(FormatConverter.htmlToPlainText(o.html))}" }.joinToString("\n")
        val ans = prettifyMathText(FormatConverter.htmlToPlainText(question.answer))
        val ana = prettifyMathText(FormatConverter.htmlToPlainText(question.analysisHtml))

        if (useRemoteAi && config != null && config.baseUrl.isNotBlank()) {
            val prompt = buildString {
                appendLine("你是耐心的大学金牌辅导老师。请针对以下真题用通俗清晰的分点 Markdown 讲透（必须严格以【标准答案】为准，严禁改写标准答案）：")
                if (followUp.isBlank()) {
                    appendLine("请按 1. **一句话破题**、2. **逐项/逐步推导**、3. **考场防坑口诀** 三步作答。")
                } else {
                    appendLine("学生追问：「$followUp」，请直接针对该追问深入解答。")
                }
                topic?.let { appendLine("【所属考点】${it.name}（核心公式：${it.formulas.joinToString("；")}）") }
                appendLine("【题干】(${question.questionType}) $stem")
                if (opts.isNotEmpty()) appendLine("【选项】\n$opts")
                appendLine("【标准答案】$ans")
                if (ana.isNotEmpty()) appendLine("【原题解析】$ana")
            }
            runCatching {
                val msgs = JSONArray().put(JSONObject().put("role", "user").put("content", prompt))
                val reply = prettifyMathText(callChatCompletions(config, msgs, jsonMode = false))
                if (reply.length >= 16) return reply
            }
        }

        // 离线零配置秒级结构化精讲兜底
        return buildString {
            appendLine("- **破题定位**：本题归属考点「${topic?.name ?: question.chapterName}」，题型为 **${question.questionType}**，标准答案为 **$ans**。")
            if (ana.isNotBlank()) {
                appendLine("- **核心解析**：$ana")
            } else if (topic != null && topic.formulas.isNotEmpty()) {
                appendLine("- **关联公式抓手**：可直接对照本节核心公式 `${topic.formulas.take(2).joinToString("` 、 `")}` 代入题干已知条件验证。")
            } else {
                appendLine("- **解题要点**：紧扣题干限定词（如「最小/最大」「正确/错误」），结合标准答案 **$ans** 排除混淆干扰项。")
            }
            if (followUp.isNotBlank()) {
                appendLine("- **追问提示**：当前处于本机离线速讲模式；如需多轮自由对话推演，可切换至「局域网/云端 AI」或点击上方一键联动豆包/千问。")
            }
        }.trim()
    }

    fun isSaneVariant(stem: String, options: List<String>, correctLetter: String, analysis: String): Boolean {
        if (stem.length < 8 || options.size < 2) return false
        val idx = (correctLetter.trim().uppercase().firstOrNull() ?: 'A') - 'A'
        if (idx !in options.indices) return false
        val chosen = options[idx]
        val blob = "$stem $analysis $chosen"
        // 校验 a * b = c 心算错误（如 2 * 2 = 16）
        for (m in Regex("""(\d+(?:\.\d+)?)\s*[×*]\s*(\d+(?:\.\d+)?)\s*=\s*(\d+(?:\.\d+)?)""").findAll(blob)) {
            val a = m.groupValues[1].toDoubleOrNull() ?: continue
            val b = m.groupValues[2].toDoubleOrNull() ?: continue
            val c = m.groupValues[3].toDoubleOrNull() ?: continue
            if (kotlin.math.abs(a * b - c) > 0.05 * maxOf(1.0, kotlin.math.abs(a * b))) return false
        }
        // 校验 10^(dB/10) 换算一致性
        val dbM = Regex("""(\d+(?:\.\d+)?)\s*dB""", RegexOption.IGNORE_CASE).find(stem)
        val powM = Regex("""S/N\s*=\s*(\d+(?:\.\d+)?)""", RegexOption.IGNORE_CASE).find(analysis)
        if (dbM != null && powM != null) {
            val db = dbM.groupValues[1].toDoubleOrNull()
            val sn = powM.groupValues[1].toDoubleOrNull()
            if (db != null && sn != null && db in 10.0..60.0) {
                val expected = 10.0.pow(db / 10.0)
                if (kotlin.math.abs(expected - sn) > expected * 0.15) return false
            }
        }
        return true
    }

    fun generateTopicVariants(
        topic: MobileKnowledgeTopic,
        seedQuestions: List<QuestionItem>,
        config: MobileAiConfig?,
        useRemoteAi: Boolean
    ): List<QuestionItem> {
        if (useRemoteAi && config != null && config.baseUrl.isNotBlank()) {
            val seeds = seedQuestions.take(3).joinToString("\n") { q ->
                "- ${FormatConverter.htmlToPlainText(q.subjectHtml).take(120)} [答:${FormatConverter.htmlToPlainText(q.answer).take(40)}]"
            }
            val prompt = buildString {
                appendLine("你是严谨的大学命题专家。请围绕考点《${topic.name}》新命制 2 道高质量单选题（严禁照抄原题数字，必须先写出完整算式推导 analysis，再核对选项字母 correct_option）：")
                appendLine("""严格只输出 JSON：{"variants":[{"stem":"题干","options":["选项A内容(不含A.)","选项B内容","选项C内容","选项D内容"],"analysis":"完整逐步验算推导","correct_option":"A"}]}""")
                if (topic.formulas.isNotEmpty()) appendLine("【核心公式】${topic.formulas.joinToString("；")}")
                appendLine("【参考母题】\n$seeds")
            }
            runCatching {
                val msgs = JSONArray().put(JSONObject().put("role", "user").put("content", prompt))
                val raw = callChatCompletions(config, msgs, jsonMode = true)
                val arr = JSONObject(repairLlmJsonString(raw)).optJSONArray("variants")
                if (arr != null) {
                    val out = mutableListOf<QuestionItem>()
                    for (i in 0 until arr.length()) {
                        val o = arr.optJSONObject(i) ?: continue
                        val stem = prettifyMathText(o.optString("stem").trim())
                        val analysis = prettifyMathText(o.optString("analysis").trim())
                        val corr = o.optString("correct_option", "A").trim().uppercase().take(1)
                        val optArr = o.optJSONArray("options") ?: continue
                        val optTexts = (0 until optArr.length()).map { k ->
                            prettifyMathText(optArr.optString(k).replaceFirst(Regex("^[A-D][.、)）:：]\\s*"), "").trim())
                        }.filter { it.isNotEmpty() }
                        if (!isSaneVariant(stem, optTexts, corr, analysis)) continue
                        val corrIdx = (corr.firstOrNull() ?: 'A') - 'A'
                        out.add(
                            QuestionItem(
                                id = "var_${System.nanoTime()}_$i",
                                questionType = "单选题（AI 变式）",
                                subjectHtml = "<p>${escapeHtml(stem)}</p>",
                                answer = corr,
                                hasOptions = true,
                                options = optTexts.mapIndexed { idx, t -> QuestionOption(idx == corrIdx, escapeHtml(t)) },
                                subjectName = "AI 举一反三",
                                chapterName = topic.name,
                                analysisHtml = "<p>${escapeHtml(analysis)}</p>",
                                isChoice = true
                            )
                        )
                    }
                    if (out.isNotEmpty()) return out
                }
            }
        }

        // 离线变式自测巩固卡生成（选项重排演练，100% 零算术幻觉）
        return seedQuestions.filter { it.options.size >= 2 }.take(2).mapIndexed { idx, seed ->
            val pairs = seed.options.shuffled()
            val newAns = pairs.mapIndexedNotNull { i, o -> if (o.isTrue) "${'A' + i}" else null }.joinToString("")
            QuestionItem(
                id = "var_off_${System.nanoTime()}_$idx",
                questionType = "${seed.questionType}（巩固变式）",
                subjectHtml = "<p>【变式巩固】${FormatConverter.htmlToPlainText(seed.subjectHtml)}</p>",
                answer = newAns.ifBlank { seed.answer },
                hasOptions = true,
                options = pairs,
                subjectName = seed.subjectName,
                chapterName = topic.name,
                analysisHtml = seed.analysisHtml.ifBlank { "<p>对照母题核心考点「${topic.name}」进行选项辨析。</p>" },
                isChoice = true
            )
        }
    }

    // ── 6. Rich HTML, Interactive Quiz, Word (.docx), Markdown & JSON Exports ─

    private fun escapeHtml(s: String): String = s
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\"", "&quot;")

    fun renderMarkdownToHtml(md: String): String {
        if (md.isBlank()) return ""
        val sb = StringBuilder()
        var inList = false
        fun inlineFmt(line: String): String {
            var e = escapeHtml(prettifyMathText(line))
            e = Regex("`([^`]+)`").replace(e, "<code style='background:#eef4f1;padding:1px 5px;border-radius:4px;font-family:monospace;'>$1</code>")
            e = Regex("\\*\\*([^*]+)\\*\\*").replace(e, "<strong>$1</strong>")
            return e
        }
        for (rawLn in md.lines()) {
            val s = rawLn.trim()
            if (s.isEmpty()) {
                if (inList) { sb.append("</ul>"); inList = false }
                continue
            }
            if (s.startsWith("- ") || s.startsWith("* ")) {
                if (!inList) { sb.append("<ul style='margin:4px 0 6px 18px;padding:0;'>"); inList = true }
                sb.append("<li style='margin:3px 0;'>").append(inlineFmt(s.substring(2).trim())).append("</li>")
            } else if (s.startsWith("#")) {
                if (inList) { sb.append("</ul>"); inList = false }
                sb.append("<div style='font-weight:700;margin:6px 0 3px;'>").append(inlineFmt(s.trimStart('#').trim())).append("</div>")
            } else {
                if (inList) { sb.append("</ul>"); inList = false }
                sb.append("<p style='margin:4px 0;'>").append(inlineFmt(s)).append("</p>")
            }
        }
        if (inList) sb.append("</ul>")
        return sb.toString()
    }

    fun buildFusedTopicHtml(
        title: String,
        topics: List<MobileKnowledgeTopic>,
        questions: List<QuestionItem>,
        notes: List<MobileNoteItem>,
        variant: AnswerVariant = AnswerVariant.WITH_ANSWERS_RED,
        layoutMode: FusedLayoutMode = FusedLayoutMode.INLINE
    ): String {
        val qMap = questions.associateBy { it.id }
        val nMap = notes.associateBy { it.id }
        val showInlineAns = (layoutMode == FusedLayoutMode.INLINE && variant != AnswerVariant.WITHOUT_ANSWERS)
        val isRed = (variant == AnswerVariant.WITH_ANSWERS_RED)

        val sb = StringBuilder()
        sb.append(
            """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><style>
            body{font-family:"Microsoft YaHei","PingFang SC",sans-serif;font-size:10.5pt;line-height:1.62;color:#181817;margin:0;padding:12px 16px;}
            h1{font-size:16pt;margin:0 0 8px;border-bottom:1.5px solid #181817;padding-bottom:6px;}
            h2{font-size:12.5pt;margin:16px 0 8px;padding:5px 10px;background:#f4f3ef;border-left:4px solid #1e6b4e;border-radius:4px;}
            .note-box{background:#faf9f6;border:1px solid #dfdCD2;border-radius:6px;padding:10px 12px;margin:6px 0 10px;}
            .formula-box{background:#f2f8f5;border:1px dashed #9ec5b5;border-radius:5px;padding:7px 10px;margin-top:6px;font-size:10pt;}
            article{margin:8px 0 12px;padding-bottom:8px;border-bottom:1px solid #eceae4;page-break-inside:avoid;}
            .opt{margin:2px 0 2px 12px;}
            .opt-true{color:${if (isRed) "#c83e2b" else "#181817"};font-weight:700;}
            .ans{margin-top:4px;color:${if (isRed) "#c83e2b" else "#1e6b4e"};font-weight:700;}
            img{max-width:92%;height:auto;border-radius:4px;margin:4px 0;}
            </style></head><body data-smart-pagination="1">"""
        )
        sb.append("<h1>").append(escapeHtml(title)).append("（考点融合讲义）</h1>")
        if (layoutMode == FusedLayoutMode.SPLIT) {
            sb.append("<h2>第一部分 · 核心考点与公式速记手册</h2>")
        }
        topics.forEachIndexed { tIdx, tp ->
            sb.append("<h2>").append("${tIdx + 1}. ${escapeHtml(tp.name)} [${escapeHtml(tp.importance)}]").append("</h2>")
            sb.append("<div class='note-box'>").append(renderMarkdownToHtml(tp.summaryMd))
            if (tp.formulas.isNotEmpty()) {
                sb.append("<div class='formula-box'><strong>核心公式与结论：</strong><ul style='margin:4px 0 0 16px;padding:0;'>")
                tp.formulas.forEach { f -> sb.append("<li><code>").append(escapeHtml(prettifyMathText(f))).append("</code></li>") }
                sb.append("</ul></div>")
            }
            for (nid in tp.noteIds) {
                val ni = nMap[nid]
                if (ni != null && ni.sourceType == "image" && Regex("^data:image/(?:png|jpe?g|webp|gif|bmp);base64,", RegexOption.IGNORE_CASE).containsMatchIn(ni.imageDataUri)) {
                    sb.append("<div style='margin-top:6px;'><img src='${escapeHtml(ni.imageDataUri)}' alt='${escapeHtml(ni.title)}'/></div>")
                }
            }
            sb.append("</div>")

            fun safeRich(raw: String): String {
                val t = raw.trim()
                if (t.isEmpty()) return ""
                if ('<' !in t) return escapeHtml(t)
                return runCatching { Integrity.sanitizeRichHtml(t) }.getOrElse {
                    escapeHtml(t.replace(Regex("<[^>]+>"), "").trim())
                }
            }

            if (layoutMode != FusedLayoutMode.SPLIT) {
                val endKeyRows = mutableListOf<String>()
                tp.questionIds.mapNotNull { qMap[it] }.forEachIndexed { qIdx, q ->
                    sb.append("<article><div><strong>第 ${qIdx + 1} 题</strong>（${escapeHtml(q.questionType)}） ")
                        .append(prettifyMathText(safeRich(q.subjectHtml))).append("</div>")
                    q.options.forEachIndexed { oIdx, o ->
                        val cls = if (showInlineAns && o.isTrue) "opt opt-true" else "opt"
                        sb.append("<div class='$cls'>${'A' + oIdx}. ${prettifyMathText(safeRich(o.html))}</div>")
                    }
                    if (showInlineAns) {
                        sb.append("<div class='ans'>答案：${escapeHtml(prettifyMathText(FormatConverter.htmlToPlainText(q.answer)))}</div>")
                        if (q.analysisHtml.isNotBlank()) {
                            sb.append("<div style='font-size:9.5pt;color:#57544e;'>解析：${prettifyMathText(safeRich(q.analysisHtml))}</div>")
                        }
                    } else if (layoutMode == FusedLayoutMode.COMPACT_ANSWERS_END && variant != AnswerVariant.WITHOUT_ANSWERS) {
                        endKeyRows.add("${qIdx + 1}. ${prettifyMathText(FormatConverter.htmlToPlainText(q.answer))}")
                    }
                    sb.append("</article>")
                }
                if (endKeyRows.isNotEmpty()) {
                    sb.append("<div class='note-box'><strong>本考点参考答案与解析核对：</strong><br/>")
                        .append(escapeHtml(endKeyRows.joinToString(" ｜ "))).append("</div>")
                }
            }
        }
        if (layoutMode == FusedLayoutMode.SPLIT) {
            fun safeRichSplit(raw: String): String {
                val t = raw.trim()
                if (t.isEmpty()) return ""
                if ('<' !in t) return escapeHtml(t)
                return runCatching { Integrity.sanitizeRichHtml(t) }.getOrElse {
                    escapeHtml(t.replace(Regex("<[^>]+>"), "").trim())
                }
            }
            sb.append("<h2>第二部分 · 分考点配套真题精练</h2>")
            topics.forEachIndexed { tIdx, tp ->
                sb.append("<h3>${tIdx + 1}. ${escapeHtml(tp.name)}</h3>")
                tp.questionIds.mapNotNull { qMap[it] }.forEachIndexed { qIdx, q ->
                    sb.append("<article><div><strong>${qIdx + 1}.</strong>（${escapeHtml(q.questionType)}）${prettifyMathText(safeRichSplit(q.subjectHtml))}</div>")
                    q.options.forEachIndexed { oIdx, o ->
                        sb.append("<div class='opt'>${'A' + oIdx}. ${prettifyMathText(safeRichSplit(o.html))}</div>")
                    }
                    if (variant != AnswerVariant.WITHOUT_ANSWERS) {
                        sb.append("<div class='ans'>答案：${escapeHtml(prettifyMathText(FormatConverter.htmlToPlainText(q.answer)))}</div>")
                    }
                    sb.append("</article>")
                }
            }
        }
        sb.append("</body></html>")
        return sb.toString()
    }

    fun exportInteractiveQuizHtml(
        title: String,
        topics: List<MobileKnowledgeTopic>,
        questions: List<QuestionItem>
    ): ByteArray {
        val qMap = questions.associateBy { it.id }
        val topicsArr = JSONArray()
        for (tp in topics) {
            val qsArr = JSONArray()
            for (qid in tp.questionIds) {
                val q = qMap[qid] ?: continue
                val optsArr = JSONArray()
                q.options.forEachIndexed { idx, o ->
                    optsArr.put(
                        JSONObject()
                            .put("label", "${'A' + idx}")
                            .put("text", prettifyMathText(FormatConverter.htmlToPlainText(o.html)))
                            .put("is_true", o.isTrue)
                    )
                }
                val isMulti = q.questionType.contains("多选") || q.questionType.contains("不定项") || q.options.count { it.isTrue } > 1
                qsArr.put(
                    JSONObject()
                        .put("id", q.id)
                        .put("type", q.questionType)
                        .put("is_multi", isMulti)
                        .put("stem", prettifyMathText(FormatConverter.htmlToPlainText(q.subjectHtml)))
                        .put("options", optsArr)
                        .put("answer", prettifyMathText(FormatConverter.htmlToPlainText(q.answer)))
                        .put("analysis", prettifyMathText(FormatConverter.htmlToPlainText(q.analysisHtml)))
                )
            }
            topicsArr.put(
                JSONObject()
                    .put("name", tp.name)
                    .put("importance", tp.importance)
                    .put("summary_html", renderMarkdownToHtml(tp.summaryMd))
                    .put("formulas", JSONArray(tp.formulas))
                    .put("questions", qsArr)
            )
        }
        val safeJson = JSONObject().put("title", title).put("topics", topicsArr).toString().replace("</", "<\\/")
        val html = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${escapeHtml(title)} · 知卷交互刷题</title>
<style>
:root{--bg:#f5f4f0;--card:#fff;--ink:#161615;--muted:#6e6a63;--line:#e3dfd7;--jade:#1b6b4f;}
body{margin:0;font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--ink);}
header{position:sticky;top:0;z-index:10;background:var(--card);border-bottom:1px solid var(--line);padding:10px 16px;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;}
.btn{border:1px solid var(--line);background:#faf9f6;padding:6px 12px;border-radius:6px;font-weight:600;cursor:pointer;}
.btn.active{background:#161615;color:#fff;border-color:#161615;}
main{max-width:860px;margin:14px auto;padding:0 12px 40px;}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px;margin-bottom:14px;}
.note{background:#faf9f6;border:1px solid var(--line);border-radius:8px;padding:10px 12px;margin-bottom:12px;}
.q{border-top:1px solid var(--line);padding:12px 0;}
.opt{display:block;width:100%;text-align:left;margin:6px 0;padding:9px 12px;border:1px solid var(--line);border-radius:7px;background:#fff;cursor:pointer;}
.opt.right{background:#ebf7f1;border-color:#1b6b4f;color:#14533d;font-weight:600;}
.opt.wrong{background:#fdf0ee;border-color:#c83e2b;color:#a12d1d;}
.opt.draft{background:#eef4ff;border-color:#2563eb;}
.ans-box{background:#f7f6f2;border-radius:6px;padding:8px 10px;margin-top:6px;font-size:13px;}
</style></head><body>
<header><strong>${escapeHtml(title)} · 交互刷题讲义</strong>
<div style="display:flex;gap:8px;align-items:center;"><span id="stat" style="font-size:12px;color:var(--muted);"></span>
<button class="btn active" id="mStudy" onclick="setMode('study')">📖 背题精讲模式</button>
<button class="btn" id="mQuiz" onclick="setMode('quiz')">✍️ 自测刷题模式</button></div></header>
<main id="main"></main>
<script>const DATA=$safeJson;let MODE='study';const PICK={},DRAFT={},REV={},MARK={};
function esc(s){return String(s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])).replace(/'/g,'&#39;');}
function setMode(m){MODE=m;document.getElementById('mStudy').classList.toggle('active',m==='study');document.getElementById('mQuiz').classList.toggle('active',m==='quiz');render();}
function pick(qid,i,multi){if(MODE!=='quiz')return;if(!multi){PICK[qid]=[i];render();return;}if(PICK[qid])return;const s=new Set(DRAFT[qid]||[]);s.has(i)?s.delete(i):s.add(i);DRAFT[qid]=Array.from(s);render();}
function subM(qid){if((DRAFT[qid]||[]).length){PICK[qid]=DRAFT[qid].slice().sort();render();}}
function markO(qid,ok){REV[qid]=true;MARK[qid]=!!ok;render();}
function render(){let tot=0,right=0,done=0;document.getElementById('main').innerHTML=DATA.topics.map((t,ti)=>`<section class="card"><h2>${'$'}{ti+1}. ${'$'}{esc(t.name)} <small style="color:var(--jade)">[${'$'}{esc(t.importance)}]</small></h2><div class="note">${'$'}{t.summary_html||''}${'$'}{t.formulas.length?'<div><b>公式：</b>'+t.formulas.map(esc).join(' ； ')+'</div>':''}</div>`+t.questions.map((q,qi)=>{tot++;const has=q.options.length>0,p=PICK[q.id],d=DRAFT[q.id]||[];let show=MODE==='study';if(has&&p!==undefined){done++;show=true;const tr=q.options.map((o,k)=>o.is_true?k:-1).filter(k=>k>=0);if(p.length===tr.length&&p.every((v,k)=>v===tr[k]))right++;}else if(!has&&MARK[q.id]!==undefined){done++;show=true;if(MARK[q.id])right++;}else if(!has&&REV[q.id])show=true;return `<div class="q"><div><b>#${'$'}{qi+1} [${'$'}{esc(q.type)}]</b> ${'$'}{esc(q.stem)}</div>`+q.options.map((o,oi)=>{let c='opt';if(show&&o.is_true)c+=' right';else if(p&&p.includes(oi)&&!o.is_true)c+=' wrong';else if(!p&&d.includes(oi))c+=' draft';return `<button class="${'$'}{c}" data-act="pick" data-qid="${'$'}{esc(q.id)}" data-oi="${'$'}{oi}" data-multi="${'$'}{q.is_multi?'1':'0'}">${'$'}{o.label}. ${'$'}{esc(o.text)}</button>`;}).join('')+(MODE==='quiz'&&has&&q.is_multi&&!p?`<button class="btn" data-act="subm" data-qid="${'$'}{esc(q.id)}">确认多选答案</button>`:'')+(MODE==='quiz'&&!has&&MARK[q.id]===undefined?`<div style="margin-top:6px;display:flex;gap:6px;"><button class="btn" data-act="rev" data-qid="${'$'}{esc(q.id)}">对照答案</button><button class="btn" data-act="markok" data-qid="${'$'}{esc(q.id)}">✅ 我答对了</button><button class="btn" data-act="markbad" data-qid="${'$'}{esc(q.id)}">❌ 记入错题本</button></div>`:'')+(show?`<div class="ans-box"><b>答案：</b>${'$'}{esc(q.answer)}${'$'}{q.analysis?'<br><b>解析：</b>'+esc(q.analysis):''}</div>`:'')+`</div>`;}).join('')+`</section>`).join('');document.getElementById('stat').textContent=MODE==='quiz'?`已判分 ${'$'}{done}/${'$'}{tot} · 正确 ${'$'}{right} 题`:`共 ${'$'}{DATA.topics.length} 考点 / ${'$'}{tot} 题`;}
document.getElementById('main').addEventListener('click',function(e){const b=e.target&&e.target.closest?e.target.closest('button[data-act]'):null;if(!b)return;const a=b.getAttribute('data-act'),qid=b.getAttribute('data-qid')||'';if(a==='pick')pick(qid,Number(b.getAttribute('data-oi')),b.getAttribute('data-multi')==='1');else if(a==='subm')subM(qid);else if(a==='rev'){REV[qid]=true;render();}else if(a==='markok')markO(qid,true);else if(a==='markbad')markO(qid,false);});
render();
</script></body></html>"""
        return html.toByteArray(Charsets.UTF_8)
    }

    fun exportFusedDocx(
        title: String,
        topics: List<MobileKnowledgeTopic>,
        questions: List<QuestionItem>,
        variant: AnswerVariant = AnswerVariant.WITH_ANSWERS_RED
    ): ByteArray {
        val qMap = questions.associateBy { it.id }
        fun esc(s: String) = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        fun wPara(text: String, bold: Boolean = false, sizeHalfPt: Int = 21, colorHex: String = "181817"): String {
            val clean = prettifyMathText(text).replace("**", "")
            return buildString {
                append("<w:p><w:r><w:rPr>")
                if (bold) append("<w:b/>")
                append("<w:sz w:val=\"$sizeHalfPt\"/><w:color w:val=\"$colorHex\"/>")
                append("</w:rPr><w:t xml:space=\"preserve\">${esc(clean)}</w:t></w:r></w:p>")
            }
        }

        val bodyXml = StringBuilder()
        bodyXml.append(wPara("$title · 考点笔记融合讲义", bold = true, sizeHalfPt = 32))
        topics.forEachIndexed { idx, tp ->
            bodyXml.append(wPara("${idx + 1}. ${tp.name} [${tp.importance}]", bold = true, sizeHalfPt = 26, colorHex = "1E6B4E"))
            bodyXml.append(wPara("【课堂笔记与考点精要】", bold = true, sizeHalfPt = 22))
            for (ln in tp.summaryMd.lines().filter { it.isNotBlank() }) {
                bodyXml.append(wPara(ln.trim()))
            }
            if (tp.formulas.isNotEmpty()) {
                bodyXml.append(wPara("核心公式：${tp.formulas.joinToString(" ； ")}", bold = true, colorHex = "1E6B4E"))
            }
            tp.questionIds.mapNotNull { qMap[it] }.forEachIndexed { qIdx, q ->
                bodyXml.append(wPara("例题 ${qIdx + 1}（${q.questionType}）${FormatConverter.htmlToPlainText(q.subjectHtml)}", bold = true))
                q.options.forEachIndexed { oIdx, o ->
                    bodyXml.append(wPara("  ${'A' + oIdx}. ${FormatConverter.htmlToPlainText(o.html)}"))
                }
                if (variant != AnswerVariant.WITHOUT_ANSWERS) {
                    val col = if (variant == AnswerVariant.WITH_ANSWERS_RED) "C83E2B" else "181817"
                    bodyXml.append(wPara("  答案：${FormatConverter.htmlToPlainText(q.answer)}", bold = true, colorHex = col))
                    if (q.analysisHtml.isNotBlank()) {
                        bodyXml.append(wPara("  解析：${FormatConverter.htmlToPlainText(q.analysisHtml)}", colorHex = "57544E"))
                    }
                }
            }
        }
        val docXml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>${bodyXml}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr></w:body></w:document>"""
        val contentTypes = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>"""
        val rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>"""

        val baos = ByteArrayOutputStream()
        ZipOutputStream(baos).use { zos ->
            fun add(name: String, content: String) {
                zos.putNextEntry(ZipEntry(name))
                zos.write(content.toByteArray(Charsets.UTF_8))
                zos.closeEntry()
            }
            add("[Content_Types].xml", contentTypes)
            add("_rels/.rels", rels)
            add("word/document.xml", docXml)
        }
        return baos.toByteArray()
    }

    fun exportFusedMarkdown(
        title: String,
        topics: List<MobileKnowledgeTopic>,
        questions: List<QuestionItem>,
        variant: AnswerVariant = AnswerVariant.WITH_ANSWERS_RED
    ): ByteArray {
        val qMap = questions.associateBy { it.id }
        val sb = StringBuilder()
        sb.appendLine("# $title · 考点笔记融合讲义\n")
        topics.forEachIndexed { idx, tp ->
            sb.appendLine("## ${idx + 1}. ${tp.name} [${tp.importance}]\n")
            sb.appendLine("### 课堂笔记与考点精要")
            sb.appendLine(prettifyMathText(tp.summaryMd))
            if (tp.formulas.isNotEmpty()) {
                sb.appendLine("\n### 核心公式与结论")
                tp.formulas.forEach { sb.appendLine("- `${prettifyMathText(it)}`") }
            }
            sb.appendLine()
            tp.questionIds.mapNotNull { qMap[it] }.forEachIndexed { qIdx, q ->
                sb.appendLine("### 例题 ${qIdx + 1}（${q.questionType}）")
                sb.appendLine(prettifyMathText(FormatConverter.htmlToPlainText(q.subjectHtml)))
                q.options.forEachIndexed { oIdx, o ->
                    val mark = if (variant != AnswerVariant.WITHOUT_ANSWERS && o.isTrue) " ✅" else ""
                    sb.appendLine("- ${'A' + oIdx}. ${prettifyMathText(FormatConverter.htmlToPlainText(o.html))}$mark")
                }
                if (variant != AnswerVariant.WITHOUT_ANSWERS) {
                    sb.appendLine("\n**答案**：${prettifyMathText(FormatConverter.htmlToPlainText(q.answer))}")
                    if (q.analysisHtml.isNotBlank()) {
                        sb.appendLine("**解析**：${prettifyMathText(FormatConverter.htmlToPlainText(q.analysisHtml))}")
                    }
                }
                sb.appendLine()
            }
        }
        return sb.toString().toByteArray(Charsets.UTF_8)
    }

    fun exportKnowledgeGraphJson(
        title: String,
        topics: List<MobileKnowledgeTopic>,
        questions: List<QuestionItem>,
        notes: List<MobileNoteItem>
    ): ByteArray {
        val root = JSONObject().apply {
            put("schema", "cctr_ai_knowledge_v1")
            put("title", title)
            put(
                "topics",
                JSONArray().apply {
                    topics.forEach { tp ->
                        put(
                            JSONObject()
                                .put("id", tp.id)
                                .put("name", tp.name)
                                .put("importance", tp.importance)
                                .put("summary_md", tp.summaryMd)
                                .put("formulas", JSONArray(tp.formulas))
                                .put("note_ids", JSONArray(tp.noteIds))
                                .put("question_ids", JSONArray(tp.questionIds))
                        )
                    }
                }
            )
            put(
                "notes",
                JSONArray().apply {
                    notes.forEach { n ->
                        put(
                            JSONObject()
                                .put("id", n.id)
                                .put("title", n.title)
                                .put("source_type", n.sourceType)
                                .put("raw_text", n.rawText)
                                .put("image_data_uri", n.imageDataUri)
                                .put("ocr_summary", n.ocrSummary)
                                .put("formulas", JSONArray(n.formulas))
                                .put("key_points", JSONArray(n.keyPoints))
                                .put("suggested_topic", n.suggestedTopic)
                        )
                    }
                }
            )
            put(
                "questions",
                JSONArray().apply {
                    questions.forEach { q ->
                        put(
                            JSONObject()
                                .put("id", q.id)
                                .put("question_type", q.questionType)
                                .put("subject_html", q.subjectHtml)
                                .put("answer", q.answer)
                                .put("subject_name", q.subjectName)
                                .put("chapter_name", q.chapterName)
                                .put("analysis_html", q.analysisHtml)
                                .put("is_choice", q.isChoice)
                                .put(
                                    "options",
                                    JSONArray().apply {
                                        q.options.forEach { o ->
                                            put(JSONObject().put("is_true", o.isTrue).put("html", o.html))
                                        }
                                    }
                                )
                        )
                    }
                }
            )
        }
        return root.toString(2).toByteArray(Charsets.UTF_8)
    }

    fun parseKnowledgeGraphJson(jsonText: String): RestoredKnowledgeGraph? {
        val root = runCatching { JSONObject(jsonText) }.getOrNull() ?: return null
        if (root.optString("schema") != "cctr_ai_knowledge_v1") return null
        val graphTitle = root.optString("title", "AI 知识图谱").ifBlank { "AI 知识图谱" }
        val (_, restoredQs) = runCatching {
            FormatConverter.importFromBytes("$graphTitle.json", jsonText.toByteArray(Charsets.UTF_8))
        }.getOrElse { graphTitle to emptyList() }

        val nArr = root.optJSONArray("notes") ?: JSONArray()
        val restoredNotes = (0 until nArr.length()).mapNotNull { i ->
            val o = nArr.optJSONObject(i) ?: return@mapNotNull null
            val fArr = o.optJSONArray("formulas") ?: JSONArray()
            val kpArr = o.optJSONArray("key_points") ?: JSONArray()
            MobileNoteItem(
                id = o.optString("id", "note_$i"),
                title = o.optString("title", "课堂笔记"),
                sourceType = o.optString("source_type", "md"),
                rawText = o.optString("raw_text"),
                imageDataUri = o.optString("image_data_uri"),
                ocrSummary = o.optString("ocr_summary"),
                formulas = (0 until fArr.length()).mapNotNull { idx -> fArr.optString(idx).takeIf { it.isNotBlank() } },
                keyPoints = (0 until kpArr.length()).mapNotNull { idx -> kpArr.optString(idx).takeIf { it.isNotBlank() } },
                suggestedTopic = o.optString("suggested_topic")
            )
        }

        val tArr = root.optJSONArray("topics") ?: JSONArray()
        val restoredTopics = (0 until tArr.length()).mapNotNull { i ->
            val o = tArr.optJSONObject(i) ?: return@mapNotNull null
            val fArr = o.optJSONArray("formulas") ?: JSONArray()
            val nidArr = o.optJSONArray("note_ids") ?: JSONArray()
            val qArr = o.optJSONArray("question_ids") ?: JSONArray()
            MobileKnowledgeTopic(
                id = o.optString("id", "tp_$i"),
                name = o.optString("name", "考点"),
                importance = o.optString("importance", "核心高频"),
                summaryMd = o.optString("summary_md"),
                formulas = (0 until fArr.length()).mapNotNull { idx -> fArr.optString(idx).takeIf { it.isNotBlank() } },
                noteIds = (0 until nidArr.length()).mapNotNull { idx -> nidArr.optString(idx).takeIf { it.isNotBlank() } },
                questionIds = (0 until qArr.length()).mapNotNull { idx -> qArr.optString(idx).takeIf { it.isNotBlank() } }
            )
        }
        return RestoredKnowledgeGraph(
            title = graphTitle,
            questions = restoredQs,
            notes = restoredNotes,
            topics = restoredTopics
        )
    }

    private fun buildSheetRowsXml(rows: List<List<String>>): String {
        val sb = StringBuilder()
        rows.forEachIndexed { r0, row ->
            val rIdx = r0 + 1
            sb.append("<row r=\"$rIdx\">")
            row.forEachIndexed { cIdx, cell ->
                if (cell.isNotEmpty()) {
                    val ref = "${FormatConverter.colIndexToLetters(cIdx)}$rIdx"
                    val styleAttr = if (rIdx == 1) " s=\"1\"" else ""
                    sb.append("<c r=\"$ref\" t=\"inlineStr\"$styleAttr><is><t xml:space=\"preserve\">${FormatConverter.escapeXml(cell)}</t></is></c>")
                }
            }
            sb.append("</row>")
        }
        return "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?><worksheet xmlns=\"http://schemas.openxmlformats.org/spreadsheetml/2006/main\"><sheetData>$sb</sheetData></worksheet>"
    }

    fun exportFusedXlsx(
        title: String,
        topics: List<MobileKnowledgeTopic>,
        questions: List<QuestionItem>,
        variant: AnswerVariant = AnswerVariant.WITH_ANSWERS_RED
    ): ByteArray {
        val qMap = questions.associateBy { it.id }
        val hideAns = (variant == AnswerVariant.WITHOUT_ANSWERS)
        val sheet1Rows = mutableListOf(listOf("序号", "核心考点", "重要度", "考点笔记精要", "核心公式与结论", "关联题数"))
        val sheet2Rows = mutableListOf(listOf("所属考点", "题型", "题干", "选项A", "选项B", "选项C", "选项D", "答案", "解析"))

        topics.forEachIndexed { idx, tp ->
            sheet1Rows.add(
                listOf(
                    (idx + 1).toString(),
                    tp.name,
                    tp.importance,
                    prettifyMathText(tp.summaryMd).replace("**", "").take(1200),
                    tp.formulas.joinToString(" ； "),
                    tp.questionIds.size.toString()
                )
            )
            tp.questionIds.mapNotNull { qMap[it] }.forEach { q ->
                val optCells = List(4) { oi -> if (oi < q.options.size) prettifyMathText(FormatConverter.htmlToPlainText(q.options[oi].html)) else "" }
                sheet2Rows.add(
                    listOf(tp.name, q.questionType, prettifyMathText(FormatConverter.htmlToPlainText(q.subjectHtml))) +
                        optCells +
                        listOf(
                            if (hideAns) "" else prettifyMathText(FormatConverter.htmlToPlainText(q.answer)),
                            if (hideAns) "" else prettifyMathText(FormatConverter.htmlToPlainText(q.analysisHtml))
                        )
                )
            }
        }

        val contentTypes = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>"""
        val rootRels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>"""
        val workbookXml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="考点精要总览" sheetId="1" r:id="rId1"/><sheet name="分考点配套题库" sheetId="2" r:id="rId2"/></sheets></workbook>"""
        val wbRels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/><Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>"""
        val stylesXml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="2"><font><sz val="11"/><name val="Microsoft YaHei"/></font><font><b/><sz val="11"/><name val="Microsoft YaHei"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFF4F3EF"/></patternFill></fill></fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="1" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs></styleSheet>"""

        val baos = ByteArrayOutputStream()
        ZipOutputStream(baos).use { zos ->
            fun put(name: String, content: String) {
                zos.putNextEntry(ZipEntry(name))
                zos.write(content.toByteArray(Charsets.UTF_8))
                zos.closeEntry()
            }
            put("[Content_Types].xml", contentTypes)
            put("_rels/.rels", rootRels)
            put("xl/workbook.xml", workbookXml)
            put("xl/_rels/workbook.xml.rels", wbRels)
            put("xl/styles.xml", stylesXml)
            put("xl/worksheets/sheet1.xml", buildSheetRowsXml(sheet1Rows))
            put("xl/worksheets/sheet2.xml", buildSheetRowsXml(sheet2Rows))
        }
        return baos.toByteArray()
    }

    fun exportFusedAnkiTsv(
        title: String,
        topics: List<MobileKnowledgeTopic>,
        questions: List<QuestionItem>
    ): ByteArray {
        val qMap = questions.associateBy { it.id }
        val cleanDeck = title.replace(Regex("[\\t\\r\\n]"), " ").trim().ifBlank { "知卷AI备考" }
        val sb = StringBuilder("#separator:tab\n#html:true\n#deck:$cleanDeck\n#tags column:3\n")
        fun flat(s: String) = prettifyMathText(s).replace("\t", "  ").replace("\r\n", "<br>").replace("\n", "<br>").replace("\r", "<br>")
        topics.forEach { tp ->
            val fText = if (tp.formulas.isNotEmpty()) "<br><b>核心公式：</b>${flat(tp.formulas.joinToString(" ； "))}" else ""
            val tag = tp.name.replace(Regex("\\s+"), "_")
            tp.questionIds.mapNotNull { qMap[it] }.forEach { q ->
                val opts = q.options.mapIndexed { idx, o -> "${'A' + idx}. ${flat(FormatConverter.htmlToPlainText(o.html))}" }.joinToString("<br>")
                val front = "<b>[${flat(tp.name)} · ${q.questionType}]</b><br>${flat(FormatConverter.htmlToPlainText(q.subjectHtml))}${if (opts.isNotEmpty()) "<br><br>$opts" else ""}"
                val back = "<b>答案：</b>${flat(FormatConverter.htmlToPlainText(q.answer))}${if (q.analysisHtml.isNotBlank()) "<br><b>解析：</b>${flat(FormatConverter.htmlToPlainText(q.analysisHtml))}" else ""}$fText"
                sb.append(front).append('\t').append(back).append('\t').append(tag).append('\n')
            }
        }
        return sb.toString().toByteArray(Charsets.UTF_8)
    }
}
