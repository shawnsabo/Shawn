# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

_BUILD_MODE = os.environ.get('CCTR_BUILD_MODE', 'onefile').strip().lower()
_ICON_PATH = 'cctr_export/ui/assets/app_icon.ico'

datas = [
    ('cctr_export/ui/web', 'cctr_export/ui/web'),
    ('cctr_export/ui/assets', 'cctr_export/ui/assets'),
]
binaries = []
hiddenimports = [
    'socksio',
    'certifi',
    'sqlite3',
    'ctypes.wintypes',
    'pypdf',
    'httpx',
    'websocket',
    'cctr_export.core.process_guard',
    'cctr_export.plugins',
    'cctr_export.plugins.ai_knowledge',
    'cctr_export.plugins.builtin_ai',
]

for pkg in ('ddddocr', 'onnxruntime', 'socksio', 'certifi'):
    tmp_datas, tmp_bins, tmp_hidden = collect_all(pkg)
    datas += tmp_datas
    binaries += tmp_bins
    hiddenimports += tmp_hidden

# 显式打包 PySide6 自带的可再分发 VC++ 2022 运行时 DLL（与 PySide6 / ONNX Runtime 编译版本严格一致）
# 严禁从宿主机 C:\Windows\System32 拷贝任何系统耦合 DLL（如 Win11 的 d3dcompiler_47.dll 依赖 Win11 私有 msvcp_win.dll，
# 拷贝到 Win10 会报 __std_parallel_algorithms_hw_threads 找不到入口；Win10/11 系统本身均自带与各自内核匹配的 d3dcompiler_47.dll）。
_runtime_dll_names = (
    'concrt140.dll',
    'msvcp140.dll',
    'msvcp140_1.dll',
    'msvcp140_2.dll',
    'msvcp140_codecvt_ids.dll',
    'vccorlib140.dll',
    'vcruntime140.dll',
    'vcruntime140_1.dll',
)
try:
    import PySide6

    _pyside_dir = Path(PySide6.__file__).resolve().parent
    _missing_rt = [n for n in _runtime_dll_names if not (_pyside_dir / n).is_file()]
    if _missing_rt:
        raise SystemExit(f'FATAL: Missing required VC++ runtime DLL(s) in PySide6: {_missing_rt}')
    for _dll_name in _runtime_dll_names:
        _src = _pyside_dir / _dll_name
        binaries.append((str(_src), '.'))
        if _dll_name in ('msvcp140.dll', 'msvcp140_1.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'):
            binaries.append((str(_src), 'onnxruntime/capi'))
except SystemExit:
    raise
except Exception as _exc:
    raise SystemExit(f'FATAL: Failed to locate PySide6 VC++ runtime DLLs: {_exc}')

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',
        'unittest',
        'pikepdf',
        'cv2',
        'PySide6.Qt3DAnimation',
        'PySide6.Qt3DCore',
        'PySide6.Qt3DExtras',
        'PySide6.Qt3DInput',
        'PySide6.Qt3DLogic',
        'PySide6.Qt3DRender',
        'PySide6.QtCharts',
        'PySide6.QtDataVisualization',
        'PySide6.QtGraphs',
        'PySide6.QtGraphsWidgets',
        'PySide6.QtQuick3D',
        'PySide6.QtSensors',
        'PySide6.QtSpatialAudio',
        'PySide6.QtLocation',
        'PySide6.QtPdf',
        'PySide6.QtPdfWidgets',
    ],
    noarchive=False,
    optimize=0,
)

# 过滤宿主机系统目录 (C:\Windows\*)、mise/Java/Anaconda 混入的 OS 耦合 DLL / UCRT / API-Set forwarder，
# 确保打包产物 100% 仅包含 Python 虚拟环境可跨系统再分发的独立运行库，兼容任意 Win10 / Win11 电脑。
_managed_runtime_lower = set(_runtime_dll_names)
_win_dir_norm = os.environ.get('WINDIR', r'C:\Windows').replace('\\', '/').lower().rstrip('/') + '/'
_required_qt6_dlls = {
    'qt6core.dll', 'qt6gui.dll', 'qt6network.dll', 'qt6opengl.dll',
    'qt6positioning.dll', 'qt6printsupport.dll', 'qt6qml.dll',
    'qt6qmlmeta.dll', 'qt6qmlmodels.dll', 'qt6qmlworkerscript.dll',
    'qt6quick.dll', 'qt6quickwidgets.dll', 'qt6svg.dll',
    'qt6webchannel.dll', 'qt6webenginecore.dll', 'qt6webenginewidgets.dll',
    'qt6widgets.dll',
}
_unused_qt_plugins = {
    'qpdf.dll',
    'qtvirtualkeyboardplugin.dll',
    'qtposition_nmea.dll',
    'qmldbg_quick3dprofiler.dll',
}


