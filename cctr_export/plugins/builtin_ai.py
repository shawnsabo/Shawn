"""内置本地轻量化多模态/文本 AI 引擎管理器（按需拉起 llama-server，5 分钟闲置自动休眠释放内存）。"""
from __future__ import annotations

import atexit
import concurrent.futures
import ctypes
from contextlib import contextmanager
import json
import os
import secrets
import shutil
import socket
import subprocess
import threading
import time
import zipfile
from pathlib import Path
from typing import Callable, Iterator, Optional

import httpx

from .ai_knowledge import ModelProfile
from ..core.http_utils import ResilientHttpSession
from ..core.process_guard import (
    bind_background_process,
    sweep_orphan_processes_under,
    terminate_process_tree,
)

LLAMA_CPP_RELEASE = "b12977"
LLAMA_CPP_ASSETS = {
    "vulkan": {
        "name": f"llama-{LLAMA_CPP_RELEASE}-bin-win-vulkan-x64.zip",
        "size_mb": 36.8,
        "url": f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_CPP_RELEASE}/llama-{LLAMA_CPP_RELEASE}-bin-win-vulkan-x64.zip",
    },
    "cpu": {
        "name": f"llama-{LLAMA_CPP_RELEASE}-bin-win-cpu-x64.zip",
        "size_mb": 24.4,
        "url": f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_CPP_RELEASE}/llama-{LLAMA_CPP_RELEASE}-bin-win-cpu-x64.zip",
    },
}

_GITHUB_MIRROR_PREFIXES = (
    "https://ghfast.top/",
    "https://gh-proxy.com/",
    "",
)

BUILTIN_MODELS: dict[str, dict] = {
    "qwen3_1.7b": {
        "key": "qwen3_1.7b",
        "label": "极速轻享 · Qwen3-1.7B",
        "badge": "🪶 超省内存 · 新一代",
        "desc": "仅约 1.2 GB 下载，全新 Qwen3 架构推理更聪明，普通 8G 轻薄本秒级启动",
        "vision": False,
        "size_mb": 1223,
        "ram_gb": 1.5,
        "min_ram_gb": 4,
        "repo": "ggml-org/Qwen3-1.7B-GGUF",
        "model_file": "Qwen3-1.7B-Q4_K_M.gguf",
        "mmproj_file": "",
    },
    "qwen25_vl_3b": {
        "key": "qwen25_vl_3b",
        "label": "全能图文 · Qwen2.5-VL-3B",
        "badge": "⚡ 推荐 · 可识板书",
        "desc": "兼顾速度与精度，直接看懂手机拍的课堂黑板/PPT/手写笔记图，中低配独显/核显均可流畅运行",
        "vision": True,
        "size_mb": 2647,
        "ram_gb": 2.9,
        "min_ram_gb": 8,
        "repo": "ggml-org/Qwen2.5-VL-3B-Instruct-GGUF",
        "model_file": "Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf",
        "mmproj_file": "mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf",
    },
    "qwen3_4b": {
        "key": "qwen3_4b",
        "label": "深度推理 · Qwen3-4B",
        "badge": "🧠 理科强推理",
        "desc": "全新一代 Qwen3 架构，高数、电路、信号、算法与逻辑推理理解力显著跃升",
        "vision": False,
        "size_mb": 2382,
        "ram_gb": 3.1,
        "min_ram_gb": 8,
        "repo": "Qwen/Qwen3-4B-GGUF",
        "model_file": "Qwen3-4B-Q4_K_M.gguf",
        "mmproj_file": "",
    },
    "qwen25_vl_7b": {
        "key": "qwen25_vl_7b",
        "label": "旗舰图文 · Qwen2.5-VL-7B",
        "badge": "🚀 24G+/独显",
        "desc": "旗舰级中文学术精讲与复杂手写板书识别精度，适合高配笔记本或台式独显",
        "vision": True,
        "size_mb": 5757,
        "ram_gb": 5.8,
        "min_ram_gb": 20,
        "repo": "lmstudio-community/Qwen2.5-VL-7B-Instruct-GGUF",
        "model_file": "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf",
        "mmproj_file": "mmproj-model-f16.gguf",
    },
}

IDLE_TIMEOUT_SEC = 300


def get_ai_runtime_root() -> Path:
    d = Path.home() / ".cctr_export" / "ai_runtime"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_ai_bin_dir() -> Path:
    d = get_ai_runtime_root() / "bin"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_ai_models_dir() -> Path:
    d = get_ai_runtime_root() / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _modelscope_url(repo: str, filename: str) -> str:
    return f"https://www.modelscope.cn/models/{repo}/resolve/master/{filename}"


