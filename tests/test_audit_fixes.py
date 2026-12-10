"""Regression tests for engineering audit bug fixes and modular UI integrity."""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from cctr_export.core import database as db
from cctr_export.core import kernels
from cctr_export.core.api import CCTRClient
from cctr_export.core.formats import export_questions_to_xlsx
from cctr_export.core.models import Option, Practice, Question


def test_database_scrubs_passwords_recovers_stale_and_cleans_snapshot(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    db.init_db()

    # 1. add_task must never persist plaintext passwords
    tid = db.add_task(
        "u101441",
        "student1",
        "SuperSecretPassword123!",
        db.ExportType.PDF,
        [{"practice": "{}"}],
        auth_key="tok",
    )
    t = db.get_task(tid)
    assert t is not None
    assert t.password == ""

    # 2. Simulate legacy DB row with plaintext password + stuck processing state
    conn = sqlite3.connect(str(tmp_path / ".cctr_export" / "tasks.db"))
    conn.execute("UPDATE tasks SET password='legacy_leak', status='processing' WHERE id=?", (tid,))
    conn.commit()
    conn.close()

    snap_dir = tmp_path / ".cctr_export" / "task_questions"
    snap_dir.mkdir(parents=True, exist_ok=True)
    snap_file = snap_dir / f"{tid}.json"
    snap_file.write_text('{"questions": []}', encoding="utf-8")

    # Re-running init_db must scrub password and mark interrupted processing task as failed
    db.init_db()
    t2 = db.get_task(tid)
    assert t2 is not None
    assert t2.password == ""
    assert t2.status == db.TaskStatus.FAILED
    logs = db.get_logs(tid)
    assert any("异常中断" in row["message"] for row in logs)

    # 3. delete_task must also remove question snapshot file
    db.delete_task(tid)
    assert not snap_file.exists()


def test_kernels_save_settings_concurrent_atomic(monkeypatch, tmp_path: Path):
    sfile = tmp_path / ".cctr_export" / "settings.json"
    monkeypatch.setattr(kernels, "SETTINGS_FILE", sfile)

    errors: list[Exception] = []

    def worker(i: int):
        try:
            for j in range(10):
                kernels.save_settings({f"k_{i}_{j}": j})
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()

    assert not errors
    loaded = json.loads(sfile.read_text(encoding="utf-8"))
    for i in range(8):
        for j in range(10):
            assert loaded[f"k_{i}_{j}"] == j


def test_api_single_split_short_count_raises(monkeypatch):
    c = CCTRClient("u1", "user", "pw")
    c.key = "k"
    p = Practice(id=1, courseid="10", practise_id="20", teacher_id="30", lesson_name="L", practice_name="P", teacher_name="", finish_time="", question_count=10)

    monkeypatch.setattr(c, "get_chapter_and_question_type", lambda _p: ([], []))
    # Only 2 items returned while split advertises 4 ids in 1 split chunk
    monkeypatch.setattr(
        c,
        "_fetch_question_page_raw",
        lambda *_a, **_kw: ([{"questionid": "1"}, {"questionid": "2"}], ["1,2,3,4"], 4),
    )

    with pytest.raises(RuntimeError, match="分页"):
        c.query_questions(p, practiced=False)


def test_dropped_files_worker_workspace_mode(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    from cctr_export.ui.studio_web import _DroppedFilesWorker

    qs = [
        Question(
            id="q1",
            question_type="单选题",
            subject_html="<p>测试题</p>",
            answer="A",
            has_options=True,
            options=[Option(True, "正确"), Option(False, "错误")],
            subject_name="测试课程",
            chapter_name="第一章",
            is_choice=True,
        )
    ]
    xlsx = export_questions_to_xlsx(qs, tmp_path / "demo.xlsx", title="测试课程")
    worker = _DroppedFilesWorker([str(xlsx)], "workspace")
    results: list[tuple[str, object]] = []
    worker.done.connect(lambda z, res: results.append((z, res)))
    worker.run()

    assert len(results) == 1
    zone, payload = results[0]
    assert zone == "workspace"
    assert isinstance(payload, dict) and payload["ok"] is True
    assert isinstance(payload["practices"][0], dict)
    assert "json" in payload["practices"][0]


def test_modular_ui_ids_bridge_and_no_inline_escaped_onclick():
    web_dir = Path("cctr_export/ui/web")
    html = (web_dir / "index.html").read_text(encoding="utf-8")
    css = (web_dir / "styles.css").read_text(encoding="utf-8")
    js = (web_dir / "app.js").read_text(encoding="utf-8")
    py = Path("cctr_export/ui/studio_web.py").read_text(encoding="utf-8")

    assert len(css) > 2000 and len(js) > 3000
    assert "./styles.css" in html and "./app.js" in html

    ids_in_dom = set(re.findall(r'\bid="([^"]+)"', html))
    qs_calls = set(re.findall(r"qs\(['\"]([^'\"]+)['\"]\)", js))
    assert qs_calls - ids_in_dom == set()

    slots = set(re.findall(r"@Slot\([^)]*\)\s+def\s+(\w+)", py))
    signals = set(re.findall(r"^\s+(\w+)\s*=\s*Signal\(", py, re.M))
    bridge_calls = set(re.findall(r"\bStore\.bridge\.(\w+)", js)) - {"bridge"}
    # Also verify b.<method> inside QWebChannel block maps cleanly
    qwc_block = js.split("const b = channel.objects.cctrBridge;", 1)[1]
    qwc_calls = {m for m in re.findall(r"\bb\.(\w+)", qwc_block) if m not in ("classList", "dataset")}
    assert (bridge_calls | qwc_calls) - slots - signals == set()

    # Zero dangerous inline onclick="... '${escapeHtml(...)}' ..."
    assert not re.search(r"onclick=\"[^\"]*'\\$\\{escapeHtml", html + js)


def test_no_host_os_dlls_or_win11_tar_xz_in_packaging():
    spec = Path("CCTRCloudExportDesktop.spec").read_text(encoding="utf-8")
    setup_cs = Path("desktop/installer/SetupApp.cs").read_text(encoding="utf-8")
    build_ps1 = Path("desktop/build_installer.ps1").read_text(encoding="utf-8")

    # 1. Spec 绝不可打包宿主机 C:\Windows\System32 下的 d3dcompiler_47.dll 等系统耦合组件
    spec_code = "\n".join(ln for ln in spec.splitlines() if not ln.lstrip().startswith("#"))
    assert r"System32\d3dcompiler_47.dll" not in spec_code
    assert "FATAL: Forbidden host OS binary" in spec_code

    # 2. 安装器绝不可依赖 Win11 专属 tar.exe + xz 解压，必须使用 .NET 原生 ZipArchive 内存流解压
    assert "tar.exe" not in setup_cs and ".tar.xz" not in setup_cs
    assert "ZipArchive" in setup_cs and "ExtractZipPayload" in setup_cs
    assert "app.zip" in build_ps1 and "System.IO.Compression.dll" in build_ps1


def test_parse_question_missing_answer_and_alternate_fields_do_not_abort():
    import base64
    import gzip
    from cctr_export.core.api import CCTRClient
    from cctr_export.core.integrity import build_export_document_html
    from cctr_export.core.models import Practice

    def _enc(text: str) -> str:
        return base64.b64encode(gzip.compress(text.encode("utf-8"))).decode("ascii")

    client = CCTRClient("u1", "2024", "pw")
    practice = Practice(
        id=99, courseid="10", practise_id="20", teacher_id="30",
        lesson_name="信号与系统", practice_name="第一讲练习", teacher_name="张老师", finish_time="",
    )

    # 1) 完全未提供答案的主观题/未作答题 -> 不再中止整批导出，自动填入占位提示并记录 ID
    q_missing = client._parse_question(
        {
            "questionid": "85703381",
            "questiontypeid": "4",
            "questiontypename": "简答题",
            "subjecthtml_svg": _enc("<p>请说明采样定理的物理意义。</p>"),
            "answerhtml_svg": _enc("<p>&nbsp;</p>"),  # 仅空白占位富文本
            "answer": "",
            "options": [],
        },
        practice, {}, {"4": "简答题"},
    )
    assert q_missing.answer == "（平台未提供参考答案）"
    assert "85703381" in client.last_missing_answer_ids

    # 2) 单选题 answerhtml_svg 仅含空白、istrue="true" 且答案在 rightanswer -> 正常提取
    q_choice = client._parse_question(
        {
            "questionid": "85703382",
            "questiontypeid": "1",
            "questiontypename": "单选题",
            "subjecthtml_svg": _enc("<p>1+1=?</p>"),
            "answerhtml_svg": _enc("<p><br></p>"),
            "options": [
                {"questionoptionhtml_svg": _enc("<p>1</p>"), "istrue": False},
                {"questionoptionhtml_svg": _enc("<p>2</p>"), "istrue": "true"},
            ],
        },
        practice, {}, {"1": "单选题"},
    )
    assert q_choice.answer == "B"

    # 3) 判断题非选择题：仅提取 istrue=1 的正确选项，而非拼合全部选项
    q_judge = client._parse_question(
        {
            "questionid": "85703383",
            "questiontypeid": "3",
            "questiontypename": "判断题",
            "subjecthtml_svg": _enc("<p>周期信号的频谱是离散的。</p>"),
            "options": [
                {"questionoptionhtml_svg": _enc("<p>正确</p>"), "istrue": "1"},
                {"questionoptionhtml_svg": _enc("<p>错误</p>"), "istrue": "0"},
            ],
        },
        practice, {}, {"3": "判断题"},
    )
    assert "正确" in q_judge.answer and "错误" not in q_judge.answer

    # 4) 空答案导入题也可安全构建 PDF HTML
    q_empty = q_missing
    q_empty.answer = ""
    html_with_ans = build_export_document_html([q_empty], variant="withAnswersRed")
    assert "（平台未提供参考答案）" in html_with_ans
    html_blank = build_export_document_html([q_empty], variant="withoutAnswers")
    assert "请说明采样定理的物理意义" in html_blank


def test_installer_and_uninstaller_static_safety_guards():
    root = Path(__file__).resolve().parents[1]
    setup_cs = (root / "desktop" / "installer" / "SetupApp.cs").read_text(encoding="utf-8")
    uninstall_cs = (root / "desktop" / "installer" / "UninstallApp.cs").read_text(encoding="utf-8")

    # SetupApp must isolate unsafe/dirty roots into ZhiJuanStudio and emit install_manifest.txt
    assert "IsProtectedOrUnsafeRoot" in setup_cs
    assert "ResolveSafeInstallDir" in setup_cs
    assert "ZhiJuanStudio" in setup_cs
    assert "install_manifest.txt" in setup_cs

    # UninstallApp must NEVER run recursive shell deletion (rmdir /s or rmdir /q)
    assert not re.search(r"\brmdir\s+/s", uninstall_cs, flags=re.IGNORECASE)
    assert "install_manifest.txt" in uninstall_cs
    assert "IsProtectedOrUnsafeRoot" in uninstall_cs
    assert "base_library.zip" in uninstall_cs


def _snapshot_uninstall_reg():
    if sys.platform != "win32":
        return None
    import winreg

    subkey = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\CCTRCloudExport"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as k:
            vals = {}
            idx = 0
            while True:
                try:
                    name, val, vtype = winreg.EnumValue(k, idx)
                    vals[name] = (val, vtype)
                    idx += 1
                except OSError:
                    break
            return vals
    except FileNotFoundError:
        return None


def _restore_uninstall_reg(snapshot):
    if sys.platform != "win32":
        return
    import winreg

    subkey = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\CCTRCloudExport"
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, subkey)
    except OSError:
        pass
    if snapshot:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, subkey) as k:
            for name, (val, vtype) in snapshot.items():
                winreg.SetValueEx(k, name, 0, vtype, val)


