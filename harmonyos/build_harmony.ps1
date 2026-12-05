$ErrorActionPreference = 'Stop'
$hmRoot = $PSScriptRoot
Set-Location $hmRoot

$hvigorCmd = Get-Command hvigorw -ErrorAction SilentlyContinue
if (-not $hvigorCmd -and $env:DEVECO_SDK_HOME) {
    $cand = Join-Path (Split-Path $env:DEVECO_SDK_HOME -Parent) "tools\hvigor\bin\hvigorw.bat"
    if (Test-Path $cand) { $hvigorCmd = $cand }
}

if (-not $hvigorCmd) {
    Write-Host "提示: 未检测到全局 hvigorw，请使用 Huawei DevEco Studio 5.0+ 直接打开 harmonyos 目录构建签名 HAP，或将 DevEco tools\hvigor\bin 加入 PATH 后重跑本脚本。"
    exit 0
}

& $hvigorCmd assembleHap --mode module -p product=default -p buildMode=release --no-daemon
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$hap = Get-ChildItem -Path (Join-Path $hmRoot "entry\build") -Filter "*.hap" -Recurse | Select-Object -First 1
if ($hap) {
    $outDir = Join-Path (Split-Path $hmRoot -Parent) "成品"
    New-Item -ItemType Directory -Force -Path $outDir | Out-Null
    Copy-Item -Force $hap.FullName (Join-Path $outDir "知卷AI备考工坊_v5.5.0_HarmonyOS_NEXT.hap")
    Write-Host "✓ 已生成鸿蒙原生安装包: 成品\知卷AI备考工坊_v5.5.0_HarmonyOS_NEXT.hap"
}
