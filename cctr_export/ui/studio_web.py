"""QWebEngineView + QWebChannel 桌面工作台桥接器（1:1 Figma Studio 视觉界面 + 本地 Python 引擎）"""
from __future__ import annotations

import base64
import copy
import ctypes
import json
import os
import subprocess
import sys
import threading
import uuid
import weakref
from pathlib import Path

from PySide6.QtCore import QEvent, QFile, QIODevice, QObject, QSize, QThread, QTimer, QUrl, Qt, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPen, QPixmap
from PySide6.QtNetwork import QNetworkProxy, QNetworkProxyFactory
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core.api import CCTRClient
from ..core.captcha_ocr import is_ocr_available, recognize_captcha
from ..core.database import (
    ExportType,
    TaskStatus,
    add_task,
    clear_all_logs,
    delete_task,
    get_all_logs,
    get_all_tasks,
    record_completed_export,
    update_task_status,
)
from ..core.exporter import init_qt_pdf_bridge
from ..core.formats import (
    get_local_bank_filters,
    html_to_plain_text,
    import_questions_from_file,
    load_local_bank_questions,
    save_local_bank,
)
from ..plugins import list_registered_plugins
from ..plugins.ai_knowledge import (
    PROMPT_SCENARIO_PRESETS,
    PROVIDER_PRESETS,
    WEB_ASSISTANT_PRESETS,
    KnowledgeTopic,
    KnowledgeWorkspace,
    ModelProfile,
    MultimodalModelClient,
    NoteItem,
    _expand_dropped_paths,
    ai_classify_and_fuse,
    analyze_note_item,
    build_workbench_handoff_pack,
    classify_and_import_dropped_paths,
    explain_question_with_ai,
    export_knowledge_bundle,
    generate_practice_variants_with_ai,
    get_handoff_dir,
    import_note_file,
    import_note_from_data_uri,
    load_ai_config,
    load_questions_from_task_snapshot,
    load_workspace_from_json,
    offline_classify_and_fuse,
    parse_external_assistant_reply,
    preprocess_workspace_materials,
    probe_local_cli_agents,
    save_ai_config,
)
from ..plugins.builtin_ai import (
    BUILTIN_MODELS,
    builtin_ai,
    download_builtin_ai,
    import_custom_gguf,
    is_model_ready,
)
from ..core.kernels import (
    KERNEL_LABELS,
    cleanup_empty_legacy_output_dirs,
    detect_all_kernels,
    download_and_install_kernel,
    get_export_dir,
    get_preferred_kernel,
    load_settings,
    save_settings,
    set_export_dir,
    set_preferred_kernel,
)
from ..core.models import ChapterType, Option, Practice, Question, QuestionType
from ..core.tasks import engine
from ..core.web_capture import (
    DETECT_PAGE_STATUS_JS,
    EXTRACT_QUESTIONS_JS,
    PLATFORM_PRESETS,
    XHR_INTERCEPT_JS,
    build_questions_from_capture,
)


def _resolve_icon_path(filename: str) -> Path | None:
    candidates = [
        Path(__file__).resolve().parent / "assets" / filename,
        Path(__file__).resolve().parent / "web" / "assets" / filename,
    ]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.extend([
            Path(meipass) / "cctr_export" / "ui" / "assets" / filename,
            Path(meipass) / "cctr_export" / "ui" / "web" / "assets" / filename,
        ])
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _build_atelier_icon() -> QIcon:
    """加载多尺寸高清「知卷 · AI 备考工坊」应用图标（含矢量降级兜底）。"""
    ico_path = _resolve_icon_path("app_icon.ico")
    png_path = _resolve_icon_path("app_icon.png")
    icon = QIcon()
    if ico_path is not None:
        icon.addFile(str(ico_path))
    if png_path is not None:
        icon.addFile(str(png_path), QSize(256, 256))
    if not icon.isNull():
        return icon

    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(QColor("#123A2E"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(4, 4, 56, 56, 14, 14)
    painter.setBrush(QColor("#FFFDF9"))
    painter.drawRoundedRect(14, 12, 30, 38, 6, 6)
    painter.setBrush(QColor("#FDE047"))
    painter.drawEllipse(36, 10, 16, 16)
    painter.end()
    return QIcon(pix)


def _resolve_web_index() -> Path:
    local = Path(__file__).resolve().parent / "web" / "index.html"
    if local.exists():
        return local
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "cctr_export" / "ui" / "web" / "index.html"
        if bundled.exists():
            return bundled
    raise FileNotFoundError("未找到桌面端前端资源 web/index.html")


def _task_artifact_path(t) -> Path | None:
    if getattr(t, "output_path", ""):
        recorded = Path(t.output_path)
        if recorded.exists():
            return recorded
    base = Path.home() / ".cctr_export" / "output"
    if t.export_type == ExportType.ZIP:
        p = base / f"task_{t.id}_categorized.zip"
    elif t.export_type == ExportType.IMG:
        p = base / f"task_{t.id}_images.zip"
    else:
        p = base / str(t.id) / "output.pdf"
    return p if p.exists() else None


def _fmt_size(p: Path | None) -> str:
    if p is None or not p.exists():
        return ""
    b = p.stat().st_size
    if b >= 1048576:
        return f"{b / 1048576:.1f} MB"
    return f"{max(1, b // 1024)} KB"


def get_saved_accounts() -> list[dict[str, str]]:
    """读取常用账号记忆（仅存学校代码与学号，绝不落盘密码）；未初始化时从历史任务去重导入。"""
    settings = load_settings()
    raw_list = settings.get("saved_accounts")
    accounts: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def _add(sch: str, usr: str):
        s, u = (sch or "").strip(), (usr or "").strip()
        if not s or not u or (s, u) in seen:
            return
        seen.add((s, u))
        accounts.append({"school": s, "username": u})

    if isinstance(raw_list, list):
        for item in raw_list:
            if isinstance(item, dict):
                _add(str(item.get("school", "")), str(item.get("username", "")))
    else:
        try:
            for t in get_all_tasks():
                _add(t.school_id, t.username)
                if len(accounts) >= 6:
                    break
            if accounts:
                save_settings({"saved_accounts": accounts})
        except Exception:
            pass
    return accounts[:6]


def remember_saved_account(school: str, username: str) -> list[dict[str, str]]:
    """置顶并持久化最近成功登录的账号（仅学校代码与学号，最多保留 6 条）。"""
    s, u = (school or "").strip(), (username or "").strip()
    if not s or not u:
        return get_saved_accounts()
    cur = [x for x in get_saved_accounts() if not (x["school"] == s and x["username"] == u)]
    updated = ([{"school": s, "username": u}] + cur)[:6]
    save_settings({"saved_accounts": updated})
    return updated


def remove_saved_account(school: str, username: str) -> list[dict[str, str]]:
    s, u = (school or "").strip(), (username or "").strip()
    updated = [x for x in get_saved_accounts() if not (x["school"] == s and x["username"] == u)]
    save_settings({"saved_accounts": updated})
    return updated


class _CaptchaWorker(QThread):
    done = Signal(str)

    def __init__(self, client: CCTRClient):
        super().__init__()
        self._client = client

    def run(self):
        try:
            ocr_ready = is_ocr_available()
            data = self._client.fetch_captcha()
            b64 = base64.b64encode(data).decode("ascii")
            # 先立刻把验证码图片推送给前端展示，再异步/连续完成 OCR（避免冷启动首帧久等）
            if not ocr_ready:
                self.done.emit(
                    json.dumps(
                        {
                            "ok": True,
                            "imageDataUri": f"data:image/png;base64,{b64}",
                            "code": "",
                            "ocrAvailable": False,
                        },
                        ensure_ascii=False,
                    )
                )
                return

            code = ""
            for attempt in range(3):
                if attempt > 0:
                    data = self._client.fetch_captcha()
                    b64 = base64.b64encode(data).decode("ascii")
                try:
                    cand = recognize_captcha(data, expected_len=4)
                except Exception:
                    cand = ""
                if len(cand) == 4:
                    code = cand
                    break
            self.done.emit(
                json.dumps(
                    {
                        "ok": True,
                        "imageDataUri": f"data:image/png;base64,{b64}",
                        "code": code,
                        "ocrAvailable": ocr_ready,
                    },
                    ensure_ascii=False,
                )
            )
        except Exception as e:
            self.done.emit(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))


class _LoginWorker(QThread):
    done = Signal(str)

    def __init__(self, client: CCTRClient, captcha: str, auto_retry_ocr: bool):
        super().__init__()
        self._client = client
        self._captcha = captcha
        self._auto_retry_ocr = auto_retry_ocr

    def run(self):
        captcha = self._captcha
        max_attempts = 3 if (self._auto_retry_ocr and is_ocr_available()) else 1
        last_err = ""
        for attempt in range(max_attempts):
            if attempt > 0:
                captcha = ""
                for _ in range(3):
                    try:
                        img = self._client.fetch_captcha()
                        cand = recognize_captcha(img, expected_len=4)
                        if len(cand) == 4:
                            captcha = cand
                            break
                    except Exception:
                        pass
                if len(captcha) != 4:
                    break
            try:
                self._client.login(captcha=captcha)
                practices = self._client.get_practice_list()
                payload = [
                    {
                        "id": p.id,
                        "courseid": p.courseid,
                        "practise_id": p.practise_id,
                        "teacher_id": p.teacher_id,
                        "lesson_name": p.lesson_name,
                        "practice_name": p.practice_name,
                        "teacher_name": p.teacher_name,
                        "finish_time": p.finish_time,
                        "question_count": p.question_count,
                        "json": p.to_json(),
                    }
                    for p in practices
                ]
                self.done.emit(json.dumps({"ok": True, "practices": payload}, ensure_ascii=False))
                return
            except Exception as e:
                last_err = str(e)
                if "验证码" not in last_err:
                    break
        self.done.emit(json.dumps({"ok": False, "error": last_err or "登录失败"}, ensure_ascii=False))


def _practice_payload(p: Practice) -> dict:
    return {
        "id": p.id,
        "courseid": p.courseid,
        "practise_id": p.practise_id,
        "teacher_id": p.teacher_id,
        "lesson_name": p.lesson_name,
        "practice_name": p.practice_name,
        "teacher_name": p.teacher_name,
        "finish_time": p.finish_time,
        "question_count": p.question_count,
        "json": p.to_json(),
    }


class _FilterWorker(QThread):
    done = Signal(str)

    def __init__(self, client: CCTRClient | None, practice: Practice):
        super().__init__()
        self._client = client
        self._practice = practice
        self._practice_id = str(practice.id)

    def run(self):
        try:
            if self._practice.courseid == "__local_bank__":
                chapters, qtypes = get_local_bank_filters(self._practice.practise_id)
            else:
                if self._client is None:
                    raise RuntimeError("请先登录融智云考")
                chapters, qtypes = self._client.get_chapter_and_question_type(self._practice)
            self.done.emit(
                json.dumps(
                    {
                        "ok": True,
                        "practiceId": self._practice_id,
                        "chapters": [c.to_dict() for c in chapters],
                        "question_types": [q.to_dict() for q in qtypes],
                    },
                    ensure_ascii=False,
                )
            )
        except Exception as e:
            self.done.emit(json.dumps({"ok": False, "practiceId": self._practice_id, "chapters": [], "question_types": [], "error": str(e)}, ensure_ascii=False))


class _ImportFilesWorker(QThread):
    done = Signal(str)

    def __init__(self, file_paths: list[str]):
        super().__init__()
        self._file_paths = file_paths

    def run(self):
        loaded: list[dict] = []
        errors: list[str] = []
        for fp in self._file_paths:
            try:
                title, qs = import_questions_from_file(fp)
                src = f"本地导入 ({Path(fp).suffix.lstrip('.').upper()})"
                p = save_local_bank(title=title, source_label=src, questions=qs)
                loaded.append(_practice_payload(p))
            except Exception as e:
                errors.append(f"{Path(fp).name}: {e}")
        self.done.emit(json.dumps({"ok": bool(loaded), "practices": loaded, "errors": errors}, ensure_ascii=False))


class _CaptureDecryptWorker(QThread):
    done = Signal(str)

    def __init__(self, raw_json: str):
        super().__init__()
        self._raw_json = raw_json

    def run(self):
        try:
            payload = json.loads(self._raw_json)
            title, qs = build_questions_from_capture(payload)
            src = str(payload.get("sourceLabel") or payload.get("platform") or "网页捕获")
            p = save_local_bank(title=title, source_label=src, questions=qs)
            self.done.emit(json.dumps({
                "ok": True,
                "practice": _practice_payload(p),
                "title": title,
                "count": len(qs),
                "decryptedGlyphs": len(payload.get("secretGlyphs") or []),
            }, ensure_ascii=False))
        except Exception as e:
            self.done.emit(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))


class _SingleTabWebEnginePage(QWebEnginePage):
    """拦截 target=_blank / window.open 弹窗，在同一视图打开新链接，防止课程或作业卡片点不动。"""

    def createWindow(self, _window_type):
        popup = QWebEnginePage(self.profile(), self)

        def _forward(url: QUrl):
            u_str = url.toString()
            if u_str and not u_str.startswith(("about:blank", "javascript:")):
                self.setUrl(url)
                QTimer.singleShot(0, popup.deleteLater)

        popup.urlChanged.connect(_forward)
        QTimer.singleShot(4000, popup.deleteLater)
        return popup


