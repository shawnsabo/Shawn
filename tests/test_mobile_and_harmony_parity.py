"""Android (Jetpack Compose + HarmonyOS 4 EasyGo) & HarmonyOS NEXT (Stage / ArkTS) v6.0 跨端完整性测试"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_android_v55_brand_adaptive_icons_easygo_and_sync_extractor():
    and_root = ROOT / "android" / "app"
    gradle = (and_root / "build.gradle.kts").read_text(encoding="utf-8")
    assert 'versionName = "6.0.1"' in gradle

    strings_xml = (and_root / "src/main/res/values/strings.xml").read_text(encoding="utf-8")
    assert "知卷 · AI 备考工坊" in strings_xml

    manifest = (and_root / "src/main/AndroidManifest.xml").read_text(encoding="utf-8")
    assert "@mipmap/ic_launcher" in manifest
    assert "EasyGoClient" in manifest
    assert 'android:hardwareAccelerated="true"' in manifest
    assert 'android:largeHeap="true"' in manifest
    assert 'android:name=".CctrApplication"' in manifest
    assert "FOREGROUND_SERVICE_DATA_SYNC" in manifest
    assert "ExportForegroundService" in manifest
    assert (and_root / "src/main/java/com/cctr/export/CctrApplication.kt").is_file()
    assert (and_root / "src/main/java/com/cctr/export/core/NativePdfRenderer.kt").is_file()
    assert (and_root / "src/main/java/com/cctr/export/core/ExportForegroundService.kt").is_file()
    assert (and_root / "src/main/java/com/cctr/export/core/ExportTaskManager.kt").is_file()
    assert (and_root / "src/main/java/com/cctr/export/core/ExportCheckpointStore.kt").is_file()
    assert (and_root / "src/main/java/com/cctr/export/core/MobileResourceReclaimer.kt").is_file()
    fgs_txt = (and_root / "src/main/java/com/cctr/export/core/ExportForegroundService.kt").read_text(encoding="utf-8")
    assert "START_REDELIVER_INTENT" in fgs_txt and "onTaskRemoved" in fgs_txt

    easygo = json.loads((and_root / "src/main/assets/easygo.json").read_text(encoding="utf-8"))
    assert easygo["client"] == "com.cctr.export"

    for density in ("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi"):
        ic = and_root / f"src/main/res/mipmap-{density}/ic_launcher.png"
        assert ic.is_file() and ic.stat().st_size > 1000

    assert (and_root / "src/main/res/mipmap-anydpi-v26/ic_launcher.xml").is_file()
    assert (and_root / "src/main/java/com/cctr/export/core/AiKnowledgeEngine.kt").is_file()
    assert (and_root / "src/main/java/com/cctr/export/ui/AiStudioScreen.kt").is_file()

    wpe = (and_root / "src/main/java/com/cctr/export/core/WebPlatformExtractor.kt").read_text(encoding="utf-8")
    assert '"zhihuishu"' in wpe and '"icourse163"' in wpe
    assert "(async function()" not in wpe


def test_harmonyos_next_stage_manifests_layered_icons_and_strict_arkts():
    hm = ROOT / "harmonyos"
    manifest_paths = [
        hm / "build-profile.json5",
        hm / "oh-package.json5",
        hm / "hvigor/hvigor-config.json5",
        hm / "AppScope/app.json5",
        hm / "AppScope/resources/base/element/string.json",
        hm / "entry/build-profile.json5",
        hm / "entry/oh-package.json5",
        hm / "entry/src/main/module.json5",
        hm / "entry/src/main/resources/base/profile/main_pages.json",
        hm / "entry/src/main/resources/base/media/layered_image.json",
        hm / "entry/src/main/resources/base/element/string.json",
        hm / "entry/src/main/resources/base/element/color.json",
    ]
    for mp in manifest_paths:
        assert mp.is_file(), f"Missing HarmonyOS manifest: {mp}"
        data = json.loads(mp.read_text(encoding="utf-8"))
        assert isinstance(data, dict)

    app_cfg = json.loads((hm / "AppScope/app.json5").read_text(encoding="utf-8"))["app"]
    assert app_cfg["bundleName"] == "com.zhijuan.studio.hm"
    assert app_cfg["versionName"] == "6.0.0"

    mod_cfg = json.loads((hm / "entry/src/main/module.json5").read_text(encoding="utf-8"))["module"]
    assert set(mod_cfg["deviceTypes"]) == {"phone", "tablet", "2in1"}

    for icon_file in ("app_icon.png", "foreground.png", "background.png"):
        p = hm / "entry/src/main/resources/base/media" / icon_file
        assert p.is_file() and p.stat().st_size > 5000

    ets_files = sorted((hm / "entry/src/main/ets").rglob("*.ets"))
    assert len(ets_files) >= 9
    for ef in ets_files:
        raw = ef.read_text(encoding="utf-8")
        no_comments = re.sub(r"//.*|/\*[\s\S]*?\*/", "", raw)
        assert not re.search(r"\bany\b", no_comments), f"ArkTS forbidden 'any' in {ef.name}"
        assert not re.search(r"\bvar\b", no_comments), f"ArkTS forbidden 'var' in {ef.name}"
        assert not re.search(r"\beval\s*\(", no_comments), f"ArkTS forbidden 'eval' in {ef.name}"

    # 验证 HarmonyOS NEXT UI 全功能闭环（多选确认 / 开放题自评 / 在线编辑 / 图谱导入导出）
    index_ets = (hm / "entry/src/main/ets/pages/Index.ets").read_text(encoding="utf-8")
    for kw in ("确认多选答案", "✅ 我答对了", "❌ 记入待复习", "editingTopic", "新增考点", "exportFusedXlsx", "exportKnowledgeGraphJson"):
        assert kw in index_ets, f"Missing ArkTS UI parity element: {kw}"

    # 验证 Android Step 2 直达 AI 与 ViewModel 无损图谱恢复
    and_src = ROOT / "android/app/src/main/java/com/cctr/export"
    assert "✨ AI 备考" in (and_src / "ui/MainScreen.kt").read_text(encoding="utf-8")
    vm_txt = (and_src / "ui/MainViewModel.kt").read_text(encoding="utf-8")
    assert "parseKnowledgeGraphJson" in vm_txt and "exportFusedXlsx" in vm_txt
    assert 'exportAiBundle("xlsx")' in (and_src / "ui/AiStudioScreen.kt").read_text(encoding="utf-8")


def test_harmonyos_deflated_ooxml_import_and_knowledge_graph_live(tmp_path: Path):
    import shutil
    import subprocess
    import zipfile
    from cctr_export.core.formats import export_questions_to_xlsx
    from cctr_export.core.models import Option, Question

    node = shutil.which("node") or r"C:\Users\shawn\AppData\Local\mise\installs\node\22.23.0\node.exe"
    if not Path(node).exists():
        return

    qs = [
        Question(id="h1", question_type="单选题", subject_html="<p>奈奎斯特采样频率 f_s >= 2f_m。</p>", answer="A", has_options=True, options=[Option(True, "2f_m"), Option(False, "f_m")], subject_name="信号", chapter_name="", is_choice=True),
        Question(id="h2", question_type="单选题", subject_html="<p>香农信道容量公式 C = B log2(1+S/N)。</p>", answer="B", has_options=True, options=[Option(False, "B"), Option(True, "B log2(1+S/N)")], subject_name="信号", chapter_name="", is_choice=True),
        Question(id="h3", question_type="单选题", subject_html="<p>傅里叶变换时域卷积等于频域乘积。</p>", answer="A", has_options=True, options=[Option(True, "频域乘积"), Option(False, "频域相减")], subject_name="信号", chapter_name="", is_choice=True),
    ]
    xlsx_p = export_questions_to_xlsx(qs, tmp_path / "bank_deflated.xlsx", title="通信测试")
    docx_p = tmp_path / "note.docx"
    with zipfile.ZipFile(docx_p, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t># 采样重点</w:t></w:r></w:p><w:p><w:r><w:t>fs >= 2fm</w:t></w:r></w:p></w:body></w:document>')

    stage = tmp_path / "hm_stage"
    stage.mkdir()
    hm_core = ROOT / "harmonyos/entry/src/main/ets/core"
    for name in ("Models.ets", "Integrity.ets", "FormatConverter.ets", "AiKnowledgeEngine.ets"):
        src = (hm_core / name).read_text(encoding="utf-8")
        src = re.sub(r"from '\./([^']+)'", r"from './\1.mts'", src)
        (stage / f"{name[:-4]}.mts").write_text(src, encoding="utf-8")

    runner = stage / "verify.mts"
    runner.write_text(
        f"""