def _should_drop_bundle_entry(dest_norm: str, src_norm: str) -> bool:
    base = Path(dest_norm).name
    # 0. 严禁打入宿主机系统 d3dcompiler_47.dll 及已裁剪模块的孤立 Qt 插件
    if base == 'd3dcompiler_47.dll' or base in _unused_qt_plugins:
        return True
    # 1. 排除未使用的 ddddocr 模型（DdddOcr 默认只加载 common_old.onnx + charsets.json）
    if base in ('common.onnx', 'common_det.onnx'):
        return True
    # 2. 排除 PIL avif 编解码大二进制（板书/题图仅用 PNG/JPEG/WEBP/BMP）
    if base.startswith('_avif.') and ('pil/' in dest_norm or '/pil/' in src_norm):
        return True
    # 3. 排除 QtWebEngine 调试资源包，但保留 opengl32sw.dll 作为无显卡/RDP/虚拟机兜底软光栅
    if (
        base in (
            'qtwebengine_devtools_resources.debug.pak',
            'qtwebengine_resources.debug.pak',
            'qtwebengine_devtools_resources.pak',
        )
        or base.endswith('.debug.bin')
        or base.endswith('.debug.pak')
        or base.startswith('qmldbg_')
        or '/qmltooling/' in dest_norm
        or '/qmltooling/' in src_norm
    ):
        return True
    # 4. 仅保留 QtWidgets + QWebEngineView 所需的精确 Qt6*.dll 闭环，移除 Quick3D / Pdf / ShaderTools / Controls2
    if base.startswith('qt6') and base.endswith('.dll') and base not in _required_qt6_dlls:
        return True
    # 5. 移除 QML 运行库与非中英文翻译文件
    if dest_norm.startswith('pyside6/qml/') or '/pyside6/qml/' in src_norm:
        return True
    if 'qtwebengine_locales/' in dest_norm and base not in ('zh-cn.pak', 'en-us.pak'):
        return True
    if dest_norm.startswith('pyside6/translations/') and base.endswith('.qm') and not (base.endswith('_zh_cn.qm') or base.endswith('_en.qm')):
        return True
    return False


_filtered_binaries = []
_seen_dests = set()
for _dest, _src, _typecode in a.binaries:
    _dest_norm = str(_dest).replace('\\', '/').lower()
    _src_norm = str(_src).replace('\\', '/').lower()
    _base = Path(_dest_norm).name

    # 绝不打包宿主机 C:\Windows 系统目录 DLL、UCRT 与 API-Set forwarder；避免把 Win11 系统专属 DLL 带到 Win10
    if _src_norm.startswith(_win_dir_norm) or '/windows/system32/' in _src_norm or '/windows/syswow64/' in _src_norm or '/windows/winsxs/' in _src_norm:
        continue
    if _base == 'ucrtbase.dll' or _base.startswith('api-ms-win-crt-') or _base.startswith('api-ms-win-core-'):
        continue
    if any(bad in _src_norm for bad in ('/mise/installs/java', '/jdk', '/jre', '/anaconda', '/miniconda')):
        continue
    if _should_drop_bundle_entry(_dest_norm, _src_norm):
        continue
    # 根目录及 onnxruntime/capi 的 VC++ 运行时仅保留 PySide6 同一套可再分发一致版本
    if _base in _managed_runtime_lower and ('/' not in _dest_norm or _dest_norm.startswith('onnxruntime/capi/')):
        if '/pyside6/' not in _src_norm:
            continue
    if _dest_norm in _seen_dests:
        continue
    _seen_dests.add(_dest_norm)
    _filtered_binaries.append((_dest, _src, _typecode))

a.datas = [
    (_dest, _src, _typecode)
    for (_dest, _src, _typecode) in a.datas
    if not _should_drop_bundle_entry(str(_dest).replace('\\', '/').lower(), str(_src).replace('\\', '/').lower())
]

# 构建期强制校验：确认最终 binaries 与 datas 均 0 个来自宿主机 Windows 系统目录
for _d, _s, _t in (_filtered_binaries + a.datas):
    _sn = str(_s).replace('\\', '/').lower()
    if (
        _sn.startswith(_win_dir_norm)
        or '/windows/system32/' in _sn
        or '/windows/syswow64/' in _sn
        or '/windows/winsxs/' in _sn
    ):
        raise SystemExit(f'FATAL: Forbidden host OS binary/asset detected in bundle: {_s}')

a.binaries = _filtered_binaries

pyz = PYZ(a.pure)

if _BUILD_MODE == 'onedir':
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name='CCTRCloudExportDesktop',
        icon=_ICON_PATH,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name='CCTRCloudExport_onedir',
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name='CCTRCloudExportDesktop',
        icon=_ICON_PATH,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
    )
