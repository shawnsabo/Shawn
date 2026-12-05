"""Android (Jetpack Compose + HarmonyOS 4 EasyGo) & HarmonyOS NEXT (Stage / ArkTS) v5.5 跨端完整性测试"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_android_v55_brand_adaptive_icons_easygo_and_sync_extractor():
    and_root = ROOT / "android" / "app"
    gradle = (and_root / "build.gradle.kts").read_text(encoding="utf-8")
    assert 'versionName = "5.5.0"' in gradle

    strings_xml = (and_root / "src/main/res/values/strings.xml").read_text(encoding="utf-8")
    assert "知卷 · AI 备考工坊" in strings_xml

    manifest = (and_root / "src/main/AndroidManifest.xml").read_text(encoding="utf-8")
    assert "@mipmap/ic_launcher" in manifest
    assert "EasyGoClient" in manifest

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
    assert app_cfg["versionName"] == "5.5.0"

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
