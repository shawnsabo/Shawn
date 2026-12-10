"""知卷 · AI 备考工坊 (ZhiJuan Studio) - 桌面端入口"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import traceback
from datetime import datetime
from pathlib import Path


def _write_crash_log(title: str, tb_text: str) -> Path | None:
    candidates = [
        Path.home() / ".cctr_export" / "crash.log",
        Path(tempfile.gettempdir()) / "cctr_export_crash.log",
    ]
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    payload = f"[{stamp}] {title}\n{tb_text}\n{'-' * 60}\n"
    for log_path in candidates:
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(payload)
            return log_path
        except OSError:
            continue
    return None


def _show_fatal_dialog(title: str, message: str) -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
            return
        except Exception:
            pass
    print(f"{title}: {message}", file=sys.stderr)


def _report_fatal(exc_type, exc_value, exc_tb, *, source: str = "主线程") -> None:
    if exc_type and issubclass(exc_type, KeyboardInterrupt):
        return
    tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    log_path = _write_crash_log(f"未捕获异常 ({source})", tb_text)
    log_hint = f"\n\n详细日志已保存至:\n{log_path}" if log_path else ""
    _show_fatal_dialog(
        "知卷 · AI 备考工坊 启动/运行异常",
        f"程序遇到未处理错误（{source}）：\n{exc_value}{log_hint}",
    )


def _install_crash_handler() -> None:
    sys.excepthook = lambda t, v, tb: _report_fatal(t, v, tb, source="主线程")
    if hasattr(threading, "excepthook"):
        threading.excepthook = lambda args: _write_crash_log(
            f"后台线程异常 ({getattr(args.thread, 'name', 'worker')})",
            "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)),
        )


def _configure_runtime_environment() -> None:
    """在导入 Qt/WebEngine 之前配置独立运行时 DLL 路径与兼容参数，避免受宿主机环境差异影响。"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        meipass = Path(sys._MEIPASS)
        dll_dirs = [
            meipass,
            meipass / "PySide6",
            meipass / "shiboken6",
            meipass / "onnxruntime" / "capi",
        ]
        path_parts = [str(d) for d in dll_dirs if d.is_dir()]
        for d_str in path_parts:
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(d_str)
                except OSError:
                    pass
        if path_parts:
            existing_path = os.environ.get("PATH", "")
            os.environ["PATH"] = os.pathsep.join(path_parts + ([existing_path] if existing_path else []))

    if sys.platform == "win32":
        # 避免第三方杀毒软件、受限权限目录或虚拟机/RDP 环境下 Chromium 沙盒或 GPU 沙盒崩溃/白屏
        os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
        flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "").split()
        for flag in ("--no-sandbox", "--disable-gpu-sandbox"):
            if flag not in flags:
                flags.append(flag)
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join(flags)


def _run_self_check(out_file: str = "") -> int:
    """运行环境自检：校验独立运行时 DLL、OCR 模型、网络组件与导出目录是否就绪。"""
    import certifi
    import onnxruntime
    import pypdf
    import socksio
    from Crypto.Cipher import AES
    from PIL import Image
    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: F401
    from cctr_export import __version__
    from cctr_export.core.captcha_ocr import is_ocr_available
    from cctr_export.core.database import init_db
    from cctr_export.core.integrity import sanitize_rich_html
    from cctr_export.core.kernels import get_export_dir
    from cctr_export.core.process_guard import _ensure_win32_job
    from cctr_export.plugins.ai_knowledge import PROVIDER_PRESETS
    from cctr_export.plugins.builtin_ai import BUILTIN_MODELS

    init_db()
    export_dir = get_export_dir()
    ocr_ok = is_ocr_available()
    assert ocr_ok, "ddddocr OCR 不可用"
    # 实机验证精简版 ddddocr + common_old.onnx + PIL + ONNXRuntime 推理链路
    import io
    from PIL import ImageDraw
    from cctr_export.core.captcha_ocr import recognize_captcha

    buf = io.BytesIO()
    im = Image.new("RGB", (120, 40), (255, 255, 255))
    ImageDraw.Draw(im).text((15, 12), "8492", fill=(0, 0, 0))
    im.save(buf, format="PNG")
    assert recognize_captcha(buf.getvalue()), "OCR 模型推理返回空"

    sanitized = sanitize_rich_html("<table><tabody><tr><td>OK</td></tr></tabody></table>")
    if "<tbody>" not in sanitized:
        raise RuntimeError("富文本消毒自检失败")
    if not (certifi.where() and pypdf.__version__ and PROVIDER_PRESETS and BUILTIN_MODELS):
        raise RuntimeError("运行依赖组件自检失败")
    if sys.platform == "win32" and _ensure_win32_job() is None:
        raise RuntimeError("Win32 Job Object 守护句柄初始化失败")
    if not (AES and Image and onnxruntime and socksio):
        raise RuntimeError("加密或视觉库缺失")
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    summary = (
        f"SELF_CHECK_OK ver={__version__} ocr={ocr_ok} ort={onnxruntime.__version__} "
        f"export_dir={export_dir}"
    )
    if out_file:
        try:
            Path(out_file).write_text(summary, encoding="utf-8")
        except OSError:
            pass
    if sys.stdout is not None:
        print(summary)
    elif not out_file and sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            0,
            f"运行环境与核心组件自检通过！\n\n• 验证码离线识图：{'已就绪' if ocr_ok else '未就绪'}\n• ONNX 引擎：{onnxruntime.__version__}\n• 默认导出目录：{export_dir}",
            "知卷 · AI 备考工坊 · 运行环境自检",
            0x40,
        )
    return 0


def main():
    _install_crash_handler()
    _configure_runtime_environment()

    try:
        for arg in sys.argv[1:]:
            if arg == "--self-check":
                sys.exit(_run_self_check())
            if arg.startswith("--self-check="):
                sys.exit(_run_self_check(arg.split("=", 1)[1]))

        from PySide6.QtCore import QCoreApplication, Qt
        from PySide6.QtGui import QFont
        from PySide6.QtNetwork import QNetworkProxy, QNetworkProxyFactory
        from PySide6.QtWidgets import QApplication
        from cctr_export.core.database import init_db
        from cctr_export.ui import MainWindow
        from cctr_export.ui.studio_web import _build_atelier_icon

        if sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ZhiJuan.Studio.Desktop.5")
            except Exception:
                pass

        QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
        app = QApplication(sys.argv)
        # 校园网与国内教育平台直连优先，避免本地 Clash/VPN 系统代理破坏 TLS 握手导致内置浏览器白屏
        QNetworkProxyFactory.setUseSystemConfiguration(False)
        QNetworkProxy.setApplicationProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        app.setApplicationName("ZhiJuan Studio")
        app.setApplicationDisplayName("知卷 · AI 备考工坊")
        app.setWindowIcon(_build_atelier_icon())
        app.setStyle("Fusion")
        app.setFont(QFont("Microsoft YaHei UI", 10))
        init_db()

        window = MainWindow()
        app.aboutToQuit.connect(window.shutdown)
        try:
            import signal

            def _handle_sig(_sig, _frame):
                window.shutdown()
                app.quit()

            signal.signal(signal.SIGINT, _handle_sig)
            signal.signal(signal.SIGTERM, _handle_sig)
        except Exception:
            pass
        window.show()
        sys.exit(app.exec())
    except SystemExit:
        raise
    except Exception:
        _report_fatal(*sys.exc_info(), source="启动初始化")
        sys.exit(1)


if __name__ == "__main__":
    main()