import * as fs from 'node:fs';
import assert from 'node:assert/strict';
import {{ FormatConverter }} from './FormatConverter.mts';
import {{ AiKnowledgeEngine }} from './AiKnowledgeEngine.mts';
import {{ Integrity }} from './Integrity.mts';

const rXlsx = FormatConverter.importFromBytes('bank_deflated.xlsx', new Uint8Array(fs.readFileSync({json.dumps(str(xlsx_p))})));
assert.equal(rXlsx.questions.length, 3);
const noteDocx = AiKnowledgeEngine.importNoteFromBytes('note.docx', new Uint8Array(fs.readFileSync({json.dumps(str(docx_p))})));
assert.ok(noteDocx.rawText.includes('fs >= 2fm'));
const topics = AiKnowledgeEngine.offlineClassifyAndFuse(rXlsx.questions, [noteDocx]);
const kg = AiKnowledgeEngine.exportKnowledgeGraphJson('通信', topics, rXlsx.questions, [noteDocx]);
const restored = AiKnowledgeEngine.parseKnowledgeGraphJson(Integrity.bytesToUtf8(kg));
assert.ok(restored !== null && restored.questions.length === 3 && restored.notes.length === 1);
const dualXlsx = AiKnowledgeEngine.exportFusedXlsx('通信', topics, rXlsx.questions);
const entries = FormatConverter.readZipEntries(dualXlsx);
assert.ok(entries.has('xl/worksheets/sheet1.xml') && entries.has('xl/worksheets/sheet2.xml'));
""",
        encoding="utf-8",
    )
    proc = subprocess.run([node, "--experimental-strip-types", str(runner)], capture_output=True, text=True)
    assert proc.returncode == 0, f"Node 22 verification failed:\n{proc.stderr}\n{proc.stdout}"


def test_harmonyos_sprint4_parity_and_runtime_guards(tmp_path: Path):
    import gzip
    import shutil
    import subprocess
    from cctr_export.core.models import Option, Question

    hm_root = ROOT / "harmonyos/entry/src/main/ets"
    cctr_ets = (hm_root / "core/CctrApiClient.ets").read_text(encoding="utf-8")
    assert "'client': 'web'" in cctr_ets
    assert "'schoolid': schoolId" in cctr_ets
    assert "act=studentpracticeapi&op=getPractiseCourseList" in cctr_ets
    assert "act=studentpracticeapi&op=getStudentPractiseQuestionList" in cctr_ets
    assert "FormatConverter.gunzipBytes" in cctr_ets
    assert "Integrity.sniffImageMime" in cctr_ets

    index_ets = (hm_root / "pages/Index.ets").read_text(encoding="utf-8")
    assert "onBackPress(): boolean" in index_ets
    assert "persistWorkspace()" in index_ets
    assert ".fileAccess(false)" in index_ets
    assert "loadDemoSampleQuestions" in index_ets

    entry_ets = (hm_root / "entryability/EntryAbility.ets").read_text(encoding="utf-8")
    assert "onConfigurationUpdate" in entry_ets and "sysDarkMode" in entry_ets

    node = shutil.which("node") or r"C:\Users\shawn\AppData\Local\mise\installs\node\22.23.0\node.exe"
    if not Path(node).exists():
        return

    stage = tmp_path / "hm_s4_stage"
    stage.mkdir()
    hm_core = hm_root / "core"
    for name in ("Models.ets", "Integrity.ets", "FormatConverter.ets", "AiKnowledgeEngine.ets"):
        src = (hm_core / name).read_text(encoding="utf-8")
        src = re.sub(r"from '\./([^']+)'", r"from './\1.mts'", src)
        (stage / f"{name[:-4]}.mts").write_text(src, encoding="utf-8")

    gz_payload = gzip.compress("<p>GZIP压缩富文本公式 √2</p>".encode("utf-8"))
    runner = stage / "verify_s4.mts"
    runner.write_text(
        f"""
