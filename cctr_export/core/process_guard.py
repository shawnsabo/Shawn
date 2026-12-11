"""后台子进程零残留守护器（Windows NT 内核级 Job Object + 进程树清理 + 孤儿进程回收）。

确保无论用户通过：
1. 点击右上角关闭 / Alt+F4 正常退出；
2. QApplication.quit() / 系统注销关机；
3. 任务管理器「结束任务」(TerminateProcess) 或极端崩溃强退；
软件拉起的内置 AI (llama-server.exe) 与无头渲染浏览器 (msedge/chrome/chromium) 均 100% 同步销毁，绝不残留后台吃内存。
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import signal
import subprocess
import threading
from pathlib import Path

_JOB_HANDLE: int | None = None
_JOB_LOCK = threading.Lock()
_K32 = ctypes.WinDLL("kernel32", use_last_error=True) if os.name == "nt" else None

_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JobObjectExtendedLimitInformation = 9

_PROCESS_TERMINATE = 0x0001
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TH32CS_SNAPPROCESS = 0x00000002


if os.name == "nt":
    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", ctypes.c_uint32),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", ctypes.c_uint32),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", ctypes.c_uint32),
            ("SchedulingClass", ctypes.c_uint32),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]


def _ensure_win32_job() -> int | None:
    """创建与当前主进程生命周期绑定的 Windows Job Object（主进程死则内核级秒杀全部绑定子进程）。"""
    global _JOB_HANDLE
    if os.name != "nt":
        return None
    with _JOB_LOCK:
        if _JOB_HANDLE is not None:
            return _JOB_HANDLE
        try:
            k32 = _K32
            if k32 is None:
                return None
            k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
            k32.SetInformationJobObject.restype = wintypes.BOOL
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL

            h_job = k32.CreateJobObjectW(None, None)
            if not h_job:
                return None

            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            ok = k32.SetInformationJobObject(
                h_job,
                _JobObjectExtendedLimitInformation,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            if not ok:
                k32.CloseHandle(h_job)
                return None

            _JOB_HANDLE = int(h_job)
            return _JOB_HANDLE
        except Exception:
            return None


def bind_background_process(proc: subprocess.Popen | None) -> bool:
    """将后台服务子进程绑定至内核守护对象；父进程无论正常退出还是被任务管理器强杀，子进程均自动随亡。"""
    if proc is None or proc.poll() is not None:
        return False
    if os.name != "nt":
        return False
    h_job = _ensure_win32_job()
    if not h_job:
        return False
    try:
        k32 = _K32
        if k32 is None:
            return False
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL

        raw_handle = getattr(proc, "_handle", None)
        if raw_handle:
            if k32.AssignProcessToJobObject(wintypes.HANDLE(h_job), wintypes.HANDLE(int(raw_handle))):
                return True

        h_proc = k32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, int(proc.pid))
        if not h_proc:
            return False
        try:
            return bool(k32.AssignProcessToJobObject(wintypes.HANDLE(h_job), h_proc))
        finally:
            k32.CloseHandle(h_proc)
    except Exception:
        return False


def terminate_process_tree(proc: subprocess.Popen | None, timeout: float = 2.5) -> None:
    """安全终止后台子进程及其完整子进程树（防止无头浏览器 GPU/Renderer 子进程残留）。"""
    if proc is None:
        return
    pid = getattr(proc, "pid", None)
    if proc.poll() is not None:
        return

    if os.name == "nt" and pid:
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3.0,
                creationflags=flags,
            )
        except Exception:
            pass
        try:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=min(1.0, max(0.2, timeout * 0.4)))
        except Exception:
            pass
        try:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=1.0)
        except Exception:
            pass
        return

    try:
        proc.terminate()
        proc.wait(timeout=timeout)
    except Exception:
        try:
            if pid:
                os.kill(pid, signal.SIGKILL)
            else:
                proc.kill()
        except Exception:
            pass


def sweep_orphan_processes_under(dir_path: Path, exe_names: tuple[str, ...] = ("llama-server.exe",)) -> int:
    """毫秒级纯 Win32 API 扫描并清理指定私有运行目录下可能遗留的孤儿进程（绝不误杀系统或其他软件同名进程）。"""
    if os.name != "nt":
        return 0
    try:
        norm_prefix = os.path.normcase(str(dir_path.resolve())).rstrip("\\/") + "\\"
    except Exception:
        return 0
    if not Path(norm_prefix).exists():
        return 0

    target_names = {n.lower() for n in exe_names}
    killed = 0
    my_pid = os.getpid()

    try:
        k32 = ctypes.windll.kernel32
        k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
        k32.Process32FirstW.restype = wintypes.BOOL
        k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
        k32.Process32NextW.restype = wintypes.BOOL
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k32.TerminateProcess.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]

        snap = k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
        if not snap or snap == wintypes.HANDLE(-1).value:
            return 0
        try:
            entry = _PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            has_item = k32.Process32FirstW(snap, ctypes.byref(entry))
            while has_item:
                pid = int(entry.th32ProcessID)
                name = str(entry.szExeFile or "").lower()
                if pid != my_pid and name in target_names:
                    h_proc = k32.OpenProcess(
                        _PROCESS_QUERY_LIMITED_INFORMATION | _PROCESS_TERMINATE, False, pid
                    )
                    if h_proc:
                        try:
                            buf = ctypes.create_unicode_buffer(1024)
                            sz = wintypes.DWORD(1024)
                            if k32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(sz)):
                                full_path = os.path.normcase(buf.value)
                                if full_path.startswith(norm_prefix):
                                    if k32.TerminateProcess(h_proc, 1):
                                        killed += 1
                        finally:
                            k32.CloseHandle(h_proc)
                has_item = k32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            k32.CloseHandle(snap)
    except Exception:
        pass
    return killed