def _hf_mirror_url(repo: str, filename: str) -> str:
    return f"https://hf-mirror.com/{repo}/resolve/main/{filename}"


def _read_total_ram_gb() -> float:
    if os.name == "nt":
        try:
            class _MEMSTAT(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_uint32),
                    ("dwMemoryLoad", ctypes.c_uint32),
                    ("ullTotalPhys", ctypes.c_uint64),
                    ("ullAvailPhys", ctypes.c_uint64),
                    ("ullTotalPageFile", ctypes.c_uint64),
                    ("ullAvailPageFile", ctypes.c_uint64),
                    ("ullTotalVirtual", ctypes.c_uint64),
                    ("ullAvailVirtual", ctypes.c_uint64),
                    ("ullAvailExtendedVirtual", ctypes.c_uint64),
                ]

            stat = _MEMSTAT()
            stat.dwLength = ctypes.sizeof(_MEMSTAT)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(stat.ullTotalPhys / (1024 ** 3), 1)
        except Exception:
            pass
    return 8.0


def _read_gpu_names_fast() -> list[str]:
    if os.name != "nt":
        return []
    names: list[str] = []
    try:
        import winreg

        base_key = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base_key) as cls_key:
            for idx in range(16):
                try:
                    sub_name = winreg.EnumKey(cls_key, idx)
                except OSError:
                    break
                if not sub_name.isdigit():
                    continue
                try:
                    with winreg.OpenKey(cls_key, sub_name) as dev_key:
                        desc, _ = winreg.QueryValueEx(dev_key, "DriverDesc")
                        dstr = str(desc or "").strip()
                        if dstr and "basic display" not in dstr.lower() and "virtual" not in dstr.lower() and "mumu" not in dstr.lower():
                            if dstr not in names:
                                names.append(dstr)
                except OSError:
                    continue
    except Exception:
        pass
    return names


