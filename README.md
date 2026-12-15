# 知卷 · AI 备考工坊 (ZhiJuan Studio) · 全平台题库抓取与内置 AI 讲义套件

> 桌面端（Windows PySide6 + Chromium/Edge + QtWebEngine）与安卓端（Kotlin Jetpack Compose）统一排版管线  
> 离线验证码 OCR · 全量分页完整性核对 · A4 10.5pt 统一字号与公式等比排版

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

---

## 直接运行成品

前往 [最新发布页面 (v6.0.1)](https://github.com/shawnsabo/Shawn/releases/latest) 下载成品；源码仓库不包含 `成品/` 文件夹中的安装包：

- `知卷AI备考工坊_v6.0.0_一键安装包.exe`（同 `CCTRCloudExportSetup.exe`）：Windows 图形一键安装包（无需管理员权限，自动释放整合完整运行时的桌面端、自检环境与代理组件，并支持系统「应用和功能」与独立 `Uninstall.exe` 标准卸载）。
- `知卷AI备考工坊_v6.0.0_绿色免安装版.exe`（同 `CCTRCloudExportDesktop.exe`）：Windows 桌面版免安装绿色单文件程序（内置 VS2022 VC++ 运行时、Python 3.13、`QtWebEngine`、`ddddocr` 离线识码与内置本地多模态 AI 调度器）。
- `知卷AI备考工坊_v6.0.1_Android与鸿蒙4通用版.apk`（同 `CCTRCloudExportAndroid.apk`）：Android 手机/平板与华为 HarmonyOS 3.x/4.x（含 MatePad 平行视界 EasyGo 与折叠屏多窗）通用安装包，搭载端侧 ONNX/NNAPI 自动识码、双引擎后台矢量 PDF 制版、磁盘级断点续导出、移动端闲置资源自动释放、四平台同步抓题、AI 考点融合/讲题/刷题自测与多格式导出。
- `harmonyos/`（`知卷AI备考工坊_v6.0.0_HarmonyOS_NEXT原生工程包.zip`）：纯血鸿蒙 **HarmonyOS NEXT (5.0+ / API 12+)** Stage 模型 + 严格类型 ArkTS 原生工程，适配鸿蒙直板机、折叠屏、MatePad 与 2in1 鸿蒙电脑。

---

## 核心特性

1. **离线验证码 OCR**：Windows 使用内置 `ddddocr`，Android 使用内置 ONNX 模型，本地完成识别并自动填充。
2. **多平台统一题库与 AI 考点工坊**：支持融智云考、超星学习通、雨课堂、智慧树/MOOC 与 `.xlsx` / `.docx` / `.md` / `.json` / Anki `.tsv` 双向导入导出；内置本地多模态 AI（免 Key、按需唤醒、5 分钟闲置休眠）及网页版千问/豆包一键协同。
3. **学生备考闭环**：支持「背题精讲 / 隐藏答案自测」双模式、主观题「先看参考答案再自评」、错题自动归集与错题本专项导出、AI 私教追问与变式练习，并自动持久化工作区进度。
4. **安全与排版校验**：默认剥离混乱行内样式并统一 `10.5pt` + A4 `18mm` 留白；严格 HTML 标签白名单与防 XSS/SSRF 检查；内置安全桌面安装包与独立标准 `Uninstall.exe`。

---

## 仓库结构

```text
cctr_export/            桌面端源码（PySide6 WebView + Core 引擎 + AI 插件）
  ├─ core/              API、验证码 OCR、富文本/PDF 校验、内核管理、任务引擎
  ├─ plugins/           AI 考点分类融合引擎与内置 GGUF 模型调度器
  └─ ui/                桌面端工作台界面与 QWebChannel 桥接
android/                安卓端源码（Kotlin + Jetpack Compose + ONNX OCR）
harmonyos/              HarmonyOS NEXT 原生 Stage/ArkTS 工程
desktop/                桌面端 PyInstaller 单文件/目录版与安装器脚本
tests/                  Python 自动化单元测试、安全性回归与安装/卸载端到端测试
main.py                 桌面端入口
```

---

## 从源码开发与打包

### 桌面端

```bat
python -m pip install -r requirements.txt
python main.py
```

单文件构建：`desktop\build_desktop.bat`（输出到 `成品\CCTRCloudExportDesktop.exe`）。  
一键安装包构建：`powershell -ExecutionPolicy Bypass -File desktop\build_installer.ps1`（输出到 `成品\CCTRCloudExportSetup.exe`）。

### 安卓端

```bat
android\gradlew.bat -p android testDebugUnitTest assembleRelease
```

---

## 致谢与免责声明

- 桌面端在 `~/.cctr_export/tasks.db` 与 `~/.cctr_export/ai_workspace_state.json` 保存本地任务记录与复习进度（绝不落盘存储明文登录密码）；常用账号列表仅记录学校代码与学号以便快速填入。
- 本工具仅供个人学习与课程资料整理使用，请遵守所在学校与平台规范。
- 原始桌面工具来源：[shawnsabo](https://github.com/shawnsabo)