class PlatformBrowserDialog(QDialog):
    """内置多平台登录与作业捕获浏览器（持久化 Cookie，支持学习通 / 雨课堂 / 智慧树 / MOOC）。"""

    _CHROME_UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )

    def __init__(self, parent=None, initial_key: str = "chaoxing"):
        super().__init__(parent)
        self.setWindowTitle("知卷 Studio · 多平台网页登录与题库捕获（学习通 / 雨课堂 / 智慧树 / MOOC）")
        self.setWindowIcon(_build_atelier_icon())
        _clamp_window_to_screen(self, 1180, 800)
        is_dark = bool(load_settings().get("dark_mode", False))
        self.captured_practices: list[dict] = []
        self._workers: list[QThread] = []
        self._direct_mode = True
        self._last_requested_url = ""
        self._showing_error_page = False
        self._is_loading = False
        self._nav_history: list[str] = []
        self._history_idx = -1

        # 打开内置浏览器时默认直连教育平台，避免本地 Clash/VPN 代理握手中断造成白屏
        self._apply_proxy_mode(direct=True)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        bg_bar = "#181a20" if is_dark else "#f4f3ef"
        bd_bar = "#2c303a" if is_dark else "#e2dfd7"
        btn_bg = "#23262e" if is_dark else "#faf9f6"
        btn_fg = "#eef0f6" if is_dark else "#141413"
        btn_bd = "#383d4a" if is_dark else "#cbc7bd"
        btn_hov = "#2d313c" if is_dark else "#eae7e0"
        inp_bg = "#13151a" if is_dark else "#ffffff"
        muted_fg = "#9ea4b3" if is_dark else "#57544e"

        top_wrap = QWidget(self)
        top_wrap.setStyleSheet(f"background:{bg_bar};border-bottom:1px solid {bd_bar};")
        top_box = QVBoxLayout(top_wrap)
        top_box.setContentsMargins(12, 8, 12, 8)
        top_box.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setSpacing(6)
        for _key, (label, url) in PLATFORM_PRESETS.items():
            btn = QPushButton(label, self)
            btn.setStyleSheet(
                f"QPushButton{{padding:5px 10px;border:1px solid {btn_bd};border-radius:5px;background:{btn_bg};color:{btn_fg};font-size:12px;}}"
                f"QPushButton:hover{{background:{btn_hov};}}"
            )
            btn.clicked.connect(lambda _chk=False, u=url: self._navigate(u))
            row1.addWidget(btn)

        row1.addStretch(1)

        self._extract_btn = QPushButton("提取本页题目", self)
        self._extract_btn.setStyleSheet(
            "QPushButton{padding:6px 14px;border:none;border-radius:5px;background:#1e6b4e;color:#faf9f6;font-weight:600;font-size:12px;}"
            "QPushButton:hover{background:#18573f;}"
            "QPushButton:disabled{opacity:0.5;background:#8a867e;}"
        )
        row1.addWidget(self._extract_btn)

        self._finish_btn = QPushButton("送入工作台 (0)", self)
        self._finish_btn.setEnabled(False)
        self._finish_btn.setStyleSheet(
            "QPushButton{padding:6px 14px;border:none;border-radius:5px;background:#141413;color:#faf9f6;font-weight:600;font-size:12px;}"
            "QPushButton:disabled{background:#cbc7bd;color:#57544e;}"
        )
        row1.addWidget(self._finish_btn)
        top_box.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)

        self._back_btn = QPushButton("←", self)
        self._back_btn.setFixedWidth(34)
        self._back_btn.setToolTip("返回上一页")
        self._back_btn.setEnabled(False)
        self._reload_btn = QPushButton("↻", self)
        self._reload_btn.setFixedWidth(34)
        self._reload_btn.setToolTip("强制停止并重新加载当前页面")
        for b in (self._back_btn, self._reload_btn):
            b.setStyleSheet(
                f"QPushButton{{padding:5px;border:1px solid {btn_bd};border-radius:5px;background:{inp_bg};color:{btn_fg};}}"
                f"QPushButton:hover{{background:{btn_hov};}}"
                f"QPushButton:disabled{{color:#787c8a;background:{bg_bar};}}"
            )
        row2.addWidget(self._back_btn)
        row2.addWidget(self._reload_btn)

        self._url_edit = QLineEdit(self)
        self._url_edit.setPlaceholderText("输入或粘贴学习通/雨课堂/学校测验网址，回车访问…")
        self._url_edit.setStyleSheet(f"padding:5px 10px;border:1px solid {btn_bd};border-radius:5px;background:{inp_bg};color:{btn_fg};font-size:12px;")
        row2.addWidget(self._url_edit, 1)

        self._proxy_btn = QPushButton("直连模式 ✓", self)
        self._proxy_btn.setToolTip("默认直连国内教务/题库站点以避开代理握手失败；如需校园代理可点击切换")
        self._proxy_btn.setStyleSheet(
            "QPushButton{padding:5px 10px;border:1px solid #b5cfc4;border-radius:5px;background:#eef6f2;color:#1e6b4e;font-size:12px;font-weight:600;}"
            "QPushButton:hover{background:#dceee5;}"
        )
        self._proxy_btn.clicked.connect(self._toggle_proxy_mode)
        row2.addWidget(self._proxy_btn)

        self._status_lbl = QLabel("正在连接平台页面…", self)
        self._status_lbl.setMinimumWidth(250)
        self._status_lbl.setStyleSheet(f"color:{muted_fg};font-size:12px;padding:0 4px;")
        row2.addWidget(self._status_lbl)

        top_box.addLayout(row2)
        root.addWidget(top_wrap)

        self._progress = QProgressBar(self)
        self._progress.setFixedHeight(3)
        self._progress.setTextVisible(False)
        self._progress.setRange(0, 100)
        self._progress.setStyleSheet(
            "QProgressBar{border:none;background:#eae7e0;}"
            "QProgressBar::chunk{background:#1e6b4e;}"
        )
        root.addWidget(self._progress)

        profile_dir = Path.home() / ".cctr_export" / "browser_profile"
        (profile_dir / "storage").mkdir(parents=True, exist_ok=True)
        (profile_dir / "cache").mkdir(parents=True, exist_ok=True)
        self._profile = QWebEngineProfile("cctr_atelier_browser", self)
        self._profile.setHttpUserAgent(self._CHROME_UA)
        self._profile.setPersistentStoragePath(str(profile_dir / "storage"))
        self._profile.setCachePath(str(profile_dir / "cache"))
        self._profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)

        hook = QWebEngineScript()
        hook.setName("cctr_xhr_intercept")
        hook.setSourceCode(XHR_INTERCEPT_JS)
        hook.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        hook.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        hook.setRunsOnSubFrames(True)
        self._profile.scripts().insert(hook)

        self._page = _SingleTabWebEnginePage(self._profile, self)
        self._web = QWebEngineView(self)
        self._web.setPage(self._page)
        s = self._web.settings()
        s.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        root.addWidget(self._web, 1)

        self._back_btn.clicked.connect(self._on_back_clicked)
        self._reload_btn.clicked.connect(self._on_reload_clicked)
        self._url_edit.returnPressed.connect(lambda: self._navigate(self._url_edit.text().strip()))
        self._web.urlChanged.connect(self._on_url_changed)
        self._web.loadStarted.connect(self._on_load_started)
        self._web.loadProgress.connect(self._on_load_progress)
        self._web.loadFinished.connect(self._on_load_finished)
        self._extract_btn.clicked.connect(self._on_extract_clicked)
        self._finish_btn.clicked.connect(self.accept)

        self._load_watchdog = QTimer(self)
        self._load_watchdog.setSingleShot(True)
        self._load_watchdog.timeout.connect(self._on_load_timeout)

        self._probe_timer = QTimer(self)
        self._probe_timer.timeout.connect(self._probe_page)
        self._probe_timer.start(1500)

        _, start_url = PLATFORM_PRESETS.get(initial_key, PLATFORM_PRESETS["chaoxing"])
        self._navigate(start_url)

    def _apply_proxy_mode(self, direct: bool) -> None:
        self._direct_mode = direct
        if direct:
            QNetworkProxyFactory.setUseSystemConfiguration(False)
            QNetworkProxy.setApplicationProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        else:
            QNetworkProxy.setApplicationProxy(QNetworkProxy(QNetworkProxy.ProxyType.DefaultProxy))
            QNetworkProxyFactory.setUseSystemConfiguration(True)

    def _toggle_proxy_mode(self) -> None:
        self._web.stop()
        self._apply_proxy_mode(not self._direct_mode)
        self._profile.clearHttpCache()
        if self._direct_mode:
            self._proxy_btn.setText("直连模式 ✓")
            self._proxy_btn.setStyleSheet(
                "QPushButton{padding:5px 10px;border:1px solid #b5cfc4;border-radius:5px;background:#eef6f2;color:#1e6b4e;font-size:12px;font-weight:600;}"
            )
        else:
            self._proxy_btn.setText("系统代理")
            self._proxy_btn.setStyleSheet(
                "QPushButton{padding:5px 10px;border:1px solid #d7c39a;border-radius:5px;background:#fdf6e9;color:#925911;font-size:12px;font-weight:600;}"
            )
        target = self._last_requested_url or self._url_edit.text().strip()
        if target:
            self._navigate(target)

    def _record_history(self, url_str: str) -> None:
        if not url_str or url_str.startswith(("data:", "about:", "chrome-error:", "https://localhost/cctr-error")):
            return
        if self._history_idx >= 0 and self._nav_history[self._history_idx] == url_str:
            self._sync_nav_buttons()
            return
        if self._history_idx < len(self._nav_history) - 1:
            self._nav_history = self._nav_history[: self._history_idx + 1]
        self._nav_history.append(url_str)
        self._history_idx = len(self._nav_history) - 1
        self._sync_nav_buttons()

    def _sync_nav_buttons(self) -> None:
        can_back = self._web.history().canGoBack() or self._history_idx > 0
        self._back_btn.setEnabled(can_back)

    def _on_back_clicked(self) -> None:
        self._web.stop()
        if self._history_idx > 0:
            self._history_idx -= 1
            prev_url = self._nav_history[self._history_idx]
            self._navigate(prev_url, record=False)
            return
        if self._web.history().canGoBack():
            self._showing_error_page = False
            self._web.back()
            self._sync_nav_buttons()

    def _on_reload_clicked(self) -> None:
        self._web.stop()
        cur = self._web.url().toString()
        target = self._last_requested_url or self._url_edit.text().strip()
        if self._showing_error_page or not cur or cur.startswith(("data:", "about:", "chrome-error:", "https://localhost/cctr-error")):
            if target:
                self._navigate(target, record=False)
            return
        self._showing_error_page = False
        self._is_loading = True
        self._load_watchdog.start(15000)
        self._progress.setVisible(True)
        self._progress.setValue(12)
        self._status_lbl.setText("正在重新加载页面…")
        self._status_lbl.setStyleSheet("color:#57544e;font-size:12px;padding:0 4px;")
        self._web.triggerPageAction(QWebEnginePage.WebAction.ReloadAndBypassCache)

    def _on_load_timeout(self) -> None:
        if self._is_loading and not self._showing_error_page:
            self._status_lbl.setText("⏳ 加载较慢（15s），可点右侧切换直连/代理或点 ↻ 重试")
            self._status_lbl.setStyleSheet("color:#925911;font-weight:600;font-size:12px;padding:0 4px;")

    def _navigate(self, raw_url: str, *, record: bool = True) -> None:
        target = (raw_url or "").strip()
        if not target:
            return
        u = QUrl.fromUserInput(target)
        url_str = u.toString()
        self._web.stop()
        self._showing_error_page = False
        self._is_loading = True
        self._last_requested_url = url_str
        self._url_edit.setText(url_str)
        if record:
            self._record_history(url_str)
        else:
            self._sync_nav_buttons()
        self._progress.setVisible(True)
        self._progress.setValue(10)
        self._status_lbl.setText("正在加载网页，请稍候…")
        self._status_lbl.setStyleSheet("color:#57544e;font-size:12px;padding:0 4px;")
        self._load_watchdog.start(15000)
        self._web.load(u)

    def _on_url_changed(self, url: QUrl) -> None:
        s = url.toString()
        if not s or s.startswith(("data:", "about:", "chrome-error:", "https://localhost/cctr-error")):
            return
        self._last_requested_url = s
        self._record_history(s)
        if not self._url_edit.hasFocus():
            self._url_edit.setText(s)

    def _on_load_started(self) -> None:
        if not self._showing_error_page:
            self._is_loading = True
            self._progress.setVisible(True)
            self._progress.setValue(12)
            self._status_lbl.setText("正在加载网页，请稍候…")
            self._status_lbl.setStyleSheet("color:#57544e;font-size:12px;padding:0 4px;")
            self._load_watchdog.start(15000)

    def _on_load_progress(self, pct: int) -> None:
        if not self._showing_error_page:
            self._progress.setVisible(True)
            self._progress.setValue(max(5, pct))

    def _on_load_finished(self, ok: bool) -> None:
        self._is_loading = False
        self._load_watchdog.stop()
        self._progress.setVisible(False)
        self._sync_nav_buttons()
        if ok:
            self._showing_error_page = False
            return
        if self._showing_error_page:
            return
        self._showing_error_page = True
        failed_url = self._last_requested_url or self._url_edit.text().strip()
        mode_hint = "当前为「直连模式」" if self._direct_mode else "当前为「系统代理模式」"
        self._status_lbl.setText("✗ 页面加载失败，请切换代理或检查网络后点击 ↻ 重试")
        self._status_lbl.setStyleSheet("color:#c83e2b;font-weight:600;font-size:12px;padding:0 4px;")
        safe_url = failed_url.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        err_html = (
            "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><style>"
            "body{margin:0;padding:48px 28px;font-family:'Microsoft YaHei UI',sans-serif;background:#faf9f6;color:#141413;}"
            ".card{max-width:620px;margin:0 auto;background:#fff;border:1px solid #e2dfd7;border-radius:10px;padding:28px;}"
            "h2{margin:0 0 10px;font-size:18px;color:#b91c1c;}p{margin:8px 0;font-size:13.5px;line-height:1.7;color:#44403c;}"
            "code{background:#f4f3ef;padding:2px 6px;border-radius:4px;word-break:break-all;}"
            "</style></head><body><div class='card'>"
            "<h2>无法打开当前网页</h2>"
            f"<p>目标地址：<code>{safe_url}</code>（{mode_hint}）</p>"
            "<p>可能原因：<br>1. 本机代理或防火墙拦截了教育平台 HTTPS 握手；可点击上方地址栏右侧的「直连模式 / 系统代理」按钮切换后重试。<br>"
            "2. 未连接校园网 / VPN 或网页暂时超时；也可先用浏览器导出/保存，或在主界面选择「本地导入题库」。</p>"
            "<p>请点击上方 <b>↻ 刷新</b> 或切换顶部平台按钮重试。</p>"
            "</div></body></html>"
        )
        self._web.setHtml(err_html, QUrl("https://localhost/cctr-error"))

    def _probe_page(self):
        if not self.isVisible() or self._showing_error_page:
            return
        self._page.runJavaScript(DETECT_PAGE_STATUS_JS, self._on_probe_result)

    def _on_probe_result(self, raw):
        try:
            info = json.loads(raw) if isinstance(raw, str) else {}
        except Exception:
            return
        cnt = int(info.get("estCount") or 0)
        hint = info.get("platformHint") or "网页"
        if cnt > 0:
            self._status_lbl.setText(f"✓ 检测到 {hint} 约 {cnt} 道题，可点击「提取本页题目」")
            self._status_lbl.setStyleSheet("color:#1e6b4e;font-weight:600;font-size:12px;padding:0 6px;")
        else:
            self._status_lbl.setText(f"{hint} · 请进入具体作业/测验/练习页后提取")
            self._status_lbl.setStyleSheet("color:#57544e;font-size:12px;padding:0 6px;")

    def _on_extract_clicked(self):
        self._extract_btn.setEnabled(False)
        self._extract_btn.setText("提取与字形解密中…")
        self._page.runJavaScript(EXTRACT_QUESTIONS_JS, self._on_js_extracted)

    def _on_js_extracted(self, raw):
        if not isinstance(raw, str):
            self._extract_btn.setEnabled(True)
            self._extract_btn.setText("提取本页题目")
            self._status_lbl.setText("✗ 页面未返回有效数据，请刷新后重试")
            self._status_lbl.setStyleSheet("color:#c83e2b;font-weight:600;font-size:12px;padding:0 6px;")
            return
        w = _CaptureDecryptWorker(raw)
        self._workers.append(w)
        w.done.connect(self._on_decrypt_done)
        w.finished.connect(lambda: self._workers.remove(w) if w in self._workers else None)
        w.start()

    def _on_decrypt_done(self, res_json: str):
        self._extract_btn.setEnabled(True)
        self._extract_btn.setText("提取本页题目")
        try:
            res = json.loads(res_json)
        except Exception:
            res = {"ok": False, "error": "解析失败"}
        if not res.get("ok"):
            self._status_lbl.setText(f"✗ {res.get('error') or '提取失败'}")
            self._status_lbl.setStyleSheet("color:#c83e2b;font-weight:600;font-size:12px;padding:0 6px;")
            return
        self.captured_practices.append(res["practice"])
        g_cnt = int(res.get("decryptedGlyphs") or 0)
        extra = f"（已自动还原 {g_cnt} 个加密字形）" if g_cnt > 0 else ""
        self._status_lbl.setText(f"✓ 已加入「{res['title']}」{res['count']} 题{extra}")
        self._status_lbl.setStyleSheet("color:#1e6b4e;font-weight:600;font-size:12px;padding:0 6px;")
        self._finish_btn.setEnabled(True)
        self._finish_btn.setText(f"送入工作台 ({len(self.captured_practices)})")

    def _cleanup_browser(self) -> None:
        if getattr(self, "_cleaned_up", False):
            return
        self._cleaned_up = True
        self._load_watchdog.stop()
        self._probe_timer.stop()
        for w in list(self._workers):
            w.quit()
            w.wait(1500)
        self._web.stop()
        self._web.setPage(None)
        self._page.deleteLater()
        self._profile.deleteLater()
        self._apply_proxy_mode(direct=True)

    def done(self, r: int) -> None:
        self._cleanup_browser()
        super().done(r)

    def closeEvent(self, event):
        self._cleanup_browser()
        super().closeEvent(event)