def test_setup_isolates_dirty_dir_and_uninstall_preserves_user_files(tmp_path: Path):
    if sys.platform != "win32":
        pytest.skip("Windows installer test")
    root = Path(__file__).resolve().parents[1]
    setup_exe = root / "成品" / "CCTRCloudExportSetup.exe"
    if not setup_exe.exists():
        pytest.skip("Setup executable not built")

    reg_backup = _snapshot_uninstall_reg()
    try:
        dirty_root = tmp_path / "SimulatedDesktop"
        dirty_root.mkdir()
        precious_doc = dirty_root / "重要论文.docx"
        precious_doc.write_text("keep-thesis", encoding="utf-8")
        precious_sub = dirty_root / "个人文件夹" / "笔记.txt"
        precious_sub.parent.mkdir()
        precious_sub.write_text("keep-notes", encoding="utf-8")

        res = subprocess.run(
            [str(setup_exe), "--quiet", "--no-launch", f"--dir={dirty_root}"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert res.returncode == 0, res.stderr

        # Dirty directory must NOT receive raw app files; installer must isolate into ZhiJuanStudio
        assert not (dirty_root / "Uninstall.exe").exists()
        assert not (dirty_root / "CCTRCloudExportDesktop.exe").exists()
        isolated_dir = dirty_root / "ZhiJuanStudio"
        assert (isolated_dir / "CCTRCloudExportDesktop.exe").is_file()
        assert (isolated_dir / "Uninstall.exe").is_file()
        assert (isolated_dir / "install_manifest.txt").is_file()
        assert (isolated_dir / "_internal" / "base_library.zip").is_file()

        # Copy Uninstall.exe to a manifest-less directory to verify legacy fallback safety too
        legacy_dir = tmp_path / "LegacyDir"
        legacy_dir.mkdir()
        shutil.copy2(isolated_dir / "Uninstall.exe", legacy_dir / "Uninstall.exe")
        (legacy_dir / "CCTRCloudExportDesktop.exe").write_bytes(b"stub")
        (legacy_dir / "_internal").mkdir()
        (legacy_dir / "_internal" / "unrelated_user_asset.txt").write_text("do-not-delete", encoding="utf-8")
        legacy_user_file = legacy_dir / "桌面工作表.xlsx"
        legacy_user_file.write_text("keep-excel", encoding="utf-8")

        # Also drop a user file inside the isolated app folder before uninstalling
        user_inside_app = isolated_dir / "用户导出试卷.pdf"
        user_inside_app.write_bytes(b"%PDF-keep")

        un1 = subprocess.run(
            [str(isolated_dir / "Uninstall.exe"), "--quiet"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert un1.returncode == 0

        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and (isolated_dir / "Uninstall.exe").exists():
            time.sleep(0.25)

        assert not (isolated_dir / "Uninstall.exe").exists()
        assert not (isolated_dir / "CCTRCloudExportDesktop.exe").exists()
        assert not (isolated_dir / "install_manifest.txt").exists()
        assert not (isolated_dir / "_internal").exists()
        assert user_inside_app.read_bytes() == b"%PDF-keep"
        assert precious_doc.read_text(encoding="utf-8") == "keep-thesis"
        assert precious_sub.read_text(encoding="utf-8") == "keep-notes"

        un2 = subprocess.run(
            [str(legacy_dir / "Uninstall.exe"), "--quiet"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert un2.returncode == 0

        deadline2 = time.monotonic() + 10.0
        while time.monotonic() < deadline2 and (legacy_dir / "Uninstall.exe").exists():
            time.sleep(0.25)

        assert not (legacy_dir / "Uninstall.exe").exists()
        assert not (legacy_dir / "CCTRCloudExportDesktop.exe").exists()
        assert legacy_user_file.read_text(encoding="utf-8") == "keep-excel"
        assert (legacy_dir / "_internal" / "unrelated_user_asset.txt").read_text(encoding="utf-8") == "do-not-delete"
    finally:
        _restore_uninstall_reg(reg_backup)


def test_sprint1_4_formats_and_version_and_security_regressions(tmp_path: Path):
    import zipfile
    import pytest
    import cctr_export
    from cctr_export.core.database import ExportType, init_db, get_task, delete_task, record_completed_export
    from cctr_export.core.formats import (
        export_questions_to_anki_tsv,
        export_questions_to_docx,
        export_questions_to_xlsx,
        save_local_bank,
    )
    from cctr_export.core.models import Option, Question
    from cctr_export.plugins import list_registered_plugins
    from cctr_export.plugins.ai_knowledge import (
        KnowledgeTopic,
        KnowledgeWorkspace,
        export_knowledge_to_interactive_html,
        export_knowledge_to_xlsx,
    )

    assert cctr_export.__version__ == "5.5.0"
    assert list_registered_plugins()[0]["version"] == "5.5.0"

    with pytest.raises(ValueError):
        save_local_bank("evil", "test", [Question(id="1", question_type="单选题", subject_html="<p>Q</p>", answer="A", has_options=True, options=[Option(True, "opt")], is_choice=True)], bank_id="../evil")

    qs = [
        Question(
            id="q'quote\"1",
            question_type="单选题",
            subject_html="<p>测试 <img src=\"javascript:alert(1)\" onerror=\"alert(1)\"> x &lt; y</p>",
            answer="A",
            has_options=True,
            options=[Option(True, "选A"), Option(False, "选B"), Option(False, "C"), Option(False, "D"), Option(False, "E")],
            subject_name="高数",
            chapter_name="第一章",
            analysis_html="<p>解析秘密</p>",
            is_choice=True,
        )
    ]

    xlsx_p = export_questions_to_xlsx(qs, tmp_path / "out.xlsx", variant="withoutAnswers", title="高数")
    with zipfile.ZipFile(xlsx_p) as zf:
        assert "xl/_rels/workbook.xml.rels" in zf.namelist()
        sheet = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
        assert "解析秘密" not in sheet

    docx_p = export_questions_to_docx(qs, tmp_path / "out.docx", variant="withoutAnswers", title="高数")
    with zipfile.ZipFile(docx_p) as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        assert "解析秘密" not in doc_xml
        assert "【答案】" not in doc_xml

    tsv_p = export_questions_to_anki_tsv(qs, tmp_path / "out.tsv", title="Deck\t1", variant="withoutAnswers")
    tsv_txt = tsv_p.read_text(encoding="utf-8")
    assert "javascript:" not in tsv_txt and "onerror=" not in tsv_txt
    assert "解析秘密" not in tsv_txt

    ws = KnowledgeWorkspace(
        title="单引号与双表测试",
        questions=qs,
        topics=[KnowledgeTopic(id="tp1", name="考点1", question_ids=["q'quote\"1"])],
    )
    k_xlsx = export_knowledge_to_xlsx(ws, tmp_path / "k.xlsx", variant="withoutAnswers")
    with zipfile.ZipFile(k_xlsx) as zf:
        assert "xl/_rels/workbook.xml.rels" in zf.namelist()

    k_html = export_knowledge_to_interactive_html(ws, tmp_path / "quiz.html")
    html_txt = k_html.read_text(encoding="utf-8")
    assert "data-qid=" in html_txt
    assert "q&#39;quote&quot;1" in html_txt or "q\\'quote" in html_txt or "q'quote" in html_txt

    init_db()
    tid = record_completed_export(ExportType.DOCX, "AI 归档验证", str(docx_p), question_count=1)
    try:
        rec = get_task(tid)
        assert rec is not None
        assert rec.export_type == ExportType.DOCX
        assert rec.output_path == str(docx_p)
    finally:
        delete_task(tid)




