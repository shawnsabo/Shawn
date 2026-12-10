package com.cctr.export

import com.cctr.export.core.AiKnowledgeEngine
import com.cctr.export.core.AiScenarioPreset
import com.cctr.export.core.AnswerVariant
import com.cctr.export.core.FusedLayoutMode
import com.cctr.export.core.MobileNoteItem
import com.cctr.export.core.QuestionItem
import com.cctr.export.core.QuestionOption
import com.cctr.export.core.WebPlatformExtractor
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayInputStream
import java.util.zip.ZipInputStream

class AiKnowledgeAndBrandTest {

    private fun sampleExamBank(): List<QuestionItem> = listOf(
        QuestionItem(
            id = "q1",
            questionType = "单选题",
            subjectHtml = "<p>已知带限信号最高频率 fm = 4 kHz，按奈奎斯特采样定理最小采样频率 fs 为？</p>",
            answer = "C",
            hasOptions = true,
            options = listOf(
                QuestionOption(false, "2 kHz"),
                QuestionOption(false, "4 kHz"),
                QuestionOption(true, "8 kHz"),
                QuestionOption(false, "16 kHz")
            ),
            subjectName = "信号与系统",
            chapterName = "奈奎斯特采样定理",
            analysisHtml = "<p>fs >= 2fm = 8 kHz</p>",
            isChoice = true
        ),
        QuestionItem(
            id = "q2",
            questionType = "单选题",
            subjectHtml = "<p>时域卷积 x(t)*h(t) 在傅里叶变换频域对应什么运算？</p>",
            answer = "A",
            hasOptions = true,
            options = listOf(
                QuestionOption(true, "频域乘积 X(jω)H(jω)"),
                QuestionOption(false, "频域相加")
            ),
            subjectName = "信号与系统",
            chapterName = "傅里叶变换与卷积",
            isChoice = true
        ),
        QuestionItem(
            id = "q3",
            questionType = "计算题",
            subjectHtml = "<p>带宽 B = 3 kHz，信噪比 30 dB（S/N=1000），利用香农公式计算信道容量。</p>",
            answer = "约 30 kbps",
            hasOptions = false,
            options = emptyList(),
            subjectName = "信号与系统",
            chapterName = "香农公式与信道容量"
        )
    )

    @Test
    fun mathPrettifyClauseDedupeAndBlackboardScopingPreventLeakage() {
        val pretty = AiKnowledgeEngine.prettifyMathText("""\frac{1}{2f_m}, f_s >= 2f_m, x_0 <-> X(j\omega)""")
        assertTrue(pretty.contains("1/(2f_m)"))
        assertTrue(pretty.contains("≥"))
        assertTrue(pretty.contains("₀"))
        assertTrue(pretty.contains("↔"))

        val deduped = AiKnowledgeEngine.dedupeMathFormulas(
            listOf(
                "f_s >= 2f_m",
                "T_s = 1/(2f_m)",
                "1. 奈奎斯特采样：fs >= 2fm, Ts_max = 1/(2fm)",
                "Ts_max = 1/(2f_m)"
            )
        )
        assertEquals(listOf("f_s ≥ 2f_m", "T_s = 1/(2f_m)"), deduped)

        val board = MobileNoteItem(
            id = "nb1",
            title = "classroom_blackboard",
            sourceType = "image",
            imageDataUri = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
            ocrSummary = "# 考前重点板书\n1. 奈奎斯特采样：fs >= 2fm, Ts_max = 1/(2fm)\n2. 时频卷积：x(t)*h(t) <-> X(jω)·H(jω)\n3. 香农公式：C = B·log2(1 + S/N)",
            formulas = listOf(
                "fs >= 2fm, Ts_max = 1/(2fm)",
                "x(t)*h(t) <-> X(jω)·H(jω)",
                "C = B·log2(1 + S/N)"
            )
        )
        val topics = AiKnowledgeEngine.offlineClassifyAndFuse(sampleExamBank(), listOf(board))
        assertEquals(3, topics.size)
        val sampling = topics.first { it.name.contains("采样") }
        assertTrue(sampling.formulas.any { it.contains("2fm") })
        assertTrue(sampling.formulas.none { it.contains("X(jω)") || it.contains("log2") })
    }