class _DroppedFilesWorker(QThread):
    """后台智能分类解析拖拽入窗口的本地题库/笔记/知识图谱文件。"""

    done = Signal(str, object)

    def __init__(self, paths: list[str], zone: str):
        super().__init__()
        self._paths = list(paths)
        self._zone = zone

    def run(self):
        try:
            if self._zone == "workspace":
                practices = []
                errors = []
                for fp in _expand_dropped_paths(self._paths):
                    try:
                        title, qs = import_questions_from_file(fp)
                        src = f"拖拽导入 ({fp.suffix.lstrip('.').upper()})"
                        p = save_local_bank(title=title, source_label=src, questions=qs)
                        practices.append(_practice_payload(p))
                    except Exception as e:
                        errors.append(f"{fp.name}: {e}")
                payload = {
                    "ok": bool(practices),
                    "practices": practices,
                    "sourceLabel": "拖拽导入题库",
                    "errors": errors,
                    "error": "; ".join(errors),
                }
                self.done.emit(self._zone, payload)
            else:
                res = classify_and_import_dropped_paths(self._paths, zone_hint=self._zone)
                self.done.emit(self._zone, res)
        except Exception as e:
            self.done.emit(self._zone, {"ok": False, "error": str(e), "errors": [str(e)]})


_AUTO_PREPARE_CHAT_JS = r"""(function(promptText, attachments, forceOverwrite) {
  function isVisible(el) {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const r = el.getBoundingClientRect();
    return r.width >= 140 && r.height >= 16 && (el.offsetParent !== null || style.position === 'fixed' || style.position === 'sticky');
  }
  function isNoiseInput(el) {
    const tag = (el.tagName || '').toUpperCase();
    const tp = (el.getAttribute('type') || '').toLowerCase();
    if (tag === 'INPUT' && (tp === 'password' || tp === 'tel' || tp === 'search' || tp === 'hidden' || tp === 'checkbox' || tp === 'radio')) return true;
    const hint = ((el.getAttribute('placeholder') || '') + ' ' + (el.getAttribute('aria-label') || '') + ' ' + (el.getAttribute('name') || '')).toLowerCase();
    if (/搜索|手机号|验证码|密码|账号|登录|search|phone|password|captcha/.test(hint) && tag !== 'TEXTAREA' && !el.isContentEditable) return true;
    if (/搜索|search/.test(hint) && !/问|聊|输入|prompt|chat|message|千问|元宝|kimi|deepseek|豆包/i.test(hint)) return true;
    return false;
  }
  const candidates = Array.from(document.querySelectorAll('textarea, [contenteditable="true"], [role="textbox"]'))
    .filter(el => isVisible(el) && !el.disabled && !el.readOnly && !isNoiseInput(el));
  const el = candidates.sort((a, b) => {
    const ra = a.getBoundingClientRect();
    const rb = b.getBoundingClientRect();
    return (rb.bottom * 2 + rb.width) - (ra.bottom * 2 + ra.width);
  })[0];
  if (!el) return JSON.stringify({filled: false, reason: 'no_composer'});

  const currentVal = (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') ? (el.value || '') : (el.innerText || el.textContent || '');
  const sigPrefix = String(promptText || '').trim().slice(0, 36);
  function focusAtEnd(target) {
    target.scrollIntoView({block: 'nearest'});
    target.focus();
    if (target.tagName === 'TEXTAREA' || target.tagName === 'INPUT') {
      const len = (target.value || '').length;
      try { target.setSelectionRange(len, len); } catch (_e) {}
    } else {
      try {
        const range = document.createRange();
        range.selectNodeContents(target);
        range.collapse(false);
        const sel = window.getSelection();
        if (sel) { sel.removeAllRanges(); sel.addRange(range); }
      } catch (_e) {}
    }
  }

  let attachedCount = 0;
  function tryAttachFiles(composerEl) {
    if (!Array.isArray(attachments) || !attachments.length) return 0;
    const sig = attachments.map(a => a.name + ':' + (a.b64 || '').length).join('|');
    if (!forceOverwrite && window.__cctrAttachedSig === sig) return 0;
    const fileInputs = Array.from(document.querySelectorAll('input[type="file"]'));
    const hasImages = attachments.some(a => (a.mime || '').startsWith('image/'));
    function buildDt(acceptStr, allowMultiple) {
      const dt = new DataTransfer();
      let added = 0;
      for (const att of attachments) {
        if (!att || !att.b64 || !att.name) continue;
        if (hasImages && acceptStr && /image\//i.test(acceptStr) && !/\*|markdown|\.md/i.test(acceptStr) && !(att.mime || '').startsWith('image/')) {
          continue;
        }
        const bin = atob(att.b64);
        const u8 = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
        dt.items.add(new File([u8], att.name, {type: att.mime || 'application/octet-stream'}));
        added += 1;
        if (!allowMultiple && added >= 1) break;
      }
      return dt;
    }
    if (fileInputs.length) {
      const picked = fileInputs.sort((a, b) => {
        const sa = ((a.accept || '').includes('image') || a.multiple ? 2 : 0) + (a.disabled ? -5 : 0);
        const sb = ((b.accept || '').includes('image') || b.multiple ? 2 : 0) + (b.disabled ? -5 : 0);
        return sb - sa;
      })[0];
      if (picked && !picked.disabled) {
        try {
          const dt = buildDt(picked.accept || '', !!picked.multiple);
          if (dt.files.length) {
            picked.files = dt.files;
            picked.dispatchEvent(new Event('input', {bubbles: true}));
            picked.dispatchEvent(new Event('change', {bubbles: true}));
            window.__cctrAttachedSig = sig;
            return dt.files.length;
          }
        } catch (_e) {}
      }
    }
    // 部分网站（千问 / 豆包 / 元宝未渲染 input[type=file] 时）监听输入框 ClipboardEvent('paste') 图片粘贴
    if (hasImages && composerEl) {
      try {
        const dtImg = buildDt('image/*', true);
        if (dtImg.files.length) {
          composerEl.focus();
          composerEl.dispatchEvent(new ClipboardEvent('paste', {bubbles: true, cancelable: true, clipboardData: dtImg}));
          window.__cctrAttachedSig = sig;
          return dtImg.files.length;
        }
      } catch (_e) {}
    }
    return 0;
  }

  if (!forceOverwrite && sigPrefix && currentVal.includes(sigPrefix)) {
    attachedCount = tryAttachFiles(el);
    focusAtEnd(el);
    return JSON.stringify({filled: true, alreadyFilled: true, attached: attachedCount, tag: el.tagName});
  }

  el.focus();
  if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') {
    const proto = el.tagName === 'INPUT' ? window.HTMLInputElement.prototype : window.HTMLTextAreaElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
    if (setter) setter.call(el, promptText); else el.value = promptText;
    el.dispatchEvent(new InputEvent('input', {bubbles: true, data: promptText, inputType: 'insertText'}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
  } else {
    try {
      const sel = window.getSelection();
      if (sel) {
        const range = document.createRange();
        range.selectNodeContents(el);
        sel.removeAllRanges();
        sel.addRange(range);
      }
      document.execCommand('insertText', false, promptText);
    } catch (_e) {}
    if (((el.innerText || el.textContent || '').trim().length) < Math.min(20, String(promptText || '').trim().length)) {
      try {
        const dt = new DataTransfer();
        dt.setData('text/plain', promptText);
        el.dispatchEvent(new ClipboardEvent('paste', {bubbles: true, cancelable: true, clipboardData: dt}));
      } catch (_e) {}
    }
    if (((el.innerText || el.textContent || '').trim().length) < Math.min(20, String(promptText || '').trim().length)) {
      el.textContent = promptText;
      el.dispatchEvent(new InputEvent('input', {bubbles: true, data: promptText, inputType: 'insertText'}));
    }
  }
  el.dataset.cctrFilled = '1';
  attachedCount = tryAttachFiles(el);
  focusAtEnd(el);
  return JSON.stringify({filled: true, alreadyFilled: false, attached: attachedCount, tag: el.tagName});
})"""


_EXTRACT_ASSISTANT_REPLY_JS = """(function() {
  const pres = Array.from(document.querySelectorAll('pre, code'))
    .map(n => (n.innerText || n.textContent || '').trim())
    .filter(t => t.includes('"topics"') || t.includes('"name"'));
  if (pres.length) return pres[pres.length - 1];
  const sels = [
    '[data-role="assistant"]', '.assistant-message', '.markdown-body', '.tongyi-markdown',
    '[class*="markdown"]', '[class*="message-content"]', '[class*="hyc-content"]'
  ];
  for (const s of sels) {
    const nodes = Array.from(document.querySelectorAll(s))
      .map(n => (n.innerText || '').trim())
      .filter(t => t.length > 30);
    if (nodes.length) return nodes[nodes.length - 1];
  }
  const sel = (window.getSelection && String(window.getSelection() || '').trim()) || '';
  return sel;
})()"""