import assert from 'node:assert/strict';
import {{ FormatConverter }} from './FormatConverter.mts';
import {{ Integrity }} from './Integrity.mts';
import {{ AiKnowledgeEngine }} from './AiKnowledgeEngine.mts';
import {{ QuestionItem, QuestionOption, KnowledgeTopic }} from './Models.mts';

const gz = new Uint8Array({list(gz_payload)});
assert.equal(Integrity.bytesToUtf8(FormatConverter.gunzipBytes(gz)), '<p>GZIP压缩富文本公式 √2</p>');

assert.throws(() => Integrity.sanitizeRichHtml('<script>alert(1)</script>'));
const clean = Integrity.sanitizeRichHtml('<p onclick="alert(1)"><unknown>tag</unknown>ok</p>');
assert.ok(!clean.includes('onclick') && clean.includes('&lt;unknown&gt;'));

const q = new QuestionItem('q\\\'1', '单选题', '<p>题干</p>', 'A', true, [
  new QuestionOption(true, 'A1'), new QuestionOption(false, 'B1'),
  new QuestionOption(false, 'C1'), new QuestionOption(false, 'D1'),
  new QuestionOption(false, 'E1'), new QuestionOption(false, 'F1'),
], '学科', '章节', '', true);
const tsv = Integrity.bytesToUtf8(FormatConverter.exportToAnkiTsv([q], '测试', 'withoutAnswers'));
assert.ok(tsv.includes('无答案自测模式已隐藏'));

