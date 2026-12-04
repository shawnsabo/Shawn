"""Tests for Built-in Local AI Runtime Manager, Hybrid Fast Fusion, Single-Question Tutor & Variant Generator."""
from __future__ import annotations

import http.server
import json
import threading
import time
from pathlib import Path

import pytest

from cctr_export.core.models import Option, Question
from cctr_export.plugins import ai_knowledge as ak
from cctr_export.plugins import builtin_ai as ba


def _sample_topic_and_questions():
    qs = [
        Question(
            id="b1",
            question_type="单选题",
            subject_html="<p>奈奎斯特采样定理指出连续带限信号最小采样频率应满足什么条件？</p>",
            answer="A",
            has_options=True,
            options=[Option(True, "fs >= 2B"), Option(False, "fs = B"), Option(False, "fs <= B/2")],
            subject_name="信号与系统",
            chapter_name="采样定理",
            analysis_html="低于 2B 会发生频谱混叠",
            is_choice=True,
        ),
        Question(
            id="b2",
            question_type="计算题",
            subject_html="<p>已知信道带宽 B=10kHz，信噪比 S/N=15，计算香农信道容量 C。</p>",
            answer="40 kbps",
            has_options=False,
            options=[],
            subject_name="信号与系统",
            chapter_name="信道容量",
            analysis_html="C = B log2(1 + S/N) = 10k * 4 = 40kbps",
            is_choice=False,
        ),
    ]
    notes = [ak.NoteItem(id="n1", title="第三章公式总结", source_type="txt", raw_text="# 采样与容量\n重点：fs >= 2B\nC = B log2(1 + S/N)")]
    return qs, notes