class AiWebAssistantDialog(QDialog):
    """免 API 内置大模型助手工作台（自动预处理资料、自动填入对话，只需按 Enter 回车发送）。"""

    replyCaptured = Signal(str, str)  # raw_reply, assistant_label
    _CHROME_UA = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    )

    def __init__(self, parent=None, *, initial_key: str = "qianwen", handoff_info: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle("知卷 Studio · 一键自动填入 AI 工作台（就绪后直接按 Enter 回车发送）")
        self.setWindowIcon(_build_atelier_icon())
        _clamp_window_to_screen(self, 1240, 820)
        is_dark = bool(load_settings().get("dark_mode", False))
        self._handoff = handoff_info or {}
        self._direct_mode = True
        self._auto_filled = False
        self._autofill_attempts = 0
        self._current_label = WEB_ASSISTANT_PRESETS.get(initial_key, WEB_ASSISTANT_PRESETS["qianwen"])[0]
        self._apply_proxy_mode(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        bg_bar = "#181a20" if is_dark else "#f4f3ef"
        bd_bar = "#2c303a" if is_dark else "#d8d4ca"
        btn_bg = "#23262e" if is_dark else "#ffffff"
        btn_fg = "#eef0f6" if is_dark else "#141413"
        btn_bd = "#383d4a" if is_dark else "#cbc7bd"
        btn_hov = "#2d313c" if is_dark else "#eae7e0"
        inp_bg = "#13151a" if is_dark else "#ffffff"

        top_wrap = QWidget(self)
        top_wrap.setStyleSheet(f"background:{bg_bar};border-bottom:1px solid {bd_bar};")
        top_box = QVBoxLayout(top_wrap)
        top_box.setContentsMargins(10, 8, 10, 8)
        top_box.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setSpacing(6)
        for key, (label, url) in WEB_ASSISTANT_PRESETS.items():
            short = label.split("（")[0]
            btn = QPushButton(short, self)
            btn.setStyleSheet(
                f"QPushButton{{padding:5px 10px;border:1px solid {btn_bd};border-radius:5px;background:{btn_bg};color:{btn_fg};font-size:12px;}}"
                f"QPushButton:hover{{background:{btn_hov};}}"
            )
            btn.clicked.connect(lambda _chk=False, u=url, lbl=short: self._switch_site(u, lbl))
            row1.addWidget(btn)
        row1.addStretch(1)

        self._fill_btn = QPushButton("① 重新自动填入", self)
        self._fill_btn.setStyleSheet(
            f"QPushButton{{padding:6px 12px;border:1px solid {btn_bd};border-radius:5px;background:{btn_bg};color:{btn_fg};font-weight:600;font-size:12px;}}"
            f"QPushButton:hover{{background:{btn_hov};}}"
        )
        self._fill_btn.clicked.connect(lambda: self._fill_and_copy_prompt(force=True))
        row1.addWidget(self._fill_btn)

        self._dir_btn = QPushButton("📂 WorkBuddy 任务包", self)
        self._dir_btn.setStyleSheet(
            "QPushButton{padding:6px 11px;border:1px solid #d7c39a;border-radius:5px;background:#fdf6e9;color:#925911;font-weight:600;font-size:12px;}"
        )
        self._dir_btn.clicked.connect(self._open_handoff_folder)
        row1.addWidget(self._dir_btn)

        self._extract_btn = QPushButton("② 提取 AI 回复并生成考点树 ✨", self)
        self._extract_btn.setStyleSheet(
            "QPushButton{padding:6px 14px;border:none;border-radius:5px;background:#1e6b4e;color:#faf9f6;font-weight:700;font-size:12px;}"
            "QPushButton:hover{background:#18573f;}"
        )
        self._extract_btn.clicked.connect(self._extract_reply)
        row1.addWidget(self._extract_btn)
        top_box.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self._reload_btn = QPushButton("↻ 刷新", self)
        self._reload_btn.setStyleSheet(f"QPushButton{{padding:4px 10px;border:1px solid {btn_bd};border-radius:5px;background:{btn_bg};color:{btn_fg};font-size:12px;}}")
        row2.addWidget(self._reload_btn)
        self._url_edit = QLineEdit(self)
        self._url_edit.setStyleSheet(f"padding:4px 8px;border:1px solid {btn_bd};border-radius:5px;background:{inp_bg};color:{btn_fg};font-size:12px;")
        row2.addWidget(self._url_edit, 1)
        self._proxy_btn = QPushButton("直连模式 ✓", self)
        self._proxy_btn.setStyleSheet("QPushButton{padding:4px 10px;border:1px solid #b5cfc4;border-radius:5px;background:#eef6f2;color:#1e6b4e;font-size:12px;font-weight:600;}")
        self._proxy_btn.clicked.connect(self._toggle_proxy_mode)
        row2.addWidget(self._proxy_btn)
        self._status_lbl = QLabel("⏳ 正在加载对话页面，输入框就绪后将自动填入全部预处理资料，您只需按 Enter（回车）发送…", self)
        lbl_bg = "#23262e" if is_dark else "#eae7e0"
        lbl_fg = "#d1d5db" if is_dark else "#57544e"
        self._status_lbl.setStyleSheet(f"color:{lbl_fg};font-size:12px;font-weight:600;padding:3px 8px;background:{lbl_bg};border-radius:4px;")
        row2.addWidget(self._status_lbl)
        top_box.addLayout(row2)
        root.addWidget(top_wrap)

        profile_dir = Path.home() / ".cctr_export" / "web_ai_profile"
        (profile_dir / "storage").mkdir(parents=True, exist_ok=True)
        (profile_dir / "cache").mkdir(parents=True, exist_ok=True)
        self._profile = QWebEngineProfile("cctr_ai_assistant_v5", self)
        self._profile.setHttpUserAgent(self._CHROME_UA)
        self._profile.setPersistentStoragePath(str(profile_dir / "storage"))
        self._profile.setCachePath(str(profile_dir / "cache"))
        self._profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)

        self._page = _SingleTabWebEnginePage(self._profile, self)
        self._web = QWebEngineView(self)
        self._web.setPage(self._page)
        s = self._web.settings()
        s.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
        root.addWidget(self._web, 1)

        self._autofill_timer = QTimer(self)
        self._autofill_timer.setInterval(700)
        self._autofill_timer.timeout.connect(lambda: self._try_auto_fill(force=False))

        self._reload_btn.clicked.connect(lambda: self._web.triggerPageAction(QWebEnginePage.WebAction.ReloadAndBypassCache))
        self._url_edit.returnPressed.connect(lambda: self._web.load(QUrl.fromUserInput(self._url_edit.text().strip())))
        self._web.urlChanged.connect(self._on_url_changed)
        self._web.loadFinished.connect(self._on_load_finished)

        _, start_url = WEB_ASSISTANT_PRESETS.get(initial_key, WEB_ASSISTANT_PRESETS["qianwen"])
        self._url_edit.setText(start_url)
        self._web.load(QUrl(start_url))

    def _on_url_changed(self, url: QUrl) -> None:
        self._url_edit.setText(url.toString())
        if not self._auto_filled:
            self._start_autofill_watcher()

    def _on_load_finished(self, ok: bool) -> None:
        if ok and not self._auto_filled:
            self._start_autofill_watcher()
            QTimer.singleShot(350, lambda: self._try_auto_fill(force=False))

    def _start_autofill_watcher(self) -> None:
        if getattr(self, "_cleaned", False):
            return
        self._autofill_attempts = 0
        if not self._autofill_timer.isActive():
            self._autofill_timer.start()

    def _try_auto_fill(self, force: bool = False) -> None:
        if getattr(self, "_cleaned", False):
            self._autofill_timer.stop()
            return
        if self._auto_filled and not force:
            self._autofill_timer.stop()
            return
        self._autofill_attempts += 1
        if not force and self._autofill_attempts > 90:
            self._autofill_timer.stop()
            self._status_lbl.setText("⏳ 未检测到已登录对话栏：请先扫码/登录后点『① 重新自动填入』（指令已在剪贴板）")
            return
        self._fill_and_copy_prompt(force=force, quiet_missing=not force)

    def _apply_proxy_mode(self, direct: bool) -> None:
        self._direct_mode = direct
        if direct:
            QNetworkProxyFactory.setUseSystemConfiguration(False)
            QNetworkProxy.setApplicationProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        else:
            QNetworkProxy.setApplicationProxy(QNetworkProxy(QNetworkProxy.ProxyType.DefaultProxy))
            QNetworkProxyFactory.setUseSystemConfiguration(True)

    def _toggle_proxy_mode(self) -> None:
        self._apply_proxy_mode(not self._direct_mode)
        self._proxy_btn.setText("直连模式 ✓" if self._direct_mode else "系统代理")
        self._auto_filled = False
        self._web.reload()

    def _switch_site(self, url: str, label: str) -> None:
        self._current_label = label
        self._auto_filled = False
        self._status_lbl.setStyleSheet("color:#57544e;font-size:12px;font-weight:600;padding:3px 8px;background:#eae7e0;border-radius:4px;")
        self._status_lbl.setText(f"⏳ 正在打开「{label}」，输入框就绪后将自动填入资料，届时按 Enter（回车）即可发送…")
        self._url_edit.setText(url)
        self._start_autofill_watcher()
        self._web.load(QUrl(url))

    def _fill_and_copy_prompt(self, force: bool = True, quiet_missing: bool = False) -> None:
        prompt = str(self._handoff.get("chat_prompt_text") or self._handoff.get("prompt_text") or "")
        if not prompt:
            return
        attachments = self._handoff.get("attachments") or []
        if force:
            QApplication.clipboard().setText(str(self._handoff.get("prompt_text") or prompt))
        js = (
            f"({_AUTO_PREPARE_CHAT_JS})("
            f"{json.dumps(prompt, ensure_ascii=False)}, "
            f"{json.dumps(attachments, ensure_ascii=False)}, "
            f"{'true' if force else 'false'})"
        )
        self._page.runJavaScript(js, lambda raw, qm=quiet_missing: self._on_fill_result(raw, quiet_missing=qm))

    def _on_fill_result(self, raw, *, quiet_missing: bool = False) -> None:
        if getattr(self, "_cleaned", False):
            return
        try:
            res = json.loads(raw) if isinstance(raw, str) else {}
        except Exception:
            res = {}
        if res.get("filled"):
            self._auto_filled = True
            self._autofill_timer.stop()
            QApplication.clipboard().setText(str(self._handoff.get("prompt_text") or self._handoff.get("chat_prompt_text") or ""))
            self.activateWindow()
            self._web.setFocus()
            q_cnt = int(self._handoff.get("question_count") or 0)
            n_cnt = int(self._handoff.get("note_count") or 0)
            att_cnt = int(res.get("attached") or 0)
            if att_cnt:
                att_note = f" · 已自动附带 {att_cnt} 个附件"
            elif self._handoff.get("image_paths"):
                att_note = " · 如需附板书图请点「📂 WorkBuddy 任务包」拖入"
            else:
                att_note = ""
            self._status_lbl.setStyleSheet(
                "color:#14533c;font-size:12px;font-weight:700;padding:3px 8px;background:#e8f5ee;border:1px solid #b5cfc4;border-radius:4px;"
            )
            self._status_lbl.setText(
                f"✓ 已自动填入全部预处理资料（{q_cnt} 题 · {n_cnt} 份笔记{att_note}），直接按 Enter（回车）即可发送！"
            )
        elif not quiet_missing:
            self._status_lbl.setText("✓ 完整整理指令已在剪贴板：请在下方对话框按 Ctrl+V 粘贴后按 Enter 发送！")

    def _open_handoff_folder(self) -> None:
        hdir = Path(str(self._handoff.get("handoff_dir") or get_handoff_dir()))
        if os.name == "nt":
            os.startfile(str(hdir))
        else:
            subprocess.Popen(["xdg-open", str(hdir)])
        self._status_lbl.setText(f"✓ 已打开任务包目录：{hdir.name}（可将其中 .md 与板书图直接拖入 WorkBuddy）")

    def _extract_reply(self) -> None:
        self._page.runJavaScript(_EXTRACT_ASSISTANT_REPLY_JS, self._on_reply_extracted)

    def _on_reply_extracted(self, raw) -> None:
        text = str(raw or "").strip()
        if not text:
            text = (QApplication.clipboard().text() or "").strip()
        if not text:
            self._status_lbl.setText("✗ 暂未提取到回复：请等 AI 输出完毕后再点『复制回复』或直接点击此按钮")
            return
        self.replyCaptured.emit(text, self._current_label)
        self.accept()

    def _cleanup(self) -> None:
        if getattr(self, "_cleaned", False):
            return
        self._cleaned = True
        self._autofill_timer.stop()
        self._web.stop()
        self._web.setPage(None)
        self._page.deleteLater()
        self._profile.deleteLater()
        self._apply_proxy_mode(direct=True)

    def done(self, r: int) -> None:
        self._cleanup()
        super().done(r)

    def closeEvent(self, event):
        self._cleanup()
        super().closeEvent(event)


class _AtelierWebView(QWebEngineView):
    """支持 Windows 资源管理器原生拖拽文件/文件夹导入，禁止意外跳转 file:// 页面。"""

    def __init__(self, parent, bridge: "DesktopBridge"):
        super().__init__(parent)
        self._bridge = bridge
        self.setAcceptDrops(True)

    @staticmethod
    def _extract_local_paths(mime) -> list[str]:
        if not mime or not mime.hasUrls():
            return []
        return [u.toLocalFile() for u in mime.urls() if u.isLocalFile() and u.toLocalFile()]

    def dragEnterEvent(self, event):
        paths = self._extract_local_paths(event.mimeData())
        if paths:
            event.acceptProposedAction()
            self.page().runJavaScript("window._setDragOverlay && window._setDragOverlay(true);")
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._extract_local_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def contextMenuEvent(self, event):
        page = self.page()
        if page is None:
            return
        menu = QMenu(self)
        actions = [
            ("复制", QWebEnginePage.WebAction.Copy),
            ("剪切", QWebEnginePage.WebAction.Cut),
            ("粘贴", QWebEnginePage.WebAction.Paste),
            ("全选", QWebEnginePage.WebAction.SelectAll),
        ]
        added = 0
        for label, web_act in actions:
            qa = page.action(web_act)
            if qa is not None and qa.isEnabled():
                act = menu.addAction(label)
                act.triggered.connect(qa.trigger)
                added += 1
        if added > 0:
            menu.exec(event.globalPos())

    def dragLeaveEvent(self, event):
        self.page().runJavaScript("window._setDragOverlay && window._setDragOverlay(false);")
        event.accept()

    def dropEvent(self, event):
        self.page().runJavaScript("window._setDragOverlay && window._setDragOverlay(false);")
        paths = self._extract_local_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        event.acceptProposedAction()
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        self.page().runJavaScript(
            f"(function(){{ return (window._resolveDropTarget ? window._resolveDropTarget({int(pos.x())}, {int(pos.y())}) : 'auto'); }})()",
            lambda zone: self._bridge.handleDroppedPaths(paths, str(zone or "auto")),
        )


class _KernelWorker(QThread):
    progress = Signal(int, str)
    done = Signal(str)

    def __init__(self, kind: str):
        super().__init__()
        self._kind = kind

    def run(self):
        try:
            info = download_and_install_kernel(
                self._kind,
                progress_cb=lambda pct, msg: self.progress.emit(pct, msg),
            )
            self.done.emit(
                json.dumps(
                    {"ok": True, "message": f"{info.name} ({info.version}) 已就绪", "kind": info.kind},
                    ensure_ascii=False,
                )
            )
        except Exception as e:
            self.done.emit(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))


class _AiProbeWorker(QThread):
    done = Signal(str)

    def __init__(self, base_url: str):
        super().__init__()
        self._base_url = base_url

    def run(self):
        try:
            models = MultimodalModelClient.probe_ollama_models(self._base_url)
            self.done.emit(json.dumps({"ok": True, "models": models}, ensure_ascii=False))
        except Exception as e:
            self.done.emit(json.dumps({"ok": False, "error": str(e), "models": []}, ensure_ascii=False))


class _AiTestWorker(QThread):
    done = Signal(str)

    def __init__(self, profile: ModelProfile):
        super().__init__()
        self._profile = profile

    def run(self):
        try:
            reply = MultimodalModelClient(self._profile).chat("请只回复：连接正常", timeout=25.0)
            self.done.emit(json.dumps({"ok": True, "reply": reply[:120]}, ensure_ascii=False))
        except Exception as e:
            self.done.emit(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))


class _AiLoadPracticesWorker(QThread):
    done = Signal(str, list, str)

    def __init__(self, client: CCTRClient | None, practices_json: list[str]):
        super().__init__()
        self._client = client
        self._practices_json = practices_json

    def run(self):
        try:
            all_qs = []
            titles = []
            for pj in self._practices_json:
                p = Practice.from_json(pj)
                titles.append(p.lesson_name or p.practice_name)
                if p.courseid == "__local_bank__":
                    all_qs.extend(load_local_bank_questions(p.practise_id))
                else:
                    if self._client is None or not self._client.key:
                        raise RuntimeError("融智云考会话已失效，请先登录或使用已完成导出任务快照")
                    all_qs.extend(self._client.query_questions(p))
            title = f"{titles[0]} 等{len(titles)}项" if len(titles) > 1 else (titles[0] if titles else "工作台题库")
            self.done.emit(title, all_qs, "")
        except Exception as e:
            self.done.emit("", [], str(e))


class _AiNoteAnalyzeWorker(QThread):
    done = Signal(str, object, str)

    def __init__(self, note: NoteItem, profile: ModelProfile, *, use_builtin: bool = False, model_key: str = ""):
        super().__init__()
        self._note = note
        self._profile = profile
        self._use_builtin = use_builtin
        self._model_key = model_key

    def run(self):
        try:
            if self._use_builtin:
                with builtin_ai.acquire():
                    prof = builtin_ai.get_model_profile(self._model_key, custom_prompt=self._profile.custom_prompt)
                    updated = analyze_note_item(self._note, MultimodalModelClient(prof))
            else:
                updated = analyze_note_item(self._note, MultimodalModelClient(self._profile))
            self.done.emit(updated.id, updated, "")
        except Exception as e:
            self.done.emit(self._note.id, None, str(e))


class _BuiltinAiDownloadWorker(QThread):
    progress = Signal(int, str)
    done = Signal(str)

    def __init__(self, model_key: str, cancel_event: threading.Event):
        super().__init__()
        self._model_key = model_key
        self._cancel_event = cancel_event

    def run(self):
        try:
            res = download_builtin_ai(
                self._model_key,
                progress_cb=lambda pct, msg: self.progress.emit(pct, msg),
                cancel_event=self._cancel_event,
            )
            self.done.emit(json.dumps({"ok": True, **res, "status": builtin_ai.status()}, ensure_ascii=False))
        except InterruptedError:
            self.done.emit(json.dumps({"ok": False, "cancelled": True, "error": "已暂停下载（保留断点，下次可继续）", "status": builtin_ai.status()}, ensure_ascii=False))
        except Exception as e:
            self.done.emit(json.dumps({"ok": False, "error": str(e), "status": builtin_ai.status()}, ensure_ascii=False))


class _AiExplainWorker(QThread):
    done = Signal(str)

    def __init__(
        self,
        question,
        topic: KnowledgeTopic | None,
        notes: list[NoteItem],
        profile: ModelProfile,
        *,
        follow_up: str = "",
        history: list[dict] | None = None,
        use_builtin: bool = False,
        model_key: str = "",
    ):
        super().__init__()
        self._question = question
        self._topic = topic
        self._notes = list(notes)
        self._profile = profile
        self._follow_up = follow_up
        self._history = list(history or [])
        self._use_builtin = use_builtin
        self._model_key = model_key

    def run(self):
        try:
            if self._use_builtin:
                with builtin_ai.acquire():
                    prof = builtin_ai.get_model_profile(self._model_key)
                    res = explain_question_with_ai(
                        self._question,
                        self._topic,
                        self._notes,
                        prof,
                        follow_up=self._follow_up,
                        history=self._history,
                    )
            else:
                res = explain_question_with_ai(
                    self._question,
                    self._topic,
                    self._notes,
                    self._profile,
                    follow_up=self._follow_up,
                    history=self._history,
                )
            self.done.emit(json.dumps({"qid": self._question.id, **res}, ensure_ascii=False))
        except Exception as e:
            self.done.emit(json.dumps({"ok": False, "qid": self._question.id, "error": str(e)}, ensure_ascii=False))


class _AiVariantGenWorker(QThread):
    done = Signal(str, list, str)

    def __init__(
        self,
        topic: KnowledgeTopic,
        sample_questions: list,
        profile: ModelProfile,
        *,
        count: int = 2,
        use_builtin: bool = False,
        model_key: str = "",
    ):
        super().__init__()
        self._topic = topic
        self._samples = list(sample_questions)
        self._profile = profile
        self._count = count
        self._use_builtin = use_builtin
        self._model_key = model_key

    def run(self):
        try:
            if self._use_builtin:
                with builtin_ai.acquire():
                    prof = builtin_ai.get_model_profile(self._model_key)
                    qs = generate_practice_variants_with_ai(self._topic, self._samples, prof, count=self._count)
            else:
                qs = generate_practice_variants_with_ai(self._topic, self._samples, self._profile, count=self._count)
            self.done.emit(self._topic.id, qs, "")
        except Exception as e:
            self.done.emit(self._topic.id, [], str(e))


