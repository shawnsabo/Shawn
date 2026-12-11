# 知卷 · AI 备考工坊 — 纯血鸿蒙版 (HarmonyOS NEXT / Stage 模型 / ArkTS)

本目录为适配 **HarmonyOS NEXT 5.0+ (API 12 / 13+)** 的原生 Stage 模型 ArkTS 工程，同时支持鸿蒙直板手机（Mate / Pura 系列）、折叠屏（Mate X）、平板（MatePad）与鸿蒙电脑（2in1 MateBook）。

> 注：对于 **HarmonyOS 3.x / 4.0 / 4.2 / 4.3** 设备，可直接安装 `成品/知卷AI备考工坊_v6.0.0_Android与鸿蒙4通用版.apk`（已内置华为 `EasyGo` 平行视界与折叠屏多窗配置）。

## 核心能力
- **全平台题库捕获 (`ArkWeb`)**：融智云考原生 `RSA1024|PKCS1` 加密登录 + 超星学习通、雨课堂（含 PPT 课件嵌题）、智慧树、中国大学 MOOC 同步提取。
- **零权限系统文件交互 (`CoreFileKit`)**：采用鸿蒙原生 `DocumentViewPicker` 导入题库/讲义并直存 `.xlsx` / `.docx` / `.html` / `.tsv` / `.md` / `.json` 至系统「文件管理」。
- **与桌面端 v6.0 同源的 AI 备考引擎 (`AiKnowledgeEngine.ets`)**：
  - 分节 TF-IDF 语义聚类、跨章板书公式路由与子句级公式去重；
  - 四大免打字复习场景 + 系统剪贴板 (`@kit.BasicServicesKit` `pasteboard`) 一键复制并拉起豆包 / 通义千问 / Kimi / 腾讯元宝；
  - 支持局域网直连电脑端「知卷内置 AI (`llama-server` / `Ollama`)」与云端多模态 API、私教讲题与 CoT 变式题代数验算守卫；
  - 原生「背题精讲 / 刷题自测」双模式切换、主观题先看参考答案再自评、错题过滤、单题重做与离线/远程 AI 私教；
  - 工作区进度自动保存至沙盒 (`filesDir/zhijuan_workspace.json`)，并随系统深色模式动态适配。

## 编译与运行方式
1. 使用 **Huawei DevEco Studio 5.0.1+** 直接打开本 `harmonyos` 目录；
2. 在 `File -> Project Structure -> Signing Configs` 勾选 `Automatically generate signature` 自动签名；
3. 连接鸿蒙真机或启动 HarmonyOS NEXT 模拟器，点击 `Run 'entry'` 或执行 `powershell -File build_harmony.ps1` 生成 `.hap` 安装包。