def probe_hardware_tier() -> dict:
    """毫秒级无阻塞硬件挡位探测，自动推荐零卡顿本地模型与安全 CPU 线程数。"""
    ram_gb = _read_total_ram_gb()
    cpu_count = max(2, int(os.cpu_count() or 4))
    gpus = _read_gpu_names_fast()
    discrete_gpu = next(
        (g for g in gpus if any(k in g.upper() for k in ("NVIDIA", "RTX", "GTX", "RADEON RX", "ARC A", "ARC B"))),
        "",
    )
    igpu = next(
        (g for g in gpus if any(k in g.upper() for k in ("RADEON", "IRIS", "UHD", "ARC", "VEGA"))),
        "",
    )
    gpu_name = discrete_gpu or igpu or (gpus[0] if gpus else "")
    has_gpu = bool(discrete_gpu or ("radeon" in gpu_name.lower()) or ("arc" in gpu_name.lower()))

    if ram_gb >= 24.0 and bool(discrete_gpu):
        recommended = "qwen25_vl_7b"
    elif ram_gb >= 12.0:
        recommended = "qwen25_vl_3b"
    else:
        recommended = "qwen3_1.7b"

    safe_threads = min(8, max(2, cpu_count // 2))
    return {
        "ram_gb": ram_gb,
        "cpu_count": cpu_count,
        "has_gpu": has_gpu,
        "gpu_name": gpu_name,
        "prefer_vulkan": bool(has_gpu),
        "recommended_model": recommended,
        "safe_threads": safe_threads,
    }


def _find_llama_server_exe() -> Path | None:
    bin_dir = get_ai_bin_dir()
    direct = bin_dir / "llama-server.exe"
    if direct.is_file():
        return direct
    for cand in bin_dir.rglob("llama-server.exe"):
        if cand.is_file():
            return cand
    return None


def _resolve_model_paths(model_key: str) -> tuple[Path | None, Path | None]:
    mdir = get_ai_models_dir()
    if model_key.startswith("custom:"):
        custom_meta = mdir / "custom_registry.json"
        if custom_meta.is_file():
            try:
                entries = json.loads(custom_meta.read_text(encoding="utf-8"))
                for ent in entries:
                    if ent.get("key") == model_key:
                        mp = Path(str(ent.get("path") or ""))
                        return (mp if mp.is_file() else None), None
            except Exception:
                pass
        return None, None

    cfg = BUILTIN_MODELS.get(model_key)
    if not cfg:
        return None, None
    sub = mdir / model_key
    mpath = sub / cfg["model_file"]
    mmpath = (sub / cfg["mmproj_file"]) if cfg.get("mmproj_file") else None
    m_ok = None
    if mpath.is_file() and mpath.stat().st_size > 1_000_000:
        try:
            with mpath.open("rb") as fh:
                head = fh.read(16).lstrip()
            if not head.startswith((b"<", b"{")):
                m_ok = mpath
        except OSError:
            pass
    mm_ok = mmpath if (mmpath and mmpath.is_file() and mmpath.stat().st_size > 1_000_000) else None
    return m_ok, mm_ok


def is_model_ready(model_key: str) -> bool:
    if model_key.startswith("custom:"):
        m, _ = _resolve_model_paths(model_key)
        return m is not None
    cfg = BUILTIN_MODELS.get(model_key)
    if not cfg:
        return False
    m, mm = _resolve_model_paths(model_key)
    if m is None:
        return False
    if cfg.get("mmproj_file") and mm is None:
        return False
    return True


def list_custom_models() -> list[dict]:
    reg = get_ai_models_dir() / "custom_registry.json"
    if not reg.is_file():
        return []
    out: list[dict] = []
    try:
        for ent in json.loads(reg.read_text(encoding="utf-8")):
            p = Path(str(ent.get("path") or ""))
            if p.is_file():
                out.append(
                    {
                        "key": ent["key"],
                        "label": ent.get("label") or p.stem,
                        "badge": "📂 本地导入",
                        "desc": f"自定义 GGUF 模型（{p.name}）",
                        "vision": False,
                        "size_mb": round(p.stat().st_size / (1024 * 1024)),
                        "ram_gb": round(max(1.0, p.stat().st_size / (1024 ** 3) * 1.35), 1),
                        "min_ram_gb": 4,
                        "ready": True,
                        "recommended": False,
                    }
                )
    except Exception:
        pass
    return out


def import_custom_gguf(src_path: str | Path) -> dict:
    p = Path(src_path)
    if not p.is_file() or p.suffix.lower() != ".gguf":
        raise ValueError("请选择有效的 .gguf 模型文件")
    reg = get_ai_models_dir() / "custom_registry.json"
    entries: list[dict] = []
    if reg.is_file():
        try:
            entries = json.loads(reg.read_text(encoding="utf-8"))
        except Exception:
            entries = []
    key = f"custom:{p.stem[:32]}"
    entries = [e for e in entries if e.get("key") != key]
    entries.append({"key": key, "label": f"本机导入 · {p.stem}", "path": str(p.resolve())})
    reg.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    return entries[-1]


_PARALLEL_THRESHOLD_BYTES = 20 * 1024 * 1024
_PARALLEL_CHUNK_BYTES = 8 * 1024 * 1024
_PARALLEL_WORKERS = 8


def _parse_total_from_range_resp(resp: httpx.Response, offset: int = 0) -> int:
    cr = resp.headers.get("content-range", "")
    if "/" in cr and cr.rsplit("/", 1)[1].isdigit():
        return int(cr.rsplit("/", 1)[1])
    cl = resp.headers.get("content-length", "")
    if cl.isdigit():
        return offset + int(cl)
    return 0


def _probe_parallel_range(urls: list[str]) -> tuple[int, list[str]]:
    """探测镜像是否支持 HTTP 206 分片并获取文件总字节数，返回 (total_bytes, 优选顺序 URLs)。"""
    probe_timeout = httpx.Timeout(15.0, connect=10.0, read=12.0)
    headers = {"Range": "bytes=0-0", "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    for idx, url in enumerate(urls):
        try:
            with httpx.Client(trust_env=False, follow_redirects=True, timeout=probe_timeout) as client:
                with client.stream("GET", url, headers=headers) as resp:
                    if resp.status_code == 206:
                        total = _parse_total_from_range_resp(resp, 0)
                        if total > 0:
                            reordered = [url] + [u for i, u in enumerate(urls) if i != idx]
                            return total, reordered
        except Exception:
            continue
    return 0, urls


def _download_parallel_chunks(
    urls: list[str],
    dest: Path,
    part: Path,
    total_bytes: int,
    *,
    label: str,
    pct_start: int,
    pct_span: int,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> None:
    """8 线程 HTTP Range 分片并发下载，支持断点续传、跨镜像容灾与校验。"""
    chunk_size = _PARALLEL_CHUNK_BYTES
    num_chunks = (total_bytes + chunk_size - 1) // chunk_size
    meta_path = dest.with_suffix(dest.suffix + ".chunks.json")

    done_set: set[int] = set()
    if meta_path.is_file() and part.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if int(meta.get("total_bytes", -1)) == total_bytes and int(meta.get("chunk_size", -1)) == chunk_size:
                done_set = {int(i) for i in meta.get("done", []) if 0 <= int(i) < num_chunks}
        except Exception:
            done_set = set()
    elif part.is_file():
        # 无精确分片清单时重置稀疏占位，防止零填充空洞混入权重文件
        part.unlink(missing_ok=True)

    if not part.is_file():
        part.write_bytes(b"")

    def _chunk_bounds(idx: int) -> tuple[int, int]:
        start = idx * chunk_size
        end = min(total_bytes - 1, start + chunk_size - 1)
        return start, end

    pending = [i for i in range(num_chunks) if i not in done_set]
    done_bytes = sum((_chunk_bounds(i)[1] - _chunk_bounds(i)[0] + 1) for i in done_set)
    in_flight: dict[int, int] = {}
    io_lock = threading.Lock()
    state = {"t_last": time.monotonic(), "bytes_last": done_bytes, "done_bytes": done_bytes}
    dl_timeout = httpx.Timeout(25.0, connect=15.0, read=25.0)

    def _emit_progress(force: bool = False) -> None:
        if not progress_cb:
            return
        now = time.monotonic()
        if not force and (now - state["t_last"] < 0.4):
            return
        total_now = min(total_bytes, state["done_bytes"] + sum(in_flight.values()))
        dt = max(0.05, now - state["t_last"])
        bps = max(0.0, (total_now - state["bytes_last"]) / dt)
        speed_mb = bps / (1024 * 1024)
        frac = total_now / total_bytes if total_bytes > 0 else 0.0
        pct = min(99, pct_start + int(pct_span * frac))
        mb_done = total_now / (1024 * 1024)
        mb_tot = total_bytes / (1024 * 1024)
        eta_str = ""
        if bps > 1024 and total_bytes > total_now:
            eta_s = int((total_bytes - total_now) / bps)
            eta_str = f" · 约剩 {eta_s // 60}分{eta_s % 60:02d}秒" if eta_s >= 60 else f" · 约剩 {eta_s} 秒"
        progress_cb(pct, f"正在高速下载 {label}：{mb_done:.0f} / {mb_tot:.0f} MB（{speed_mb:.1f} MB/s{eta_str}）")
        state["t_last"] = now
        state["bytes_last"] = total_now

    fh = open(part, "r+b")
    try:
        def _worker(idx: int) -> None:
            start, end = _chunk_bounds(idx)
            expected = end - start + 1
            last_err: Exception | None = None
            for attempt in range(4):
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("已取消下载")
                url = urls[attempt % len(urls)]
                buf = bytearray()
                with io_lock:
                    in_flight[idx] = 0
                try:
                    with httpx.Client(trust_env=False, follow_redirects=True, timeout=dl_timeout) as client:
                        req_headers = {
                            "Range": f"bytes={start}-{end}",
                            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                        }
                        with client.stream("GET", url, headers=req_headers) as resp:
                            if resp.status_code != 206:
                                raise RuntimeError(f"分片请求返回 HTTP {resp.status_code}")
                            for piece in resp.iter_bytes(chunk_size=262144):
                                if cancel_event and cancel_event.is_set():
                                    raise InterruptedError("已取消下载")
                                if not piece:
                                    continue
                                buf.extend(piece)
                                with io_lock:
                                    in_flight[idx] = len(buf)
                                    _emit_progress(False)
                    if len(buf) != expected:
                        raise RuntimeError(f"分片 #{idx} 长度不匹配（{len(buf)}/{expected}）")
                    with io_lock:
                        fh.seek(start)
                        fh.write(buf)
                        in_flight.pop(idx, None)
                        done_set.add(idx)
                        state["done_bytes"] += expected
                        tmp_meta = meta_path.with_suffix(".json.tmp")
                        tmp_meta.write_text(
                            json.dumps({"total_bytes": total_bytes, "chunk_size": chunk_size, "done": sorted(done_set)}),
                            encoding="utf-8",
                        )
                        os.replace(tmp_meta, meta_path)
                        _emit_progress(False)
                    return
                except InterruptedError:
                    raise
                except Exception as exc:
                    last_err = exc
                    with io_lock:
                        in_flight.pop(idx, None)
                    time.sleep(min(2.0, 0.5 * (attempt + 1)))
            raise RuntimeError(f"分片 #{idx} 下载失败：{last_err}")

        if pending:
            with io_lock:
                _emit_progress(True)
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(_PARALLEL_WORKERS, len(pending))) as pool:
                futures = [pool.submit(_worker, idx) for idx in pending]
                try:
                    for fut in concurrent.futures.as_completed(futures):
                        fut.result()
                except Exception:
                    for f in futures:
                        f.cancel()
                    raise

        fh.flush()
        fh.seek(0, os.SEEK_END)
        if len(done_set) != num_chunks or fh.tell() != total_bytes:
            raise RuntimeError(f"分片下载不完整（已完成 {len(done_set)}/{num_chunks}，实际大小 {fh.tell()}/{total_bytes}）")
    finally:
        fh.close()

    os.replace(part, dest)
    meta_path.unlink(missing_ok=True)


def _download_with_resume(
    urls: list[str],
    dest: Path,
    *,
    label: str,
    pct_start: int,
    pct_span: int,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> None:
    if dest.is_file() and dest.stat().st_size > 1_000_000:
        return
    if cancel_event and cancel_event.is_set():
        raise InterruptedError("已取消下载")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")

    # 大文件（>=20 MB）且服务器支持 Range 206 时启用 8 线程并发分片，突破单连接限速
    total_probe, preferred_urls = _probe_parallel_range(urls)
    if total_probe >= _PARALLEL_THRESHOLD_BYTES:
        _download_parallel_chunks(
            preferred_urls,
            dest,
            part,
            total_probe,
            label=label,
            pct_start=pct_start,
            pct_span=pct_span,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
        return

    last_err: Exception | None = None
    timeout_cfg = httpx.Timeout(25.0, connect=15.0, read=25.0)
    for url in preferred_urls:
        for attempt in range(8):
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("已取消下载")
            existing = part.stat().st_size if part.is_file() else 0
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
            if existing > 0:
                headers["Range"] = f"bytes={existing}-"

            try:
                with httpx.Client(trust_env=False, follow_redirects=True, timeout=timeout_cfg) as client:
                    with client.stream("GET", url, headers=headers) as resp:
                        status = resp.status_code
                        if status == 416 and existing > 1_000_000:
                            cr = resp.headers.get("Content-Range", "")
                            m_tot = cr.rsplit("/", 1)[-1] if "/" in cr else ""
                            if m_tot.isdigit() and int(m_tot) == existing:
                                os.replace(part, dest)
                                return
                            raise RuntimeError(f"断点续传范围冲突 (HTTP 416, existing={existing}, Content-Range={cr})")
                        if status >= 400:
                            raise RuntimeError(f"HTTP {status}")

                        mode = "ab" if (status == 206 and existing > 0) else "wb"
                        if mode == "wb":
                            existing = 0

                        total_bytes = _parse_total_from_range_resp(resp, existing if status != 206 else 0)
                        downloaded = existing
                        t_last = time.monotonic()
                        bytes_last = downloaded

                        with open(part, mode) as fh:
                            for chunk in resp.iter_bytes(chunk_size=262144):
                                if cancel_event and cancel_event.is_set():
                                    raise InterruptedError("已取消下载")
                                if not chunk:
                                    continue
                                fh.write(chunk)
                                downloaded += len(chunk)
                                now = time.monotonic()
                                if progress_cb and (now - t_last >= 0.4):
                                    speed_mb = (downloaded - bytes_last) / max(0.05, now - t_last) / (1024 * 1024)
                                    frac = (downloaded / total_bytes) if total_bytes > 0 else 0.5
                                    pct = min(99, pct_start + int(pct_span * frac))
                                    mb_done = downloaded / (1024 * 1024)
                                    mb_tot = total_bytes / (1024 * 1024) if total_bytes > 0 else 0.0
                                    tot_str = f" / {mb_tot:.0f}" if mb_tot > 0 else ""
                                    progress_cb(pct, f"正在下载 {label}：{mb_done:.0f}{tot_str} MB（{speed_mb:.1f} MB/s）")
                                    t_last = now
                                    bytes_last = downloaded

                if total_bytes > 0 and downloaded < total_bytes:
                    last_err = RuntimeError(f"连接提前断开（{downloaded}/{total_bytes} bytes），准备断点续传")
                    time.sleep(0.8)
                    continue
                os.replace(part, dest)
                return
            except InterruptedError:
                raise
            except Exception as e:
                last_err = e
                time.sleep(min(2.5, 0.6 * (attempt + 1)))
    raise RuntimeError(f"下载「{label}」失败（已尝试全部镜像与断点续传）：{last_err}")


def download_builtin_ai(
    model_key: str,
    *,
    progress_cb: Optional[Callable[[int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> dict:
    """一键断点续传下载推理引擎（llama-server）与选定的本地模型包。"""
    hw = probe_hardware_tier()
    cfg = BUILTIN_MODELS.get(model_key)
    if not cfg:
        raise ValueError(f"未知的内置模型档位：{model_key}")

    def _report(pct: int, msg: str):
        if progress_cb:
            progress_cb(pct, msg)

    # 0. 检查磁盘剩余空间（预留模型总大小 + 512MB 缓冲）
    need_mb = int(cfg.get("size_mb") or 1200) + (60 if _find_llama_server_exe() is None else 0) + 512
    try:
        free_mb = shutil.disk_usage(get_ai_runtime_root()).free // (1024 * 1024)
        if free_mb < need_mb:
            raise RuntimeError(f"磁盘剩余空间不足：当前可用约 {free_mb / 1024:.1f} GB，下载并配置该模型至少需要 {need_mb / 1024:.1f} GB")
    except OSError:
        pass

    # 1. 下载推理引擎 (若尚未就绪)
    if _find_llama_server_exe() is None:
        asset = LLAMA_CPP_ASSETS["vulkan" if hw["prefer_vulkan"] else "cpu"]
        zip_path = get_ai_runtime_root() / asset["name"]
        urls = [f"{pref}{asset['url']}" for pref in _GITHUB_MIRROR_PREFIXES]
        _report(2, f"正在准备本地 AI 加速引擎（{asset['size_mb']} MB）…")
        _download_with_resume(
            urls,
            zip_path,
            label="本地 AI 加速引擎",
            pct_start=2,
            pct_span=15,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
        _report(18, "正在解压本地 AI 引擎…")
        bin_dir = get_ai_bin_dir()
        bin_root = bin_dir.resolve()
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                fname = Path(member.filename).name
                if not fname or ".." in Path(member.filename).parts:
                    continue
                if fname.lower().endswith((".exe", ".dll")):
                    target = (bin_root / fname).resolve()
                    if target.parent != bin_root:
                        continue
                    with zf.open(member) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
        try:
            zip_path.unlink(missing_ok=True)
        except OSError:
            pass
        if _find_llama_server_exe() is None:
            raise RuntimeError("AI 引擎解压后未找到 llama-server.exe")

    # 2. 下载模型权重与（若有）视觉编码器 mmproj
    mdir = get_ai_models_dir() / model_key
    mdir.mkdir(parents=True, exist_ok=True)
    m_dest = mdir / cfg["model_file"]
    has_mm = bool(cfg.get("mmproj_file"))
    m_span = 52 if has_mm else 78

    _report(20, f"正在连接国内高速镜像准备模型：{cfg['label']}…")
    _download_with_resume(
        [_hf_mirror_url(cfg["repo"], cfg["model_file"]), _modelscope_url(cfg["repo"], cfg["model_file"])],
        m_dest,
        label=cfg["label"],
        pct_start=20,
        pct_span=m_span,
        progress_cb=progress_cb,
        cancel_event=cancel_event,
    )

    if has_mm:
        mm_dest = mdir / cfg["mmproj_file"]
        _download_with_resume(
            [_hf_mirror_url(cfg["repo"], cfg["mmproj_file"]), _modelscope_url(cfg["repo"], cfg["mmproj_file"])],
            mm_dest,
            label=f"{cfg['label']} · 板书识图组件",
            pct_start=72,
            pct_span=26,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )

    _report(100, f"✓ {cfg['label']} 已下载就绪，可立即离线使用！")
    return {"ok": True, "model_key": model_key, "label": cfg["label"]}


def _free_local_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class BuiltinAiManager:
    """内置 AI 进程生命周期与低内存闲置休眠管理器。"""

    def __init__(self):
        self._lifecycle_lock = threading.RLock()
        self._state_lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._port: int = 0
        self._api_key: str = ""
        self._active_model_key: str = ""
        self._backend: str = ""
        self._last_used_at: float = 0.0
        self._active_requests: int = 0
        self._sleep_timer: threading.Timer | None = None

    def _is_proc_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _schedule_idle_check(self) -> None:
        if self._sleep_timer is not None:
            self._sleep_timer.cancel()
        self._sleep_timer = threading.Timer(IDLE_TIMEOUT_SEC + 1.0, self._check_idle_sleep)
        self._sleep_timer.daemon = True
        self._sleep_timer.start()

    def _check_idle_sleep(self) -> None:
        should_stop = False
        with self._state_lock:
            if not self._is_proc_alive():
                return
            if self._active_requests > 0:
                self._schedule_idle_check()
                return
            elapsed = time.monotonic() - self._last_used_at
            if elapsed >= IDLE_TIMEOUT_SEC:
                should_stop = True
            else:
                remain = max(5.0, IDLE_TIMEOUT_SEC - elapsed + 0.5)
                self._sleep_timer = threading.Timer(remain, self._check_idle_sleep)
                self._sleep_timer.daemon = True
                self._sleep_timer.start()
        if should_stop:
            self.stop()

    def touch(self) -> None:
        with self._state_lock:
            self._last_used_at = time.monotonic()
            if self._is_proc_alive():
                self._schedule_idle_check()

    @contextmanager
    def acquire(self) -> Iterator[None]:
        """标记在途推理请求，防止 5 分钟闲置休眠在推理途中强杀服务进程。"""
        with self._state_lock:
            self._active_requests += 1
            self._last_used_at = time.monotonic()
        try:
            yield
        finally:
            with self._state_lock:
                self._active_requests = max(0, self._active_requests - 1)
                self._last_used_at = time.monotonic()
                if self._is_proc_alive():
                    self._schedule_idle_check()

    def stop(self) -> None:
        with self._lifecycle_lock:
            with self._state_lock:
                if self._sleep_timer is not None:
                    self._sleep_timer.cancel()
                    self._sleep_timer = None
                proc = self._proc
                self._proc = None
                self._port = 0
                self._api_key = ""
                self._active_model_key = ""
                self._backend = ""
            terminate_process_tree(proc, timeout=3.0)

    def delete_model(self, model_key: str) -> dict:
        key = (model_key or "").strip()
        if key not in BUILTIN_MODELS:
            raise ValueError(f"不支持清理的模型标识：{key}")
        with self._state_lock:
            is_active = self._is_proc_alive() and self._active_model_key == key
        if is_active:
            self.stop()
        sub = get_ai_models_dir() / key
        if sub.exists():
            shutil.rmtree(sub, ignore_errors=True)
        return self.status()

    def default_ready_model_key(self) -> str:
        hw = probe_hardware_tier()
        rec = hw["recommended_model"]
        if is_model_ready(rec):
            return rec
        for k in ("qwen25_vl_3b", "qwen3_4b", "qwen3_1.7b", "qwen25_vl_7b"):
            if is_model_ready(k):
                return k
        customs = list_custom_models()
        if customs:
            return customs[0]["key"]
        return rec

    def ensure_running(
        self,
        model_key: str = "",
        *,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> dict:
        with self._lifecycle_lock:
            target_key = model_key or self.default_ready_model_key()
            with self._state_lock:
                if self._is_proc_alive() and self._active_model_key == target_key:
                    self._last_used_at = time.monotonic()
                    self._schedule_idle_check()
                    return {
                        "base_url": f"http://127.0.0.1:{self._port}/v1",
                        "model": target_key,
                        "backend": self._backend,
                        "api_key": self._api_key or "local",
                    }

            exe = _find_llama_server_exe()
            if exe is None or not is_model_ready(target_key):
                raise RuntimeError(f"内置模型「{target_key}」尚未就绪，请先点击『📥 一键配置模型』完成自动准备")

            m_path, mm_path = _resolve_model_paths(target_key)
            if m_path is None:
                raise RuntimeError(f"未找到模型权重文件：{target_key}")

            if self._is_proc_alive():
                self.stop()
            else:
                sweep_orphan_processes_under(get_ai_runtime_root(), ("llama-server.exe",))

            hw = probe_hardware_tier()
            ngl_attempts = ["99", "0"] if hw["prefer_vulkan"] else ["0"]
            last_err = ""
            for ngl in ngl_attempts:
                if progress_cb:
                    mode_lbl = "GPU 加速" if ngl != "0" else "CPU 安全模式"
                    progress_cb(6, f"正在按需唤醒内置 AI（{mode_lbl}）…")
                port = _free_local_port()
                launch_token = secrets.token_urlsafe(24)
                cmd = [
                    str(exe),
                    "-m",
                    str(m_path),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--api-key",
                    launch_token,
                    "-c",
                    "4096",
                    "-t",
                    str(hw["safe_threads"]),
                    "-ngl",
                    ngl,
                    "--cache-type-k",
                    "q8_0",
                    "--cache-type-v",
                    "q8_0",
                    "-np",
                    "1",
                ]
                if mm_path is not None:
                    cmd.extend(["--mmproj", str(mm_path)])

                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
                log_path = get_ai_runtime_root() / "llama_server.log"
                log_fh = open(log_path, "wb")
                try:
                    proc = subprocess.Popen(
                        cmd,
                        cwd=str(exe.parent),
                        stdout=subprocess.DEVNULL,
                        stderr=log_fh,
                        creationflags=flags,
                    )
                    bind_background_process(proc)
                finally:
                    log_fh.close()
                sess = ResilientHttpSession(timeout=2.0, prefer_direct=True)
                ready = False
                try:
                    deadline = time.monotonic() + 45.0
                    while time.monotonic() < deadline:
                        if proc.poll() is not None:
                            err_tail = ""
                            if log_path.is_file():
                                err_tail = log_path.read_text(encoding="utf-8", errors="replace")[-280:]
                            last_err = err_tail or f"退出码 {proc.returncode}"
                            break
                        try:
                            r = sess.get(f"http://127.0.0.1:{port}/health", timeout=1.5, retries=0)
                            if r.status_code == 200:
                                ready = True
                                break
                        except Exception:
                            pass
                        time.sleep(0.35)
                finally:
                    sess.close()

                if ready:
                    backend_name = "Vulkan GPU" if ngl != "0" else "CPU AVX2"
                    with self._state_lock:
                        self._proc = proc
                        self._port = port
                        self._api_key = launch_token
                        self._active_model_key = target_key
                        self._backend = backend_name
                        self._last_used_at = time.monotonic()
                        self._schedule_idle_check()
                    return {
                        "base_url": f"http://127.0.0.1:{port}/v1",
                        "model": target_key,
                        "backend": backend_name,
                        "api_key": launch_token,
                    }

                if proc.poll() is None:
                    terminate_process_tree(proc, timeout=2.0)
                if not last_err:
                    last_err = "等待服务就绪超时 (45s)"

            raise RuntimeError(f"内置 AI 引擎启动失败：{last_err}")

    def get_model_profile(
        self,
        model_key: str = "",
        *,
        progress_cb: Optional[Callable[[int, str], None]] = None,
        custom_prompt: str = "",
    ) -> ModelProfile:
        info = self.ensure_running(model_key, progress_cb=progress_cb)
        return ModelProfile(
            preset="builtin_local",
            provider="openai",
            base_url=info["base_url"],
            api_key=info.get("api_key") or "local",
            model=info["model"],
            batch_size=12,
            custom_prompt=custom_prompt,
        )

    def status(self) -> dict:
        with self._state_lock:
            running = self._is_proc_alive()
            active_key = self._active_model_key
            backend = self._backend
            port = self._port
            idle_left = max(0, int(IDLE_TIMEOUT_SEC - (time.monotonic() - self._last_used_at))) if running else 0

        hw = probe_hardware_tier()
        rec = hw["recommended_model"]
        models_list = []
        ready_models = []
        mdir = get_ai_models_dir()
        for key, cfg in BUILTIN_MODELS.items():
            ready = is_model_ready(key)
            if ready:
                ready_models.append(key)
            part_file = mdir / key / (cfg["model_file"] + ".part")
            partial_mb = round(part_file.stat().st_size / (1024 * 1024), 1) if part_file.is_file() else 0.0
            models_list.append(
                {
                    **cfg,
                    "ready": ready,
                    "partialMb": partial_mb,
                    "recommended": key == rec,
                }
            )
        for c in list_custom_models():
            ready_models.append(c["key"])
            models_list.append(c)

        try:
            free_gb = round(shutil.disk_usage(get_ai_runtime_root()).free / (1024**3), 1)
        except OSError:
            free_gb = -1.0

        active_cfg = BUILTIN_MODELS.get(active_key, {})
        active_label = active_cfg.get("label") or active_key
        return {
            "runtimeReady": _find_llama_server_exe() is not None,
            "running": running,
            "activeModelKey": active_key,
            "activeModelLabel": active_label,
            "isVision": bool(active_cfg.get("vision", False)),
            "backend": backend,
            "port": port,
            "idleSecondsLeft": idle_left,
            "freeDiskGb": free_gb,
            "hardware": hw,
            "models": models_list,
            "readyModels": ready_models,
            "defaultModelKey": self.default_ready_model_key(),
        }


builtin_ai = BuiltinAiManager()
atexit.register(builtin_ai.stop)