    @Test
    fun llmLatexJsonRepairHandoffAndVariantMathSanityWork() {
        val rawDirtyJson = """<think>先思考</think>```json
        {"topics":[{"name":"采样定理","importance":"核心高频","summary_md":"满足 \(f_s \ge 2f_m\)，周期 \frac{1}{2f_m}","formulas":["f_s \ge 2f_m"],"questions":["Q1-Q2"]}]}
        ```"""
        val qs = sampleExamBank()
        val parsed = AiKnowledgeEngine.parseExternalAiReply(rawDirtyJson, qs, emptyList())
        assertEquals(3, parsed.sumOf { it.questionIds.size })
        assertTrue(parsed.first().summaryMd.contains("≥"))

        for (sc in AiScenarioPreset.entries) {
            val prompt = AiKnowledgeEngine.buildWorkbenchPrompt("通信期末", qs, emptyList(), sc)
            assertTrue(prompt.contains("[Q1]") && prompt.contains("[Q3]"))
            assertTrue(prompt.contains(sc.badge))
        }

        // 变式题心算校验器拦截 2 * 2 = 16 与错误的 dB 换算
        assertFalse(
            AiKnowledgeEngine.isSaneVariant(
                "若信号最高频率为 2 kHz，最小采样频率为？",
                listOf("4 kHz", "8 kHz", "16 kHz"),
                "C",
                "根据公式 2 * 2 = 16 kHz"
            )
        )
        assertFalse(
            AiKnowledgeEngine.isSaneVariant(
                "信道信噪比为 30 dB，线性信噪比为？",
                listOf("30", "100", "1000"),
                "B",
                "30 dB 对应 S/N = 100"
            )
        )
        assertTrue(
            AiKnowledgeEngine.isSaneVariant(
                "若信号最高频率为 5 kHz，无失真最小采样频率为？",
                listOf("5 kHz", "10 kHz", "20 kHz"),
                "B",
                "由奈奎斯特准则 2 * 5 = 10 kHz"
            )
        )
    }

    @Test
    fun richFusedExportsAndSynchronousMultiPlatformCaptureWork() {
        val qs = sampleExamBank()
        val topics = AiKnowledgeEngine.offlineClassifyAndFuse(qs, emptyList())
        for (lay in FusedLayoutMode.entries) {
            val html = AiKnowledgeEngine.buildFusedTopicHtml("信号与系统", topics, qs, emptyList(), AnswerVariant.WITH_ANSWERS_RED, lay)
            assertTrue(html.contains("采样定理"))
            if (lay == FusedLayoutMode.COMPACT_ANSWERS_END) assertTrue(html.contains("本考点参考答案与解析核对"))
            if (lay == FusedLayoutMode.SPLIT) assertTrue(html.contains("第一部分") && html.contains("第二部分"))
        }

        val docx = AiKnowledgeEngine.exportFusedDocx("信号与系统", topics, qs)
        val zipEntries = mutableListOf<String>()
        ZipInputStream(ByteArrayInputStream(docx)).use { zis ->
            while (true) {
                val e = zis.nextEntry ?: break
                zipEntries.add(e.name)
            }
        }
        assertTrue("word/document.xml" in zipEntries)

        val quizHtml = String(AiKnowledgeEngine.exportInteractiveQuizHtml("信号与系统", topics, qs), Charsets.UTF_8)
        assertTrue(quizHtml.contains("自测刷题模式") && quizHtml.contains("确认多选答案"))

        val kgJson = JSONObject(String(AiKnowledgeEngine.exportKnowledgeGraphJson("信号与系统", topics, qs, emptyList()), Charsets.UTF_8))
        assertEquals("cctr_ai_knowledge_v1", kgJson.getString("schema"))

        // 验证多平台同步 JS 提取器不含 async IIFE（防止 Android WebView evaluateJavascript 返回 "{}"）
        assertFalse(WebPlatformExtractor.EXTRACT_QUESTIONS_JS.trimStart().startsWith("(async"))
        val presetKeys = WebPlatformExtractor.PLATFORM_PRESETS.map { it.key }.toSet()
        assertTrue("zhihuishu" in presetKeys && "icourse163" in presetKeys)
    }