class _AiFusionWorker(QThread):
    progress = Signal(int, str)
    done = Signal(object, str)

    def __init__(
        self,
        questions: list,
        notes: list[NoteItem],
        profile: ModelProfile,
        mode: str,
        title: str,
        *,
        scenario: str = "standard",
        model_key: str = "",
    ):
        super().__init__()
        self._questions = list(questions)
        self._notes = list(notes)
        self._profile = profile
        self._mode = mode
        self._title = title
        self._scenario = scenario or "standard"
        self._model_key = model_key

    def run(self):
        try:
            if self._mode == "offline":
                self.progress.emit(50, "正在按章节与课堂笔记关键词离线智能聚类…")
                ws = offline_classify_and_fuse(self._questions, self._notes, title=self._title)
                self.progress.emit(100, "离线考点分类完成")
            elif self._mode == "builtin":
                eff_key = self._model_key or builtin_ai.default_ready_model_key()
                notes_work = list(self._notes)
                # 若含未识图的黑板照片且当前所选为纯文本模型，但本机已装好 VL 图文模型，则先自动用 VL 识图
                with builtin_ai.acquire():
                    if (
                        any(n.source_type == "image" and n.image_data_uri and not n.ocr_summary for n in notes_work)
                        and not BUILTIN_MODELS.get(eff_key, {}).get("vision")
                    ):
                        vl_key = next((k for k in ("qwen25_vl_3b", "qwen25_vl_7b") if is_model_ready(k)), "")
                        if vl_key:
                            self.progress.emit(12, "正在调用本机视觉模型预识别黑板/手写照片…")
                            vl_prof = builtin_ai.get_model_profile(vl_key, custom_prompt=self._profile.custom_prompt)
                            vl_client = MultimodalModelClient(vl_prof)
                            for i_n, n_item in enumerate(notes_work):
                                if n_item.source_type == "image" and n_item.image_data_uri and not n_item.ocr_summary:
                                    try:
                                        notes_work[i_n] = analyze_note_item(n_item, vl_client)
                                    except Exception:
                                        pass

                    prof = builtin_ai.get_model_profile(
                        eff_key,
                        progress_cb=lambda pct, msg: self.progress.emit(pct, msg),
                        custom_prompt=self._profile.custom_prompt,
                    )
                    ws = ai_classify_and_fuse(
                        self._questions,
                        notes_work,
                        prof,
                        title=self._title,
                        scenario=self._scenario,
                        smart_fast=True,
                        progress_cb=lambda pct, msg: self.progress.emit(pct, msg),
                    )
            else:
                ws = ai_classify_and_fuse(
                    self._questions,
                    self._notes,
                    self._profile,
                    title=self._title,
                    scenario=self._scenario,
                    progress_cb=lambda pct, msg: self.progress.emit(pct, msg),
                )
            self.done.emit(ws, "")
        except Exception as e:
            self.done.emit(None, str(e))


class _AiExportWorker(QThread):
    done = Signal(str)

    def __init__(self, workspace: KnowledgeWorkspace, opts: dict):
        super().__init__()
        self._ws = workspace
        self._opts = opts

    def run(self):
        try:
            paths = export_knowledge_bundle(
                self._ws,
                outputs=list(self._opts.get("outputs") or ["fused_pdf"]),
                variant=str(self._opts.get("variant") or "withAnswersRed"),
                layout_mode=str(self._opts.get("layoutMode") or "inline"),
                smart_pagination=bool(self._opts.get("smartPagination", True)),
                include_notes=bool(self._opts.get("includeNotes", True)),
                include_questions=bool(self._opts.get("includeQuestions", True)),
                include_note_images=bool(self._opts.get("includeNoteImages", True)),
            )
            self.done.emit(
                json.dumps(
                    {
                        "ok": True,
                        "paths": paths,
                        "files": [{"path": p, "name": Path(p).name} for p in paths],
                    },
                    ensure_ascii=False,
                )
            )
        except Exception as e:
            self.done.emit(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))