def test_hardware_probe_custom_gguf_and_resumable_download(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    hw = ba.probe_hardware_tier()
    assert hw["ram_gb"] > 0
    assert hw["cpu_count"] >= 2
    assert hw["safe_threads"] >= 2
    assert hw["recommended_model"] in ba.BUILTIN_MODELS

    # 1. 自定义 .gguf 导入注册
    gguf_file = tmp_path / "my-local-qwen.gguf"
    gguf_file.write_bytes(b"GGUF" + b"\x00" * 16)
    ent = ba.import_custom_gguf(gguf_file)
    assert ent["key"].startswith("custom:")
    st = ba.builtin_ai.status()
    assert any(m["key"] == ent["key"] and m["ready"] is True for m in st["models"])

    # 2. 断点续传下载器与 cancel_event 测试（本地 HTTP Server）
    payload = b"ABCD" * 51200  # 200 KB

    class _RangeHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                start = int(rng.split("=", 1)[1].split("-", 1)[0])
                chunk = payload[start:]
                self.send_response(206)
                self.send_header("Content-Length", str(len(chunk)))
                self.send_header("Content-Range", f"bytes {start}-{len(payload)-1}/{len(payload)}")
                self.end_headers()
                self.wfile.write(chunk)
            else:
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _RangeHandler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        dest = tmp_path / "weights.gguf"
        part = tmp_path / "weights.gguf.part"
        part.write_bytes(payload[:65536])  # 模拟断点续传前半部分已存在
        url = f"http://127.0.0.1:{srv.server_port}/weights.gguf"
        ba._download_with_resume([url], dest, label="测试模型", pct_start=0, pct_span=100)
        assert dest.read_bytes() == payload
        assert not part.exists()

        # 测试取消下载
        cancel_ev = threading.Event()
        cancel_ev.set()
        with pytest.raises(InterruptedError):
            ba._download_with_resume([url], tmp_path / "cancel.gguf", label="取消测试", pct_start=0, pct_span=100, cancel_event=cancel_ev)
    finally:
        srv.shutdown()


def test_builtin_idle_sleep_and_hybrid_ai_tutor_and_variants(monkeypatch, tmp_path: Path):
    # 1. Idle timeout manager unit check
    mgr = ba.BuiltinAiManager()

    class _FakeProc:
        def __init__(self):
            self.terminated = False

        def poll(self):
            return 0 if self.terminated else None

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            return 0

    fp = _FakeProc()
    mgr._proc = fp
    mgr._port = 12345
    mgr._active_model_key = "qwen25_1.5b"
    mgr._last_used_at = time.monotonic() - (ba.IDLE_TIMEOUT_SEC + 10)
    mgr._check_idle_sleep()
    assert fp.terminated is True
    assert mgr.status()["running"] is False

    # 2. Hybrid smart_fast fusion + Feynman single-question explain + Variant generator against real local OpenAI HTTP mock
    class _MockOpenAIHandler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            ln = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(ln).decode("utf-8"))
            prompt = str(body["messages"][0]["content"])
            if "举一反三变式练习题" in prompt:
                content = json.dumps(
                    {
                        "variants": [
                            {
                                "question_type": "单选题",
                                "stem": "某模拟信号最高截止频率为 6kHz，无混叠最小采样率为？",
                                "options": ["12kHz", "6kHz", "3kHz", "24kHz"],
                                "answer": "A",
                                "analysis": "按 fs >= 2B = 12kHz",
                            }
                        ]
                    },
                    ensure_ascii=False,
                )
            elif "为什么选这个答案" in prompt or "同学针对这道题追问" in prompt:
                content = "1. **为什么选这个答案**：最小采样频率至少是最高频率的两倍。\n2. **常见误区**：选 B 只采了一倍会混叠。\n3. **一句记住它**：两倍保真不混叠。"
            else:
                content = json.dumps(
                    {
                        "name": "采样定理与香农容量",
                        "importance": "核心高频",
                        "summary_md": "掌握最小采样频率两倍准则与香农信噪比权衡，避免混叠。",
                        "formulas": ["fs >= 2B", "C = B log2(1+S/N)"],
                    },
                    ensure_ascii=False,
                )
            resp = json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

        def log_message(self, *_args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockOpenAIHandler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        prof = ak.ModelProfile(
            preset="builtin_local",
            provider="openai",
            base_url=f"http://127.0.0.1:{srv.server_port}/v1",
            api_key="local",
            model="qwen25_1.5b",
        )
        qs, notes = _sample_topic_and_questions()
        ws = ak.ai_classify_and_fuse(qs, notes, prof, scenario="feynman", smart_fast=True)
        assert len(ws.topics) == 2
        assert all("两倍" in t.summary_md or "混叠" in t.summary_md for t in ws.topics)
        assert set(qid for t in ws.topics for qid in t.question_ids) == {"b1", "b2"}

        # 单题费曼精讲 + 追问
        exp1 = ak.explain_question_with_ai(qs[0], ws.topics[0], notes, prof)
        assert exp1["ok"] is True and "两倍保真" in exp1["answer_md"]
        exp2 = ak.explain_question_with_ai(
            qs[0],
            ws.topics[0],
            notes,
            prof,
            follow_up="什么是混叠？",
            history=[{"role": "assistant", "content": exp1["answer_md"]}],
        )
        assert exp2["ok"] is True and len(exp2["answer_md"]) > 10

        # 举一反三变式题生成
        variants = ak.generate_practice_variants_with_ai(ws.topics[0], qs, prof, count=1)
        assert len(variants) == 1
        assert variants[0].subject_name == "AI 变式加练"
        assert variants[0].options[0].is_true is True
    finally:
        srv.shutdown()


def test_mirror_urls_and_parallel_chunk_download(monkeypatch, tmp_path: Path):
    assert ba._hf_mirror_url("Qwen/Qwen2.5-1.5B-Instruct-GGUF", "m.gguf") == (
        "https://hf-mirror.com/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/m.gguf"
    )
    assert ba._modelscope_url("Qwen/Qwen2.5-1.5B-Instruct-GGUF", "m.gguf") == (
        "https://www.modelscope.cn/models/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/master/m.gguf"
    )

    # 强制降低并行阈值与分片大小，验证 8 线程并发 Range 下载 + 断点保留字节完整性
    monkeypatch.setattr(ba, "_PARALLEL_THRESHOLD_BYTES", 64 * 1024)
    monkeypatch.setattr(ba, "_PARALLEL_CHUNK_BYTES", 32 * 1024)
    payload = bytes((i * 31 + 7) % 251 for i in range(160 * 1024))

    class _ChunkRangeHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                spec = rng.split("=", 1)[1]
                s_str, e_str = spec.split("-", 1)
                start = int(s_str)
                end = int(e_str) if e_str else len(payload) - 1
                chunk = payload[start : end + 1]
                self.send_response(206)
                self.send_header("Content-Length", str(len(chunk)))
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(payload)}")
                self.end_headers()
                self.wfile.write(chunk)
            else:
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ChunkRangeHandler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        dest = tmp_path / "parallel.gguf"
        part = tmp_path / "parallel.gguf.part"
        part.write_bytes(payload[:40960])  # 包含 1 个完整 32KB 分片 + 8KB 尾巴
        url = f"http://127.0.0.1:{srv.server_port}/parallel.gguf"
        logs: list[tuple[int, str]] = []
        ba._download_with_resume(
            [url],
            dest,
            label="并发测试模型",
            pct_start=10,
            pct_span=80,
            progress_cb=lambda p, m: logs.append((p, m)),
        )
        assert dest.read_bytes() == payload
        assert not part.exists()
        assert not dest.with_suffix(".gguf.chunks.json").exists()
        assert any("MB/s" in m for _, m in logs)
    finally:
        srv.shutdown()