    @Test
    fun sparseTfidfKnowledgeGraphRoundtripAndFusedXlsxAnkiWork() {
        val qs = sampleExamBank().map { it.copy(chapterName = "") } + listOf(
            QuestionItem(
                id = "q4",
                questionType = "单选题",
                subjectHtml = "<p>奈奎斯特采样频率至少为信号最高频率的两倍。</p>",
                answer = "A",
                hasOptions = true,
                options = listOf(QuestionOption(true, "两倍"), QuestionOption(false, "一倍")),
                subjectName = "信号与系统",
                chapterName = ""
            ),
            QuestionItem(
                id = "q5",
                questionType = "单选题",
                subjectHtml = "<p>香农公式给出加性高斯白噪声信道容量上限。</p>",
                answer = "A",
                hasOptions = true,
                options = listOf(QuestionOption(true, "C = B log2(1+S/N)"), QuestionOption(false, "B^2")),
                subjectName = "信号与系统",
                chapterName = ""
            ),
            QuestionItem(
                id = "q6",
                questionType = "单选题",
                subjectHtml = "<p>傅里叶变换揭示信号时域卷积与频域乘积对偶关系。</p>",
                answer = "A",
                hasOptions = true,
                options = listOf(QuestionOption(true, "频域乘积"), QuestionOption(false, "频域微分")),
                subjectName = "信号与系统",
                chapterName = ""
            )
        )
        val board = MobileNoteItem(
            id = "nb_kg",
            title = "板书写真",
            sourceType = "image",
            imageDataUri = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
            ocrSummary = "奈奎斯特采样与香农极限公式汇总",
            formulas = listOf("fs >= 2fm"),
            keyPoints = listOf("防混叠滤波"),
            suggestedTopic = "奈奎斯特采样"
        )
        val idx = AiKnowledgeEngine.TfidfIndex(
            listOf(
                Triple("tp_a", "奈奎斯特采样", "采样频率 fs >= 2fm 防混叠"),
                Triple("tp_b", "香农公式", "信道容量带宽信噪比")
            )
        )
        assertEquals("tp_a", idx.bestMatch("最低采样频率奈奎斯特").first)

        val topics = AiKnowledgeEngine.offlineClassifyAndFuse(qs, listOf(board))
        assertTrue(topics.size >= 2)
        assertTrue(topics.none { it.name == "单选题" || it.name == "计算题" })

        val kgJson = String(AiKnowledgeEngine.exportKnowledgeGraphJson("通信期末知识图谱", topics, qs, listOf(board)), Charsets.UTF_8)
        val restored = AiKnowledgeEngine.parseKnowledgeGraphJson(kgJson)!!
        assertEquals("通信期末知识图谱", restored.title)
        assertEquals(qs.size, restored.questions.size)
        assertEquals(1, restored.notes.size)
        assertTrue(restored.notes.first().imageDataUri.startsWith("data:image/png;base64,"))
        assertEquals(topics.size, restored.topics.size)

        val fusedXlsx = AiKnowledgeEngine.exportFusedXlsx("通信期末", topics, qs)
        val xlsxEntries = mutableListOf<String>()
        ZipInputStream(ByteArrayInputStream(fusedXlsx)).use { zis ->
            while (true) {
                val e = zis.nextEntry ?: break
                xlsxEntries.add(e.name)
            }
        }
        assertTrue("xl/worksheets/sheet1.xml" in xlsxEntries && "xl/worksheets/sheet2.xml" in xlsxEntries)

        val fusedTsv = String(AiKnowledgeEngine.exportFusedAnkiTsv("通信期末", topics, qs), Charsets.UTF_8)
        assertTrue(fusedTsv.contains("#separator:tab") && fusedTsv.contains("答案："))

        // 验证缺省答案题目可正常导出（不会因单题缺答案中断）
        val blankAnsQ = qs.first().copy(id = "q_missing", answer = "")
        val htmlWithFallback = com.cctr.export.core.Integrity.buildExportDocumentHtml(
            listOf(blankAnsQ), AnswerVariant.WITH_ANSWERS_RED, "无答案容错导出"
        )
        assertTrue(htmlWithFallback.contains("（平台未提供参考答案）"))
        val htmlBlankPaper = com.cctr.export.core.Integrity.buildExportDocumentHtml(
            listOf(blankAnsQ), AnswerVariant.WITHOUT_ANSWERS, "空白卷"
        )
        assertTrue(htmlBlankPaper.contains("奈奎斯特"))
    }
}