const xlsx6 = AiKnowledgeEngine.exportFusedXlsx('多选测试', [new KnowledgeTopic('tp1', '考点', '核心高频', '', [], [], ['q\\\'1'])], [q]);
const zEntries = FormatConverter.readZipEntries(xlsx6);
const sheet2 = Integrity.bytesToUtf8(zEntries.get('xl/worksheets/sheet2.xml')!);
assert.ok(sheet2.includes('选项E') && sheet2.includes('选项F') && sheet2.includes('F1'));

const notesOnly = AiKnowledgeEngine.parseKnowledgeGraphJson(JSON.stringify({{
  schema: 'cctr_ai_knowledge_v1',
  title: '纯笔记图谱',
  topics: [{{ id: 't1', name: '专题1', importance: '核心高频', summary_md: '要点' }}],
  notes: [{{ id: 'n1', title: '笔记1', source_type: 'md', raw_text: '内容' }}],
  questions: []
}}));
assert.ok(notesOnly !== null && notesOnly.notes.length === 1 && notesOnly.questions.length === 0);
""",
        encoding="utf-8",
    )
    proc = subprocess.run([node, "--experimental-strip-types", str(runner)], capture_output=True, text=True)
    assert proc.returncode == 0, f"Node 22 Sprint 4 parity failed:\n{proc.stderr}\n{proc.stdout}"

