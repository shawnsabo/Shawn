package com.cctr.export.core

enum class AnswerVariant(val key: String, val label: String) {
    WITH_ANSWERS_RED("withAnswersRed", "红标答案"),
    WITH_ANSWERS_PLAIN("withAnswersPlain", "纯答案"),
    WITHOUT_ANSWERS("withoutAnswers", "无答案")
}

enum class ExportFormat(val label: String, val subtitle: String, val ext: String, val mimeType: String) {
    MERGED_PDF("合并单个 PDF", "A4 无损排版 · 跨页不截断", "pdf", "application/pdf"),
    CATEGORIZED_ZIP("分类打包 ZIP", "学科/章节/题型 + 校验清单", "zip", "application/zip"),
    EXCEL_XLSX("刷题 Excel (.xlsx)", "适配考试宝 / 磨题帮导入", "xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ANKI_TSV("Anki 记忆卡 (.tsv)", "直接导入 Anki 卡片", "tsv", "text/tab-separated-values"),
    MARKDOWN_MD("Markdown (.md)", "Notion / Obsidian 笔记", "md", "text/markdown"),
    STANDARD_JSON("标准 JSON (.json)", "完整结构无损归档", "json", "application/json")
}

enum class FusedLayoutMode(val key: String, val label: String, val desc: String) {
    INLINE("inline", "讲练一体", "考点精要后紧接真题与红标解析"),
    COMPACT_ANSWERS_END("compact_answers_end", "题答分离（先刷后对）", "真题不带答案，每章末尾集中核对"),
    SPLIT("split", "上下分卷（纯考点+题库）", "前卷纯背诵精要，后卷完整真题汇编")
}

enum class AiScenarioPreset(val key: String, val badge: String, val role: String, val instruction: String) {
    STANDARD(
        "standard",
        "🎯 考点精讲 + 真题",
        "你是一位严谨的高校金牌讲师与考前辅导专家",
        "提炼核心原理、解题抓手与高频避坑指南，将每道真题精准归入对应考点。"
    ),
    SPRINT(
        "sprint",
        "🔥 考前急救冲刺",
        "你是一位擅长考前两小时突击提分的押题教练",
        "剔除冗长推导，直接给出必背结论、秒杀判据和考场最易丢分的陷阱。"
    ),
    FORMULA(
        "formula",
        "🧮 公式计算通解",
        "你是一位理工科公式推导与计算题满分导师",
        "重点梳理物理量符号含义、单位换算、公式适用条件与标准解题步骤。"
    ),
    FEYNMAN(
        "feynman",
        "🧠 大白话讲透",
        "你是一位擅长费曼学习法的通俗科普名师",
        "用直白生活类比讲清抽象概念，再落回标准考试表述与得分关键词。"
    )
}

data class PracticeItem(
    val id: Int,
    val courseId: String,
    val practiseId: String,
    val teacherId: String,
    val lessonName: String,
    val practiceName: String,
    val teacherName: String,
    val finishTime: String,
    val questionCount: Int? = null
)

data class ChapterItem(
    val id: String,
    val courseId: String,
    val name: String
)

data class QuestionTypeItem(
    val questionTypeId: String,
    val id: String,
    val name: String
)

data class QuestionOption(
    val isTrue: Boolean,
    val html: String
)

data class QuestionItem(
    val id: String,
    val questionType: String,
    val subjectHtml: String,
    val answer: String,
    val hasOptions: Boolean,
    val options: List<QuestionOption>,
    val subjectName: String = "未分类学科",
    val chapterName: String = "未分类章节",
    val analysisHtml: String = "",
    val isChoice: Boolean = false
)

data class ExportedFileEntry(
    val name: String,
    val path: String,
    val sizeBytes: Long,
    val createdAt: String,
    val questionCount: Int,
    val format: ExportFormat
)

data class MobileNoteItem(
    val id: String,
    val title: String,
    val sourceType: String, // "md", "txt", "docx", "pdf", "image"
    val rawText: String = "",
    val imageDataUri: String = "",
    val ocrSummary: String = "",
    val formulas: List<String> = emptyList(),
    val keyPoints: List<String> = emptyList(),
    val suggestedTopic: String = ""
)

data class MobileKnowledgeTopic(
    val id: String,
    val name: String,
    val importance: String = "核心高频",
    val summaryMd: String = "",
    val formulas: List<String> = emptyList(),
    val noteIds: List<String> = emptyList(),
    val questionIds: List<String> = emptyList()
)

data class PreprocessSummary(
    val questionCount: Int = 0,
    val nearDuplicateCount: Int = 0,
    val noteCount: Int = 0,
    val imageNoteCount: Int = 0,
    val formulaCount: Int = 0,
    val keyPhrases: List<String> = emptyList(),
    val summaryLine: String = "等待导入题库或课堂笔记/板书照片"
)

data class MobileAiConfig(
    val presetKey: String = "lan_zhijuan",
    val baseUrl: String = "http://192.168.1.100:11434/v1",
    val apiKey: String = "",
    val modelName: String = "qwen3_1.7b"
)