class DesktopBridge(QObject):
    captchaReady = Signal(str)
    loginDone = Signal(str)
    filtersReady = Signal(str)
    externalBanksLoaded = Signal(str)
    stateChanged = Signal(str)
    kernelProgress = Signal(int, str)
    kernelDone = Signal(str)
    windowStateChanged = Signal(bool)
    aiStateUpdated = Signal(str)
    aiProbeDone = Signal(str)
    aiTestDone = Signal(str)
    aiProgress = Signal(int, str)
    aiFusionDone = Signal(str)
    aiExportDone = Signal(str)
    builtinAiProgress = Signal(int, str)
    builtinAiStatusChanged = Signal(str)
    aiExplainDone = Signal(str)
    aiVariantsDone = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._client: CCTRClient | None = None
        self._workers: list[QThread] = []
        self._last_state_json = ""
        self._ai_ws = KnowledgeWorkspace()
        self._ai_study_state: dict = {
            "quizPicks": {},
            "selfMarks": {},
            "wrongIds": [],
            "explanations": {},
            "studyMode": "study",
        }
        self._builtin_dl_cancel: threading.Event | None = None
        self._restore_ai_state_file()
        try:
            cleanup_empty_legacy_output_dirs()
        except Exception:
            pass
        # 后台预热 OCR 模型，打开界面后验证码秒级填充
        if is_ocr_available():
            threading.Thread(target=lambda: recognize_captcha(b""), daemon=True).start()

    def stop_workers(self):
        if self._builtin_dl_cancel is not None:
            self._builtin_dl_cancel.set()
        for w in list(self._workers):
            try:
                w.quit()
                w.wait(2000)
            except Exception:
                pass

    def _keep_worker(self, w: QThread):
        self._workers.append(w)
        w_ref = weakref.ref(w)

        def _cleanup():
            obj = w_ref()
            if obj is not None:
                try:
                    self._workers.remove(obj)
                except ValueError:
                    pass
                obj.deleteLater()

        w.finished.connect(_cleanup)
        w.start()

    def _ensure_client(self) -> CCTRClient:
        if self._client is None:
            self._client = CCTRClient("", "", "")
        return self._client

    def _kernels_payload(self) -> dict:
        all_k = detect_all_kernels()
        return {
            "preferred": get_preferred_kernel(),
            "labels": [{"key": k, "label": lbl} for k, lbl in KERNEL_LABELS],
            "items": {
                k: {
                    "kind": v.kind,
                    "name": v.name,
                    "installed": v.installed,
                    "path": v.path,
                    "version": v.version,
                    "source": v.source,
                    "can_download": v.can_download,
                }
                for k, v in all_k.items()
            },
        }

    def _tasks_and_logs_payload(self) -> dict:
        tasks = get_all_tasks()
        logs = get_all_logs(limit=120)
        task_list = []
        for t in tasks:
            art = _task_artifact_path(t)
            total_q = 0
            first_title = ""
            for idx_c, cfg in enumerate(t.config):
                try:
                    p = Practice.from_json(cfg["practice"])
                    if idx_c == 0:
                        first_title = (p.practice_name or p.lesson_name) if p.courseid == "__local_bank__" else (p.lesson_name or p.practice_name)
                    if p.question_count:
                        total_q += p.question_count
                except Exception:
                    pass
            if len(t.config) > 1 and first_title:
                summary_title = f"{first_title} 等{len(t.config)}项"
            else:
                summary_title = first_title or f"任务 #{t.id}"
            task_list.append(
                {
                    "id": t.id,
                    "title": summary_title,
                    "username": t.username,
                    "school_id": t.school_id,
                    "status": t.status.value,
                    "export_type": t.export_type.value,
                    "create_time": t.create_time[:19].replace("T", " "),
                    "file_path": str(art) if art else "",
                    "file_name": art.name if art else "",
                    "file_size": _fmt_size(art),
                    "question_count": total_q,
                    "has_snapshot": (Path.home() / ".cctr_export" / "task_questions" / f"{t.id}.json").exists(),
                }
            )
        return {"tasks": task_list, "logs": logs}

    @Slot(result=str)
    def getInitialState(self) -> str:
        settings = load_settings()
        tasks_logs = self._tasks_and_logs_payload()
        bi_st = builtin_ai.status()
        self._last_builtin_running = bool(bi_st.get("running", False))
        payload = {
            "version": __version__,
            "ocrAvailable": is_ocr_available(),
            "darkMode": bool(settings.get("dark_mode", False)),
            "exportDir": str(get_export_dir()),
            "savedAccounts": get_saved_accounts(),
            "kernels": self._kernels_payload(),
            "plugins": list_registered_plugins(),
            "aiConfig": load_ai_config().to_dict(),
            "aiPresets": [{"key": k, **v} for k, v in PROVIDER_PRESETS.items()],
            "aiWebPresets": [{"key": k, "label": v[0], "url": v[1]} for k, v in WEB_ASSISTANT_PRESETS.items()],
            "aiScenarioPresets": [{"key": k, **v} for k, v in PROMPT_SCENARIO_PRESETS.items()],
            "aiCliAgents": probe_local_cli_agents(),
            "builtinAi": bi_st,
            "aiWorkspace": self._ai_ws_payload(),
            "aiStudyState": self._ai_study_state,
            **tasks_logs,
        }
        self._last_state_json = json.dumps(tasks_logs, ensure_ascii=False)
        return json.dumps(payload, ensure_ascii=False)

    def poll_state(self, force: bool = False):
        data = self._tasks_and_logs_payload()
        raw = json.dumps(data, ensure_ascii=False)
        if force or raw != self._last_state_json:
            self._last_state_json = raw
            self.stateChanged.emit(raw)
        # 实时同步内置 AI 5 分钟闲置休眠状态，避免前端一直假显示「运行中」
        try:
            bi_st = builtin_ai.status()
            cur_running = bool(bi_st.get("running", False))
            if cur_running != getattr(self, "_last_builtin_running", False):
                self._last_builtin_running = cur_running
                self.builtinAiStatusChanged.emit(json.dumps({"ok": True, "status": bi_st}, ensure_ascii=False))
        except Exception:
            pass

    @Slot()
    def fetchCaptcha(self):
        w = _CaptchaWorker(self._ensure_client())
        w.done.connect(self.captchaReady.emit)
        self._keep_worker(w)

    @Slot(str, str, str, str, bool)
    def login(self, school: str, username: str, password: str, captcha: str, auto_retry_ocr: bool):
        c = self._ensure_client()
        c.school_id = school.strip()
        c.username = username.strip()
        c.password = password.strip()
        w = _LoginWorker(c, captcha.strip(), auto_retry_ocr)

        def on_done(raw: str):
            try:
                data = json.loads(raw)
                if data.get("ok"):
                    data["savedAccounts"] = remember_saved_account(c.school_id, c.username)
                    raw = json.dumps(data, ensure_ascii=False)
            except Exception:
                pass
            self.loginDone.emit(raw)

        w.done.connect(on_done)
        self._keep_worker(w)

    @Slot(str, str, result=str)
    def removeSavedAccount(self, school: str, username: str) -> str:
        return json.dumps({"savedAccounts": remove_saved_account(school, username)}, ensure_ascii=False)

    @Slot(str)
    def openPlatformBrowser(self, platform_key: str):
        # 脱离 QWebChannel 同步 IPC 调用栈异步打开窗口，防止 Chromium 浏览器内核死锁导致白屏无法加载
        key = platform_key or "chaoxing"
        QTimer.singleShot(0, lambda k=key: self._show_platform_browser(k))

    def _show_platform_browser(self, platform_key: str):
        existing = getattr(self, "_platform_dlg", None)
        if existing is not None:
            try:
                if existing.isVisible():
                    _, url = PLATFORM_PRESETS.get(platform_key, PLATFORM_PRESETS["chaoxing"])
                    existing._navigate(url)
                    existing.raise_()
                    existing.activateWindow()
                    return
            except Exception:
                pass
        parent_w = self._main_win()
        dlg = PlatformBrowserDialog(parent_w, initial_key=platform_key)
        dlg.setModal(False)
        self._platform_dlg = dlg

        def _on_finished(_res: int):
            if getattr(dlg, "captured_practices", None):
                self.externalBanksLoaded.emit(
                    json.dumps(
                        {
                            "ok": True,
                            "sourceLabel": "学习通 / 雨课堂",
                            "practices": dlg.captured_practices,
                        },
                        ensure_ascii=False,
                    )
                )
            if getattr(self, "_platform_dlg", None) is dlg:
                self._platform_dlg = None

        dlg.finished.connect(_on_finished)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    @Slot()
    def importLocalFiles(self):
        parent_w = self._main_win()
        files, _ = QFileDialog.getOpenFileNames(
            parent_w,
            "导入题库文件（支持考试宝/磨题帮 Excel、Word、TXT、Markdown、JSON、CSV/Anki）",
            "",
            "题库文件 (*.xlsx *.docx *.txt *.md *.markdown *.json *.csv *.tsv);;所有文件 (*.*)",
        )
        if not files:
            return
        w = _ImportFilesWorker(files)

        def on_done(raw: str):
            res = json.loads(raw)
            res["sourceLabel"] = "本地导入题库"
            self.externalBanksLoaded.emit(json.dumps(res, ensure_ascii=False))

        w.done.connect(on_done)
        self._keep_worker(w)

    @Slot(str)
    def loadFilters(self, practice_json: str):
        p = Practice.from_json(practice_json)
        w = _FilterWorker(self._client, p)
        w.done.connect(self.filtersReady.emit)
        self._keep_worker(w)

    @Slot(str, result=str)
    def submitExport(self, payload_json: str) -> str:
        try:
            body = json.loads(payload_json)
            fmt = ExportType(body.get("format", "pdf"))
            variant = str(body.get("variant", "withAnswersRed"))
            practiced_only = bool(body.get("practicedOnly", False))
            smart_pagination = bool(body.get("smartPagination", True))
            chapters = [ChapterType.from_dict(c) for c in body.get("chapters", [])]
            qtypes = [QuestionType.from_dict(q) for q in body.get("questionTypes", [])]
            practices_json = body.get("practices", [])
            if not practices_json:
                return json.dumps({"ok": False, "error": "请至少选择一个练习"}, ensure_ascii=False)

            needs_cctr = any(
                Practice.from_json(pj).courseid != "__local_bank__"
                for pj in practices_json
            )
            if needs_cctr and (not self._client or not self._client.key):
                return json.dumps({"ok": False, "error": "会话已失效，请重新登录"}, ensure_ascii=False)

            config = [
                {
                    "practice": pj,
                    "chapters": [c.to_dict() for c in chapters],
                    "question_types": [q.to_dict() for q in qtypes],
                    "variant": variant,
                    "practiced_only": practiced_only,
                    "smart_pagination": smart_pagination,
                }
                for pj in practices_json
            ]
            school_id = self._client.school_id if (self._client and self._client.key) else "multi"
            username = self._client.username if (self._client and self._client.key) else "多平台工作台"
            auth_key = self._client.key if (self._client and self._client.key) else ""
            task_id = add_task(
                school_id,
                username,
                "",
                fmt,
                config,
                auth_key=auth_key,
            )
            engine.run_task(task_id)
            self.poll_state(force=True)
            return json.dumps({"ok": True, "taskId": task_id}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

    @Slot()
    def resetSession(self):
        if self._client:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None

    @Slot(int)
    def runTask(self, task_id: int):
        update_task_status(task_id, TaskStatus.WAITING)
        engine.run_task(task_id)
        self.poll_state(force=True)

    @Slot(int)
    def deleteTask(self, task_id: int):
        delete_task(task_id)
        self.poll_state(force=True)

    @Slot()
    def clearLogs(self):
        clear_all_logs()
        self.poll_state(force=True)

    @Slot(int)
    def openTaskFile(self, task_id: int):
        for t in get_all_tasks():
            if t.id == task_id:
                art = _task_artifact_path(t)
                if art and art.exists():
                    self._open_local(art)
                    return
        self.openTaskDir(task_id)

    @Slot(int)
    def openTaskDir(self, task_id: int):
        for t in get_all_tasks():
            if t.id == task_id:
                art = _task_artifact_path(t)
                if art and art.exists():
                    if os.name == "nt":
                        subprocess.Popen(["explorer", "/select,", str(art)])
                    else:
                        self._open_local(art.parent)
                    return
        self.openExportDir()

    @Slot()
    def openExportDir(self):
        self._open_local(get_export_dir())

    @Slot(result=str)
    def chooseExportDir(self) -> str:
        current = str(get_export_dir())
        parent_w = self.parent() if isinstance(self.parent(), QMainWindow) else None
        chosen = QFileDialog.getExistingDirectory(parent_w, "选择默认导出保存文件夹", current)
        if not chosen:
            return json.dumps({"ok": False, "exportDir": current}, ensure_ascii=False)
        saved = set_export_dir(chosen)
        return json.dumps({"ok": True, "exportDir": str(saved)}, ensure_ascii=False)

    def _open_local(self, target: Path):
        if os.name == "nt":
            os.startfile(str(target))
        else:
            subprocess.Popen(["xdg-open", str(target)])

    @Slot(str, result=str)
    def selectKernel(self, kind: str) -> str:
        set_preferred_kernel(kind)
        return json.dumps(self._kernels_payload(), ensure_ascii=False)

    @Slot(result=str)
    def detectKernels(self) -> str:
        return json.dumps(self._kernels_payload(), ensure_ascii=False)

    @Slot(str)
    def downloadKernel(self, kind: str):
        target = "chromium" if kind == "auto" else kind
        w = _KernelWorker(target)
        w.progress.connect(self.kernelProgress.emit)

        def on_done(res_json: str):
            data = json.loads(res_json)
            data["kernels"] = self._kernels_payload()
            self.kernelDone.emit(json.dumps(data, ensure_ascii=False))

        w.done.connect(on_done)
        self._keep_worker(w)

    @Slot(bool)
    def setDarkMode(self, dark: bool):
        save_settings({"dark_mode": bool(dark)})

    # ── v5 AI 多模态考点融合插件桥接方法 ───────────────────────────────────

    def _ai_ws_payload(self) -> dict:
        ws = self._ai_ws
        q_briefs = [
            {
                "id": q.id,
                "question_type": q.question_type,
                "chapter_name": q.chapter_name,
                "subject_name": q.subject_name,
                "stem_preview": html_to_plain_text(q.subject_html)[:220],
                "answer_preview": html_to_plain_text(q.answer)[:110],
                "analysis_preview": html_to_plain_text(q.analysis_html)[:160],
                "options_preview": [
                    {
                        "label": chr(65 + idx) if q.is_choice else str(idx + 1),
                        "text": html_to_plain_text(o.html)[:80],
                        "is_true": bool(o.is_true),
                    }
                    for idx, o in enumerate((q.options or [])[:6])
                ],
            }
            for q in ws.questions
        ]
        notes_brief = [
            {
                "id": n.id,
                "title": n.title,
                "source_type": n.source_type,
                "source_path": n.source_path,
                "raw_preview": (n.raw_text or "")[:240],
                "image_data_uri": n.image_data_uri,
                "ocr_summary": n.ocr_summary,
                "key_points": n.key_points,
                "formulas": n.formulas,
                "suggested_topic": n.suggested_topic,
            }
            for n in ws.notes
        ]
        raw_rep = dict(ws.preprocess_report or {})
        clean_rep = {k: v for k, v in raw_rep.items() if not str(k).startswith("_")}
        return {
            "title": ws.title,
            "source_label": ws.source_label,
            "questionCount": len(ws.questions),
            "questions": q_briefs,
            "notes": notes_brief,
            "topics": [t.to_dict() for t in ws.topics],
            "preprocess_report": clean_rep,
        }

    def _ai_state_file(self) -> Path:
        p = Path.home() / ".cctr_export" / "ai_workspace_state.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def _save_ai_state_file(self):
        try:
            p = self._ai_state_file()
            if not self._ai_ws.questions and not self._ai_ws.notes and not self._ai_ws.topics:
                p.unlink(missing_ok=True)
                return
            ws_dict = self._ai_ws.to_dict()
            rep = ws_dict.get("preprocess_report") or {}
            if isinstance(rep, dict):
                ws_dict["preprocess_report"] = {k: v for k, v in rep.items() if not str(k).startswith("_")}
            ws_dict["studyState"] = self._ai_study_state
            tmp = p.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(ws_dict, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, p)
        except Exception:
            pass

    def _restore_ai_state_file(self):
        try:
            p = Path.home() / ".cctr_export" / "ai_workspace_state.json"
            if not p.is_file():
                return
            raw = p.read_text(encoding="utf-8")
            data = json.loads(raw)
            self._ai_ws = load_workspace_from_json(raw)
            st = data.get("studyState")
            if isinstance(st, dict):
                self._ai_study_state = {
                    "quizPicks": dict(st.get("quizPicks") or {}),
                    "selfMarks": dict(st.get("selfMarks") or {}),
                    "wrongIds": list(st.get("wrongIds") or []),
                    "explanations": dict(st.get("explanations") or {}),
                    "studyMode": str(st.get("studyMode") or "study"),
                }
        except Exception:
            pass

    def _emit_ai_ws(self):
        if self._ai_ws.questions or self._ai_ws.notes:
            preprocess_workspace_materials(self._ai_ws)
        else:
            self._ai_ws.preprocess_report = {}
        self._save_ai_state_file()
        self.aiStateUpdated.emit(json.dumps(self._ai_ws_payload(), ensure_ascii=False))

    @Slot(str, result=str)
    def saveAiStudyState(self, payload_json: str) -> str:
        try:
            data = json.loads(payload_json or "{}")
            if isinstance(data, dict):
                self._ai_study_state = {
                    "quizPicks": dict(data.get("quizPicks") or {}),
                    "selfMarks": dict(data.get("selfMarks") or {}),
                    "wrongIds": list(data.get("wrongIds") or []),
                    "explanations": dict(data.get("explanations") or {}),
                    "studyMode": str(data.get("studyMode") or "study"),
                }
                self._save_ai_state_file()
            return json.dumps({"ok": True}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, result=str)
    def loadDemoSampleQuestions(self, target: str = "all") -> str:
        """一键载入 5 道跨学科高频演示真题 + 1 份课堂笔记，便于首次零账号完整体验。"""
        try:
            demo_qs = [
                Question(
                    id="demo_calc_01",
                    question_type="单选题",
                    subject_html="已知函数 f(x) 在 x = 0 处连续，且 lim_{x->0} f(x)/x = 2，则 f'(0) 的值为（ ）。",
                    answer="C",
                    has_options=True,
                    options=[
                        Option(is_true=False, html="0"),
                        Option(is_true=False, html="1"),
                        Option(is_true=True, html="2"),
                        Option(is_true=False, html="不存在"),
                    ],
                    subject_name="高等数学演示库",
                    chapter_name="第一章 极限与导数",
                    analysis_html="由连续性知 f(0) = lim f(x) = 0，因此导数定义 lim [f(x)-f(0)]/x = 2。",
                    is_choice=True,
                ),
                Question(
                    id="demo_ds_02",
                    question_type="单选题",
                    subject_html="对包含 n 个顶点的连通无向图进行深度优先搜索（DFS），若采用邻接表存储，其时间复杂度为（ ）。",
                    answer="B",
                    has_options=True,
                    options=[
                        Option(is_true=False, html="O(n^2)"),
                        Option(is_true=True, html="O(n + e)"),
                        Option(is_true=False, html="O(n log n)"),
                        Option(is_true=False, html="O(e log n)"),
                    ],
                    subject_name="数据结构演示库",
                    chapter_name="图与遍历算法",
                    analysis_html="邻接表遍历每个顶点与每条边各访问常数次，总复杂度 O(|V|+|E|)。",
                    is_choice=True,
                ),
                Question(
                    id="demo_net_03",
                    question_type="多选题",
                    subject_html="以下关于 TCP 协议拥塞控制机制的描述，正确的有（ ）。",
                    answer="ABD",
                    has_options=True,
                    options=[
                        Option(is_true=True, html="慢开始阶段拥塞窗口 cwnd 按指数规律增长"),
                        Option(is_true=True, html="收到三个重复 ACK 时触发快重传与快恢复"),
                        Option(is_true=False, html="TCP 流量控制和拥塞控制使用完全相同的窗口发送指令"),
                        Option(is_true=True, html="拥塞避免阶段每个 RTT 使 cwnd 线性加 1"),
                    ],
                    subject_name="计算机网络演示库",
                    chapter_name="传输层拥塞控制",
                    analysis_html="流量控制针对接收方缓存（rwnd），拥塞控制针对全网链路负载（cwnd），二者协同但含义不同。",
                    is_choice=True,
                ),
                Question(
                    id="demo_os_04",
                    question_type="判断题",
                    subject_html="在操作系统的页面置换算法中，LRU（最近最久未使用）算法属于堆栈式算法，不会出现 Belady 异常。",
                    answer="正确",
                    has_options=True,
                    options=[
                        Option(is_true=True, html="正确"),
                        Option(is_true=False, html="错误"),
                    ],
                    subject_name="操作系统演示库",
                    chapter_name="虚拟内存管理",
                    analysis_html="栈算法满足包含性质：分配 M+1 个物理块时的驻留页集合始终包含分配 M 个块时的集合，因此无 Belady 异常。",
                    is_choice=True,
                ),
                Question(
                    id="demo_la_05",
                    question_type="简答题",
                    subject_html="简述线性代数中实对称矩阵的两个核心正交性质，并说明其几何意义。",
                    answer="① 实对称矩阵的特征值全部为实数；② 属于不同特征值的特征向量彼此正交，且必可正交对角化。",
                    has_options=False,
                    options=[],
                    subject_name="线性代数演示库",
                    chapter_name="特征值与二次型",
                    analysis_html="几何上对应正交变换将二次型旋转至主轴坐标系，消去交叉项。",
                    is_choice=False,
                ),
            ]
            demo_note = NoteItem(
                id="demo_note_01",
                title="考前冲刺高频结论与易错点笔记",
                source_type="md",
                raw_text=(
                    "# 考前核心要点汇总\n"
                    "- 极限与导数：利用 f(0)=0 判定分段/比值极限处的导数定义。\n"
                    "- 图遍历复杂度：邻接表为 O(n+e)，邻接矩阵为 O(n^2)。\n"
                    "- TCP 拥塞控制：慢开始指数增长 -> ssthresh 门限转线性 -> 快重传触发快恢复。\n"
                    "- 虚拟内存：FIFO 可能出现 Belady 异常，LRU 与 OPT 属于堆栈算法不会出现。"
                ),
                formulas=[
                    "f'(0) = lim_{x->0} (f(x) - f(0)) / x",
                    "T_DFS(邻接表) = O(n + e)",
                ],
                suggested_topic="考前核心要点",
            )
            pract = save_local_bank("知卷高数计算机 5 题演示库", "演示样题", demo_qs, bank_id="zhijuan_demo_5q")
            self._ai_ws = offline_classify_and_fuse(demo_qs, [demo_note], title="知卷 5 题融合演示讲义")
            self._ai_ws.source_label = "演示样题 + 课堂笔记"
            self._ai_study_state = {
                "quizPicks": {},
                "selfMarks": {},
                "wrongIds": [],
                "explanations": {},
                "studyMode": "quiz",
            }
            self._emit_ai_ws()
            if target != "ai":
                self.externalBanksLoaded.emit(
                    json.dumps(
                        {
                            "ok": True,
                            "sourceLabel": "演示样题",
                            "practices": [{"id": pract.id, "lesson_name": pract.lesson_name, "practice_name": pract.practice_name, "question_count": pract.question_count, "json": pract.to_json()}],
                        },
                        ensure_ascii=False,
                    )
                )
            return json.dumps({"ok": True, "questionCount": len(demo_qs), "topicCount": len(self._ai_ws.topics)}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

    @Slot(result=str)
    def preprocessAiMaterials(self) -> str:
        try:
            if not self._ai_ws.questions and not self._ai_ws.notes:
                return json.dumps({"ok": False, "error": "请先导入或载入题库/课堂笔记"}, ensure_ascii=False)
            report = preprocess_workspace_materials(self._ai_ws)
            self._emit_ai_ws()
            return json.dumps({"ok": True, "summary": report.get("summary_text", ""), "report": {k: v for k, v in report.items() if not str(k).startswith("_")}}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, result=str)
    def saveAiPluginConfig(self, cfg_json: str) -> str:
        try:
            prof = save_ai_config(ModelProfile.from_dict(json.loads(cfg_json)))
            return json.dumps({"ok": True, "config": prof.to_dict()}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str)
    def probeOllamaModels(self, base_url: str):
        w = _AiProbeWorker(base_url)
        w.done.connect(self.aiProbeDone.emit)
        self._keep_worker(w)

    @Slot(str)
    def testAiModel(self, cfg_json: str):
        try:
            prof = save_ai_config(ModelProfile.from_dict(json.loads(cfg_json)))
            if prof.preset == "builtin_local":
                mkey = prof.model if prof.model in BUILTIN_MODELS else ""
                prof = builtin_ai.get_model_profile(mkey, custom_prompt=prof.custom_prompt)
        except Exception as e:
            self.aiTestDone.emit(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return
        w = _AiTestWorker(prof)
        w.done.connect(self.aiTestDone.emit)
        self._keep_worker(w)

    @Slot(int, result=str)
    def loadAiFromTask(self, task_id: int) -> str:
        try:
            title, qs = load_questions_from_task_snapshot(task_id)
            self._ai_ws.title = title or f"任务 #{task_id}"
            self._ai_ws.source_label = f"已导出任务 #{task_id}"
            self._ai_ws.questions = qs
            self._ai_ws.topics = []
            self._emit_ai_ws()
            return json.dumps({"ok": True, "title": self._ai_ws.title, "count": len(qs)}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str)
    def loadAiFromPractices(self, practices_json_list: str):
        try:
            plist = json.loads(practices_json_list)
            if not plist:
                self.aiFusionDone.emit(json.dumps({"ok": False, "error": "工作台当前尚未勾选练习"}, ensure_ascii=False))
                return
        except Exception as e:
            self.aiFusionDone.emit(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return
        w = _AiLoadPracticesWorker(self._client, plist)

        def on_loaded(title: str, qs: list, err: str):
            if err or not qs:
                self.aiFusionDone.emit(json.dumps({"ok": False, "error": err or "未读取到题目"}, ensure_ascii=False))
                return
            self._ai_ws.title = title or "工作台题库"
            self._ai_ws.source_label = "工作台已选练习"
            self._ai_ws.questions = qs
            self._ai_ws.topics = []
            self._emit_ai_ws()
            self.aiFusionDone.emit(json.dumps({"ok": True, "loadedOnly": True, "message": f"已载入「{self._ai_ws.title}」共 {len(qs)} 道题"}, ensure_ascii=False))

        w.done.connect(on_loaded)
        self._keep_worker(w)

    @Slot()
    def importAiQuestionFiles(self):
        QTimer.singleShot(0, self._pick_ai_question_files)

    def _pick_ai_question_files(self):
        parent_w = self._main_win()
        files, _ = QFileDialog.getOpenFileNames(
            parent_w,
            "导入题库或 v5 知识图谱 JSON",
            "",
            "题库与知识图谱 (*.json *.xlsx *.docx *.md *.markdown *.txt *.csv *.tsv);;所有文件 (*.*)",
        )
        if not files:
            return
        loaded_qs = []
        titles = []
        errors = []
        for fp in files:
            try:
                p = Path(fp)
                if p.suffix.lower() == ".json":
                    raw = p.read_text(encoding="utf-8-sig")
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict) and "topics" in parsed and "questions" in parsed:
                        self._ai_ws = load_workspace_from_json(raw)
                        self._emit_ai_ws()
                        self.aiFusionDone.emit(json.dumps({"ok": True, "loadedOnly": True, "message": f"已恢复知识图谱「{self._ai_ws.title}」（{len(self._ai_ws.topics)} 考点 / {len(self._ai_ws.questions)} 题）"}, ensure_ascii=False))
                        return
                title, qs = import_questions_from_file(fp)
                titles.append(title)
                loaded_qs.extend(qs)
            except Exception as e:
                errors.append(f"{Path(fp).name}: {e}")
        if loaded_qs:
            self._ai_ws.title = titles[0] if len(titles) == 1 else f"{titles[0]} 等{len(titles)}份"
            self._ai_ws.source_label = "本地导入题库"
            self._ai_ws.questions = loaded_qs
            self._ai_ws.topics = []
            self._emit_ai_ws()
            self.aiFusionDone.emit(json.dumps({"ok": True, "loadedOnly": True, "message": f"已载入 {len(loaded_qs)} 道题目"}, ensure_ascii=False))
        elif errors:
            self.aiFusionDone.emit(json.dumps({"ok": False, "error": errors[0]}, ensure_ascii=False))

    @Slot()
    def importAiNoteFiles(self):
        QTimer.singleShot(0, self._pick_ai_note_files)

    def _pick_ai_note_files(self):
        parent_w = self._main_win()
        files, _ = QFileDialog.getOpenFileNames(
            parent_w,
            "导入课堂笔记、板书拍照或课件讲义",
            "",
            "笔记与板书 (*.png *.jpg *.jpeg *.webp *.bmp *.pdf *.pptx *.docx *.md *.markdown *.txt);;所有文件 (*.*)",
        )
        if not files:
            return
        added = 0
        errors = []
        for fp in files:
            try:
                note = import_note_file(fp)
                self._ai_ws.notes.append(note)
                added += 1
            except Exception as e:
                errors.append(f"{Path(fp).name}: {e}")
        self._emit_ai_ws()
        if added:
            self.aiFusionDone.emit(json.dumps({"ok": True, "loadedOnly": True, "message": f"已导入 {added} 份课堂笔记/板书"}, ensure_ascii=False))
        elif errors:
            self.aiFusionDone.emit(json.dumps({"ok": False, "error": errors[0]}, ensure_ascii=False))

    @Slot(str, str, result=str)
    def addAiManualNote(self, title: str, text: str) -> str:
        t = (title or "").strip() or f"手动笔记 {len(self._ai_ws.notes) + 1}"
        body = (text or "").strip()
        if not body:
            return json.dumps({"ok": False, "error": "笔记内容不能为空"}, ensure_ascii=False)
        self._ai_ws.notes.append(NoteItem(id=f"note_{uuid.uuid4().hex[:8]}", title=t, source_type="txt", raw_text=body))
        self._emit_ai_ws()
        return json.dumps({"ok": True}, ensure_ascii=False)

    @Slot(str, result=str)
    def removeAiNote(self, note_id: str) -> str:
        self._ai_ws.notes = [n for n in self._ai_ws.notes if n.id != note_id]
        for tp in self._ai_ws.topics:
            tp.note_ids = [nid for nid in tp.note_ids if nid != note_id]
        self._emit_ai_ws()
        return json.dumps({"ok": True}, ensure_ascii=False)

    @Slot(str, str)
    def analyzeSingleAiNote(self, note_id: str, cfg_json: str):
        note = next((n for n in self._ai_ws.notes if n.id == note_id), None)
        if not note:
            self.aiFusionDone.emit(json.dumps({"ok": False, "error": "未找到该条课堂笔记"}, ensure_ascii=False))
            return
        try:
            raw_cfg = json.loads(cfg_json or "{}")
        except Exception:
            raw_cfg = {}
        use_builtin_req = bool(raw_cfg.pop("_useBuiltin", False))
        req_model_key = str(raw_cfg.pop("_builtinModelKey", "") or "").strip()
        prof = save_ai_config(ModelProfile.from_dict(raw_cfg))

        use_builtin = use_builtin_req or prof.preset == "builtin_local" or (
            not prof.api_key and prof.provider == "openai" and bool(builtin_ai.status().get("readyModels"))
        )
        chosen_key = req_model_key or (prof.model if prof.preset == "builtin_local" else "") or builtin_ai.default_ready_model_key()
        if use_builtin:
            if note.source_type == "image":
                if not BUILTIN_MODELS.get(chosen_key, {}).get("vision"):
                    vl_ready = next((k for k in ("qwen25_vl_3b", "qwen25_vl_7b") if is_model_ready(k)), "")
                    if vl_ready:
                        chosen_key = vl_ready
                    else:
                        self.aiFusionDone.emit(
                            json.dumps(
                                {
                                    "ok": False,
                                    "error": "识别黑板/手写照片需启用图文模型：请在下方卡片选择『全能图文 · Qwen2.5-VL-3B』一键下载后即可离线识图",
                                },
                                ensure_ascii=False,
                            )
                        )
                        return
            elif not is_model_ready(chosen_key):
                ready_list = builtin_ai.status().get("readyModels") or []
                if ready_list:
                    chosen_key = ready_list[0]
                else:
                    self.aiFusionDone.emit(json.dumps({"ok": False, "error": "请先点击『✨ 一键开启内置 AI』完成模型准备"}, ensure_ascii=False))
                    return

        w = _AiNoteAnalyzeWorker(note, prof, use_builtin=use_builtin, model_key=chosen_key)

        def on_done(nid: str, updated, err: str):
            if use_builtin:
                self.builtinAiStatusChanged.emit(json.dumps({"ok": True, "status": builtin_ai.status()}, ensure_ascii=False))
            if err or updated is None:
                self._emit_ai_ws()
                self.aiFusionDone.emit(json.dumps({"ok": False, "error": err or "解析失败"}, ensure_ascii=False))
                return
            self._ai_ws.notes = [updated if n.id == nid else n for n in self._ai_ws.notes]
            self._emit_ai_ws()
            self.aiFusionDone.emit(json.dumps({"ok": True, "loadedOnly": True, "message": f"已完成笔记「{updated.title}」的智能提炼"}, ensure_ascii=False))

        w.done.connect(on_done)
        self._keep_worker(w)

    @Slot(result=str)
    def getBuiltinAiStatus(self) -> str:
        return json.dumps({"ok": True, **builtin_ai.status()}, ensure_ascii=False)

    @Slot(str)
    def downloadBuiltinAi(self, model_key: str):
        key = (model_key or "").strip() or builtin_ai.default_ready_model_key()
        if self._builtin_dl_cancel is not None:
            self._builtin_dl_cancel.set()
        cancel_ev = threading.Event()
        self._builtin_dl_cancel = cancel_ev
        w = _BuiltinAiDownloadWorker(key, cancel_ev)
        w.progress.connect(self.builtinAiProgress.emit)

        def on_done(raw: str):
            self.builtinAiStatusChanged.emit(raw)

        w.done.connect(on_done)
        self._keep_worker(w)

    @Slot(result=str)
    def cancelBuiltinAiDownload(self) -> str:
        if self._builtin_dl_cancel is not None:
            self._builtin_dl_cancel.set()
        return json.dumps({"ok": True}, ensure_ascii=False)

    @Slot(str, result=str)
    def deleteBuiltinAiModel(self, model_key: str) -> str:
        try:
            st = {"ok": True, "status": builtin_ai.delete_model(model_key)}
            self.builtinAiStatusChanged.emit(json.dumps(st, ensure_ascii=False))
            return json.dumps(st, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

    @Slot(result=str)
    def stopBuiltinAi(self) -> str:
        builtin_ai.stop()
        st = {"ok": True, **builtin_ai.status()}
        self.builtinAiStatusChanged.emit(json.dumps(st, ensure_ascii=False))
        return json.dumps(st, ensure_ascii=False)

    @Slot()
    def importCustomGgufModel(self):
        QTimer.singleShot(0, self._pick_custom_gguf)

    def _pick_custom_gguf(self):
        fp, _ = QFileDialog.getOpenFileName(
            self._main_win(),
            "选择本地 GGUF 模型文件",
            "",
            "GGUF 模型文件 (*.gguf);;所有文件 (*.*)",
        )
        if not fp:
            return
        try:
            ent = import_custom_gguf(fp)
            st = {"ok": True, "imported": ent, "status": builtin_ai.status()}
            self.builtinAiStatusChanged.emit(json.dumps(st, ensure_ascii=False))
        except Exception as e:
            self.builtinAiStatusChanged.emit(json.dumps({"ok": False, "error": str(e), "status": builtin_ai.status()}, ensure_ascii=False))

    @Slot(str)
    def runAiFusion(self, payload_json: str):
        try:
            body = json.loads(payload_json)
            if not self._ai_ws.questions:
                self.aiFusionDone.emit(json.dumps({"ok": False, "error": "请先导入或从归档/工作台载入一套题库"}, ensure_ascii=False))
                return
            mode = str(body.get("mode") or "ai")
            scenario = str(body.get("scenario") or "standard")
            model_key = str(body.get("modelKey") or "").strip()
            title = str(body.get("title") or self._ai_ws.title or "考点智能融合").strip()
            prof = save_ai_config(ModelProfile.from_dict(body.get("profile") or {}))
        except Exception as e:
            self.aiFusionDone.emit(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        w = _AiFusionWorker(self._ai_ws.questions, self._ai_ws.notes, prof, mode, title, scenario=scenario, model_key=model_key)
        w.progress.connect(self.aiProgress.emit)

        def on_done(ws, err: str):
            if err or ws is None:
                self.aiFusionDone.emit(json.dumps({"ok": False, "error": err or "分类融合失败"}, ensure_ascii=False))
                return
            self._ai_ws = ws
            self._emit_ai_ws()
            if mode == "builtin":
                self.builtinAiStatusChanged.emit(json.dumps({"ok": True, "status": builtin_ai.status()}, ensure_ascii=False))
            self.aiFusionDone.emit(
                json.dumps(
                    {
                        "ok": True,
                        "message": f"完成按考点分类：共 {len(ws.topics)} 个考点 / {len(ws.questions)} 题 / {len(ws.notes)} 份笔记",
                    },
                    ensure_ascii=False,
                )
            )

        w.done.connect(on_done)
        self._keep_worker(w)

    @Slot(str)
    def explainAiQuestion(self, payload_json: str):
        qid = ""
        try:
            body = json.loads(payload_json)
            qid = str(body.get("qid") or "").strip()
            q = next((x for x in self._ai_ws.questions if x.id == qid), None)
            if not q:
                self.aiExplainDone.emit(json.dumps({"ok": False, "qid": qid, "error": "未找到该题目"}, ensure_ascii=False))
                return
            topic = next((t for t in self._ai_ws.topics if qid in (t.question_ids or [])), None)
            follow_up = str(body.get("followUp") or "")
            history = body.get("history") or []
            use_builtin = bool(body.get("useBuiltin", True))
            model_key = str(body.get("modelKey") or "").strip()
            prof = ModelProfile.from_dict(body.get("profile") or load_ai_config().to_dict())
            if use_builtin and not builtin_ai.status().get("readyModels"):
                # 若内置模型尚未下载，自动尝试回退到用户已配置的云端/Ollama模型（若可用）
                if prof.api_key or prof.provider in ("ollama", "cli"):
                    use_builtin = False
                else:
                    self.aiExplainDone.emit(json.dumps({"ok": False, "qid": qid, "error": "请先点击 Step 2「✨ 一键开启内置 AI」或填入 API Key"}, ensure_ascii=False))
                    return
        except Exception as e:
            self.aiExplainDone.emit(json.dumps({"ok": False, "qid": qid, "error": str(e)}, ensure_ascii=False))
            return

        w = _AiExplainWorker(q, topic, self._ai_ws.notes, prof, follow_up=follow_up, history=history, use_builtin=use_builtin, model_key=model_key)

        def on_done(raw: str):
            if use_builtin:
                self.builtinAiStatusChanged.emit(json.dumps({"ok": True, "status": builtin_ai.status()}, ensure_ascii=False))
            self.aiExplainDone.emit(raw)

        w.done.connect(on_done)
        self._keep_worker(w)

    @Slot(str)
    def generateTopicVariants(self, payload_json: str):
        try:
            body = json.loads(payload_json)
            tid = str(body.get("topicId") or "").strip()
            topic = next((t for t in self._ai_ws.topics if t.id == tid), None)
            if not topic:
                self.aiVariantsDone.emit(json.dumps({"ok": False, "topicId": tid, "error": "未找到当前考点"}, ensure_ascii=False))
                return
            count = int(body.get("count") or 2)
            use_builtin = bool(body.get("useBuiltin", True))
            model_key = str(body.get("modelKey") or "").strip()
            prof = ModelProfile.from_dict(body.get("profile") or load_ai_config().to_dict())
            if use_builtin and not builtin_ai.status().get("readyModels"):
                if prof.api_key or prof.provider in ("ollama", "cli"):
                    use_builtin = False
                else:
                    self.aiVariantsDone.emit(json.dumps({"ok": False, "topicId": tid, "error": "请先点击「✨ 一键开启内置 AI」或配置云端模型"}, ensure_ascii=False))
                    return
            q_by_id = {q.id: q for q in self._ai_ws.questions}
            samples = [q_by_id[qid] for qid in (topic.question_ids or [])[:5] if qid in q_by_id]
        except Exception as e:
            self.aiVariantsDone.emit(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return

        w = _AiVariantGenWorker(topic, samples, prof, count=count, use_builtin=use_builtin, model_key=model_key)

        def on_done(target_tid: str, new_qs: list, err: str):
            if err or not new_qs:
                self.aiVariantsDone.emit(json.dumps({"ok": False, "topicId": target_tid, "error": err or "生成失败"}, ensure_ascii=False))
                return
            self._ai_ws.questions.extend(new_qs)
            for tp in self._ai_ws.topics:
                if tp.id == target_tid:
                    tp.question_ids.extend(nq.id for nq in new_qs)
                    break
            self._emit_ai_ws()
            if use_builtin:
                self.builtinAiStatusChanged.emit(json.dumps({"ok": True, "status": builtin_ai.status()}, ensure_ascii=False))
            self.aiVariantsDone.emit(json.dumps({"ok": True, "topicId": target_tid, "added": len(new_qs), "message": f"已为本考点新生成 {len(new_qs)} 道变式练手题！"}, ensure_ascii=False))

        w.done.connect(on_done)
        self._keep_worker(w)

    @Slot(str, result=str)
    def syncAiTopics(self, payload_json: str) -> str:
        try:
            data = json.loads(payload_json)
            if "title" in data and str(data["title"]).strip():
                self._ai_ws.title = str(data["title"]).strip()
            if isinstance(data.get("topics"), list):
                self._ai_ws.topics = [KnowledgeTopic.from_dict(t) for t in data["topics"]]
            self._save_ai_state_file()
            # 静默更新状态，避免编辑考点文本框时反向触发整卡重绘造成失焦回弹
            return json.dumps({"ok": True, "topicCount": len(self._ai_ws.topics)}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

    @Slot()
    def importAiAnyFiles(self):
        QTimer.singleShot(0, self._pick_ai_any_files)

    def _pick_ai_any_files(self):
        parent_w = self._main_win()
        files, _ = QFileDialog.getOpenFileNames(
            parent_w,
            "导入题库、课堂笔记、板书拍照或知识图谱",
            "",
            "全部支持格式 (*.xlsx *.docx *.pdf *.pptx *.png *.jpg *.jpeg *.webp *.bmp *.md *.markdown *.txt *.json *.csv *.tsv);;所有文件 (*.*)",
        )
        if files:
            self.handleDroppedPaths(files, "auto")

    @Slot(str, result=str)
    def clearAiWorkspace(self, target: str = "all") -> str:
        t = (target or "all").strip().lower()
        if t == "notes":
            self._ai_ws.notes = []
        elif t == "topics":
            self._ai_ws.topics = []
        else:
            self._ai_ws = KnowledgeWorkspace()
            self._ai_study_state = {
                "quizPicks": {},
                "selfMarks": {},
                "wrongIds": [],
                "explanations": {},
                "studyMode": "study",
            }
        self._emit_ai_ws()
        return json.dumps({"ok": True}, ensure_ascii=False)

    @Slot(str)
    def exportAiBundle(self, payload_json: str):
        try:
            body = json.loads(payload_json)
            if isinstance(body.get("topics"), list):
                self._ai_ws.topics = [KnowledgeTopic.from_dict(t) for t in body["topics"]]
            if body.get("title"):
                self._ai_ws.title = str(body["title"]).strip()
            self._save_ai_state_file()
            ws_copy = copy.deepcopy(self._ai_ws)
            filter_qids = body.get("questionIds")
            if isinstance(filter_qids, list) and filter_qids:
                allowed = {str(x) for x in filter_qids}
                ws_copy.questions = [q for q in ws_copy.questions if q.id in allowed]
                kept_topics = []
                for tp in ws_copy.topics:
                    tp.question_ids = [qid for qid in tp.question_ids if qid in allowed]
                    if tp.question_ids:
                        kept_topics.append(tp)
                ws_copy.topics = kept_topics
                if body.get("customTitle"):
                    ws_copy.title = str(body["customTitle"]).strip()
        except Exception as e:
            self.aiExportDone.emit(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return
        w = _AiExportWorker(ws_copy, body)

        def on_export_done(raw: str):
            try:
                res = json.loads(raw)
                if res.get("ok"):
                    ext_map = {
                        ".pdf": ExportType.PDF,
                        ".docx": ExportType.DOCX,
                        ".xlsx": ExportType.XLSX,
                        ".tsv": ExportType.ANKI,
                        ".md": ExportType.MD,
                        ".json": ExportType.JSON,
                        ".zip": ExportType.ZIP,
                        ".html": ExportType.MD,
                    }
                    src_tag = "错题本导出" if body.get("customTitle") else "AI 考点工坊"
                    for item in res.get("files") or []:
                        fpath = str(item.get("path") or "")
                        if not fpath:
                            continue
                        etype = ext_map.get(Path(fpath).suffix.lower(), ExportType.MD)
                        record_completed_export(
                            etype,
                            ws_copy.title or Path(fpath).stem,
                            fpath,
                            source_tag=src_tag,
                            question_count=len(ws_copy.questions),
                        )
                    self.poll_state(force=True)
            except Exception:
                pass
            self.aiExportDone.emit(raw)

        w.done.connect(on_export_done)
        self._keep_worker(w)

    def handleDroppedPaths(self, paths: list[str], zone: str = "auto"):
        if not paths:
            return
        z = (zone or "auto").strip().lower()
        w = _DroppedFilesWorker(paths, z)

        def on_done(target_zone: str, res):
            if target_zone == "workspace":
                self.externalBanksLoaded.emit(json.dumps(res, ensure_ascii=False))
                return
            if not isinstance(res, dict):
                self.aiFusionDone.emit(json.dumps({"ok": False, "error": "拖拽解析失败"}, ensure_ascii=False))
                return
            msgs = []
            restored = res.get("restored_ws")
            qs = res.get("questions") or []
            q_titles = res.get("question_titles") or []
            notes = res.get("notes") or []
            errors = res.get("errors") or []

            if restored is not None:
                self._ai_ws = restored
                msgs.append(f"恢复图谱「{restored.title}」")
            if qs:
                self._ai_ws.title = q_titles[0] if len(q_titles) == 1 else f"{q_titles[0]} 等{len(q_titles)}份"
                self._ai_ws.source_label = "拖拽导入题库"
                self._ai_ws.questions = qs
                self._ai_ws.topics = []
                msgs.append(f"载入题库 {len(qs)} 题")
            if notes:
                self._ai_ws.notes.extend(notes)
                msgs.append(f"加入资料/板书 {len(notes)} 份")
            if msgs:
                self._emit_ai_ws()
                summary = "已通过拖拽" + "、".join(msgs)
                if errors:
                    summary += f"（另有 {len(errors)} 个文件跳过）"
                self.aiFusionDone.emit(json.dumps({"ok": True, "loadedOnly": True, "message": summary}, ensure_ascii=False))
            else:
                self.aiFusionDone.emit(json.dumps({"ok": False, "error": (errors[0] if errors else "未识别到支持的题库或课堂笔记格式")}, ensure_ascii=False))

        w.done.connect(on_done)
        self._keep_worker(w)

    @Slot(str, str, result=str)
    def pasteAiClipboardImage(self, title: str, data_uri: str) -> str:
        try:
            note = import_note_from_data_uri(title, data_uri)
            self._ai_ws.notes.append(note)
            self._emit_ai_ws()
            return json.dumps({"ok": True, "message": f"已粘贴截图「{note.title}」"}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

    @Slot(result=str)
    def detectLocalCliAgents(self) -> str:
        return json.dumps({"ok": True, "agents": probe_local_cli_agents()}, ensure_ascii=False)

    @Slot(str, result=str)
    def prepareWorkBuddyHandoff(self, scenario: str = "standard") -> str:
        try:
            custom_p = load_ai_config().custom_prompt
            pack = build_workbench_handoff_pack(self._ai_ws, custom_prompt=custom_p, scenario=scenario or "standard")
            self._emit_ai_ws()
            QApplication.clipboard().setText(pack["prompt_text"])
            wb_gui = next((a["path"] for a in probe_local_cli_agents() if a.get("kind") == "gui"), "")
            if os.name == "nt":
                os.startfile(pack["handoff_dir"])
                if wb_gui and Path(wb_gui).is_file():
                    subprocess.Popen([wb_gui])
            return json.dumps({"ok": True, "launchedGui": bool(wb_gui), **{k: v for k, v in pack.items() if k != "attachments"}}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, result=str)
    def copyAiPromptOnly(self, scenario: str = "standard") -> str:
        try:
            custom_p = load_ai_config().custom_prompt
            pack = build_workbench_handoff_pack(self._ai_ws, custom_prompt=custom_p, scenario=scenario or "standard")
            self._emit_ai_ws()
            QApplication.clipboard().setText(pack["prompt_text"])
            return json.dumps(
                {
                    "ok": True,
                    "charCount": len(pack["prompt_text"]),
                    "questionCount": pack["question_count"],
                    "noteCount": pack["note_count"],
                    "scenarioLabel": pack.get("scenario_label", ""),
                    "preview": pack["prompt_text"][:280],
                },
                ensure_ascii=False,
            )
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def copyAndLaunchExternalAi(self, assistant_key: str, scenario: str = "standard") -> str:
        try:
            key = assistant_key if assistant_key in WEB_ASSISTANT_PRESETS else "qianwen"
            label, url = WEB_ASSISTANT_PRESETS[key]
            custom_p = load_ai_config().custom_prompt
            pack = build_workbench_handoff_pack(self._ai_ws, custom_prompt=custom_p, scenario=scenario or "standard")
            self._emit_ai_ws()
            QApplication.clipboard().setText(pack["prompt_text"])
            QDesktopServices.openUrl(QUrl(url))
            return json.dumps(
                {
                    "ok": True,
                    "key": key,
                    "label": label.split("（")[0],
                    "url": url,
                    "charCount": len(pack["prompt_text"]),
                    "questionCount": pack["question_count"],
                    "noteCount": pack["note_count"],
                    "scenarioLabel": pack.get("scenario_label", ""),
                    "handoffDir": pack["handoff_dir"],
                    "hasImages": bool(pack.get("image_paths")),
                },
                ensure_ascii=False,
            )
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, str)
    def openAiWebWorkbench(self, assistant_key: str, scenario: str = "standard"):
        try:
            custom_p = load_ai_config().custom_prompt
            pack = build_workbench_handoff_pack(self._ai_ws, custom_prompt=custom_p, scenario=scenario or "standard")
            self._emit_ai_ws()
            QApplication.clipboard().setText(pack["prompt_text"])
        except Exception as e:
            self.aiFusionDone.emit(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return
        QTimer.singleShot(0, lambda k=assistant_key or "qianwen", info=pack: self._show_ai_web_workbench(k, info))

    def _show_ai_web_workbench(self, assistant_key: str, handoff_info: dict):
        parent_w = self._main_win()
        dlg = AiWebAssistantDialog(parent_w, initial_key=assistant_key, handoff_info=handoff_info)
        dlg.setModal(False)
        self._ai_web_dlg = dlg

        def _on_captured(raw_reply: str, src_lbl: str):
            res_json = self._apply_external_reply_core(raw_reply, src_lbl)
            self.aiFusionDone.emit(res_json)

        dlg.replyCaptured.connect(_on_captured)
        dlg.finished.connect(lambda _r: setattr(self, "_ai_web_dlg", None) if getattr(self, "_ai_web_dlg", None) is dlg else None)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _apply_external_reply_core(self, raw_text: str, source_label: str = "千问/WorkBuddy 智能体融合") -> str:
        try:
            text = (raw_text or "").strip() or (QApplication.clipboard().text() or "").strip()
            ws = parse_external_assistant_reply(
                text,
                self._ai_ws.questions,
                self._ai_ws.notes,
                title=self._ai_ws.title or "AI 考点智能融合",
                source_label=source_label,
            )
            self._ai_ws = ws
            self._emit_ai_ws()
            return json.dumps(
                {
                    "ok": True,
                    "message": f"完成导入「{source_label}」整理结果：共 {len(ws.topics)} 个考点 / {len(ws.questions)} 题",
                },
                ensure_ascii=False,
            )
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, result=str)
    def applyExternalAiReply(self, raw_text: str) -> str:
        return self._apply_external_reply_core(raw_text)

    @staticmethod
    def _is_safe_open_target(raw_path: str) -> Path | None:
        if not raw_path:
            return None
        try:
            resolved = Path(raw_path).resolve()
        except OSError:
            return None
        if not resolved.exists():
            return None
        allowed_roots = [
            get_export_dir().resolve(),
            get_handoff_dir().resolve(),
            (Path.home() / ".cctr_export").resolve(),
        ]
        if not any(resolved == root or root in resolved.parents for root in allowed_roots):
            return None
        if resolved.is_file():
            allowed_exts = {".pdf", ".docx", ".xlsx", ".html", ".htm", ".md", ".tsv", ".csv", ".txt", ".json", ".zip", ".png", ".jpg", ".jpeg"}
            if resolved.suffix.lower() not in allowed_exts:
                return None
        return resolved

    @Slot(str)
    def openLocalPath(self, path: str):
        safe = self._is_safe_open_target(path)
        if safe is not None:
            self._open_local(safe)

    @Slot(str)
    def revealLocalPath(self, path: str):
        safe = self._is_safe_open_target(path)
        if safe is not None:
            if os.name == "nt":
                subprocess.Popen(["explorer", "/select,", str(safe)])
            else:
                self._open_local(safe.parent)
        else:
            self.openExportDir()

    def _main_win(self) -> QMainWindow | None:
        p = self.parent()
        return p if isinstance(p, QMainWindow) else None

    @Slot()
    def windowMinimize(self):
        w = self._main_win()
        if w:
            w.showMinimized()

    @Slot()
    def windowToggleMaximize(self):
        w = self._main_win()
        if not w:
            return
        if w.isMaximized():
            w.showNormal()
        else:
            w.showMaximized()

    @Slot()
    def windowClose(self):
        w = self._main_win()
        if w:
            w.close()

    @Slot()
    def windowStartDrag(self):
        w = self._main_win()
        if w and w.windowHandle():
            w.windowHandle().startSystemMove()

    @Slot(str)
    def windowStartResize(self, edge: str):
        w = self._main_win()
        if not w or not w.windowHandle():
            return
        edge_map = {
            "n": Qt.Edge.TopEdge,
            "s": Qt.Edge.BottomEdge,
            "w": Qt.Edge.LeftEdge,
            "e": Qt.Edge.RightEdge,
            "nw": Qt.Edge.TopEdge | Qt.Edge.LeftEdge,
            "ne": Qt.Edge.TopEdge | Qt.Edge.RightEdge,
            "sw": Qt.Edge.BottomEdge | Qt.Edge.LeftEdge,
            "se": Qt.Edge.BottomEdge | Qt.Edge.RightEdge,
        }
        qt_edge = edge_map.get((edge or "").lower())
        if qt_edge is not None:
            w.windowHandle().startSystemResize(qt_edge)


def _clamp_window_to_screen(win: QWidget, target_w: int, target_h: int) -> None:
    screen_obj = win.screen() or QApplication.primaryScreen()
    if screen_obj is None:
        win.resize(target_w, target_h)
        return
    avail = screen_obj.availableGeometry()
    w = min(target_w, max(640, int(avail.width() * 0.94)))
    h = min(target_h, max(520, int(avail.height() * 0.92)))
    win.resize(w, h)
    x = avail.x() + max(0, (avail.width() - w) // 2)
    y = avail.y() + max(0, (avail.height() - h) // 2)
    win.move(x, y)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("知卷 · AI 备考工坊")
        self.setWindowIcon(_build_atelier_icon())
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Window
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowSystemMenuHint
        )
        self._dwm_applied = False
        self.setMinimumSize(QSize(680, 520))
        _clamp_window_to_screen(self, 1340, 840)

        # 主线程初始化内置 QtWebEngine PDF 打印桥（供内置/兜底模式使用）
        init_qt_pdf_bridge(self)

        self._bridge = DesktopBridge(self)
        self._view = _AtelierWebView(self, self._bridge)
        self._view.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        settings = self._view.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)

        self._channel = QWebChannel(self._view.page())
        self._channel.registerObject("cctrBridge", self._bridge)
        self._view.page().setWebChannel(self._channel)

        # 通过 QFile 内联注入 qwebchannel.js，避开 file:// 加载 qrc:// 跨域拦截
        qwc_file = QFile(":/qtwebchannel/qwebchannel.js")
        if qwc_file.open(QIODevice.OpenModeFlag.ReadOnly):
            qwc_code = bytes(qwc_file.readAll()).decode("utf-8", errors="ignore")
            qwc_file.close()
            script = QWebEngineScript()
            script.setName("qwebchannel")
            script.setSourceCode(qwc_code)
            script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            script.setRunsOnSubFrames(False)
            self._view.page().scripts().insert(script)

        self.setCentralWidget(self._view)

        index_html = _resolve_web_index()
        self._view.load(QUrl.fromLocalFile(str(index_html)))

        self._timer = QTimer(self)
        self._timer.timeout.connect(lambda: self._bridge.poll_state(False))
        self._timer.start(1500)

    def _apply_win11_dwm_style(self):
        if self._dwm_applied or os.name != "nt":
            return
        self._dwm_applied = True
        try:
            class _MARGINS(ctypes.Structure):
                _fields_ = [
                    ("cxLeftWidth", ctypes.c_int),
                    ("cxRightWidth", ctypes.c_int),
                    ("cyTopHeight", ctypes.c_int),
                    ("cyBottomHeight", ctypes.c_int),
                ]

            hwnd = int(self.winId())
            dwm = ctypes.windll.dwmapi
            dwm.DwmSetWindowAttribute(
                hwnd, 33, ctypes.byref(ctypes.c_int(2)), ctypes.sizeof(ctypes.c_int)
            )
            margins = _MARGINS(0, 0, 0, 1)
            dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(margins))
        except Exception:
            pass

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_win11_dwm_style()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "_bridge"):
            self._bridge.windowStateChanged.emit(self.isMaximized())

    def shutdown(self):
        if getattr(self, "_shut_down", False):
            return
        self._shut_down = True
        try:
            if hasattr(self, "_timer"):
                self._timer.stop()
        except Exception:
            pass
        try:
            for dlg in list(self.findChildren(QDialog)):
                try:
                    dlg.close()
                except Exception:
                    pass
        except Exception:
            pass
        try:
            if hasattr(self, "_bridge"):
                self._bridge.stop_workers()
        except Exception:
            pass
        try:
            builtin_ai.stop()
        except Exception:
            pass
        try:
            engine.shutdown()
        except Exception:
            pass
        try:
            if hasattr(self, "_view") and self._view is not None:
                self._view.stop()
                if self._view.page() is not None:
                    self._view.page().setWebChannel(None)
        except Exception:
            pass

    def _has_active_work(self) -> bool:
        try:
            if hasattr(self, "_bridge") and any(w.isRunning() for w in self._bridge._workers):
                return True
            if any(t.status == TaskStatus.PROCESSING for t in get_all_tasks()):
                return True
        except Exception:
            pass
        return False

    def closeEvent(self, event):
        if not getattr(self, "_force_close", False) and self._has_active_work():
            ans = QMessageBox.question(
                self,
                "确认退出",
                "当前仍有导出、模型下载或 AI 梳理任务正在进行，现在关闭会中止当前任务。\n确定要退出软件吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.shutdown()
        super().closeEvent(event)