def test_ensure_running_stderr_log_on_early_exit(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    fake_exe = tmp_path / ".cctr_export" / "ai_runtime" / "bin" / "llama-server.exe"
    fake_exe.parent.mkdir(parents=True, exist_ok=True)
    fake_exe.write_bytes(b"MZ")
    fake_model = tmp_path / ".cctr_export" / "ai_runtime" / "models" / "qwen3_1.7b" / "Qwen3-1.7B-Q4_K_M.gguf"
    fake_model.parent.mkdir(parents=True, exist_ok=True)
    fake_model.write_bytes(b"0" * 1_100_000)

    class _EarlyExitProc:
        def __init__(self, stderr_fh):
            stderr_fh.write(b"mock llama-server stderr detail: bad flag\n")
            stderr_fh.flush()
            self.returncode = 2

        def poll(self):
            return self.returncode

        def terminate(self):
            pass

    monkeypatch.setattr(ba.subprocess, "Popen", lambda *a, **kw: _EarlyExitProc(kw["stderr"]))
    mgr = ba.BuiltinAiManager()
    with pytest.raises(RuntimeError, match="bad flag"):
        mgr.ensure_running("qwen3_1.7b")


def test_win32_job_object_kills_background_child_on_parent_hard_crash():
    """验证模拟任务管理器强杀/崩溃（TerminateProcess 绕过 closeEvent 与 atexit）时，
    Windows NT 内核 Job Object 仍能 100% 秒杀绑定的后台子进程，绝无后台残留。"""
    import os
    import subprocess
    import sys
    from cctr_export.core import process_guard as pg

    if os.name != "nt":
        pytest.skip("Windows Job Object test")

    def _pid_alive(pid: int) -> bool:
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        try:
            code = ctypes.c_ulong(0)
            if ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code)):
                return code.value == 259  # STILL_ACTIVE
            return False
        finally:
            ctypes.windll.kernel32.CloseHandle(h)

    parent_code = (
        "import subprocess, sys, time\n"
        "from cctr_export.core.process_guard import bind_background_process\n"
        "flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], creationflags=flags)\n"
        "ok = bind_background_process(child)\n"
        "print(f'BOUND={ok} CHILD_PID={child.pid}', flush=True)\n"
        "time.sleep(60)\n"
    )
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    parent = subprocess.Popen(
        [sys.executable, "-c", parent_code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=flags,
    )
    child_pid = 0
    try:
        line = parent.stdout.readline().strip()
        assert "BOUND=True" in line, f"Expected BOUND=True, got: {line!r}"
        child_pid = int(line.split("CHILD_PID=", 1)[1])
        assert _pid_alive(child_pid) is True

        # 硬杀父进程（等同任务管理器结束任务 / 进程崩溃，不触发 closeEvent 与 atexit）
        parent.kill()
        parent.wait(timeout=5.0)

        # 等待内核回收 Job Object 子进程（通常 <50ms）
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and _pid_alive(child_pid):
            time.sleep(0.05)
        assert _pid_alive(child_pid) is False, f"Child process {child_pid} leaked after parent hard kill!"
    finally:
        pg.terminate_process_tree(parent, timeout=1.0)


def test_latex_json_repair_section_isolation_and_variant_sanity():
    # 1. Unescaped LaTeX backslashes inside LLM JSON (\ge, \frac, \times, \omega, \()
    raw_llm = '{"name": "傅里叶尺度变换", "summary_md": "公式为 \\( x(at) \\leftrightarrow \\frac{1}{|a|} X(j\\frac{\\omega}{a}) \\)，且 f_s \\ge 2 \\times f_m\\n第二行"}'
    parsed = ak._extract_json_from_llm(raw_llm)
    assert parsed["name"] == "傅里叶尺度变换"
    pretty = ak.prettify_math_text(parsed["summary_md"])
    assert "1/|a|" in pretty and "≥" in pretty and "×" in pretty

    html = ak.render_markdown_to_html("### 标题\n- **核心原理**：`fs >= 2fm`")
    assert "<div class='md-h'>" in html
    assert "<strong>核心原理</strong>" in html
    assert "**" not in html and "###" not in html

    # 2. Multi-section lecture notes isolate formulas per topic & route '全部题目' uncategorized questions
    qs = [
        Question(id="s1", question_type="单选题", subject_html="采样定理最小采样频率 fs 与 fm 关系", answer="A", has_options=True, is_choice=True, options=[Option(True, "fs >= 2fm"), Option(False, "fs = fm")], chapter_name="第一章 采样定理"),
        Question(id="s2", question_type="填空题", subject_html="信号 cos(600πt) 的奈奎斯特采样间隔 Ts", answer="1/600 s", has_options=False, is_choice=False, options=[], chapter_name="全部题目"),
        Question(id="s3", question_type="计算题", subject_html="高斯白噪声信道带宽 B=3kHz，信噪比 S/N=15，求香农信道容量 C", answer="12 kbps", has_options=False, is_choice=False, options=[], chapter_name="第二章 香农公式"),
    ]
    multi_note = ak.NoteItem(
        id="mn1",
        title="串讲讲义",
        source_type="md",
        raw_text="# 第一讲 采样定理\n公式：$f_s \\ge 2f_m$\n\n# 第二讲 香农公式\n公式：$C = B \\log_2(1 + S/N)$",
    )
    ws = ak.offline_classify_and_fuse(qs, [multi_note])
    assert len(ws.topics) == 2
    t1, t2 = ws.topics[0], ws.topics[1]
    assert set(t1.question_ids) == {"s1", "s2"}
    assert any("2f_m" in f for f in t1.formulas) and not any("log" in f for f in t1.formulas)
    assert any("log" in f for f in t2.formulas) and not any("2f_m" in f for f in t2.formulas)

    # 3. Deterministic variant math/question sanity guard
    assert ak._is_sane_variant("若采样频率 fs=300 Hz，会发生什么？", "300 Hz", ["200 Hz", "400 Hz"], "300 Hz < 2 × 100 = 200 Hz") is False
    assert ak._is_sane_variant("某信号最高频率 fm=6 kHz，最小采样频率 fs 为多少？", "12 kHz", ["6 kHz", "3 kHz", "24 kHz"], "由 fs ≥ 2fm = 2 × 6 = 12 kHz") is True
