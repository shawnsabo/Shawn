@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0.."

echo === 1/3 Sync venv dependencies ===
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller
if errorlevel 1 exit /b 1

echo === 2/3 Build standalone onefile desktop EXE ===
set "PATH=%SystemRoot%\System32;%SystemRoot%;%SystemRoot%\System32\Wbem;%SystemRoot%\System32\WindowsPowerShell\v1.0"
.\.venv\Scripts\python.exe -m PyInstaller --clean --noconfirm CCTRCloudExportDesktop.spec
if errorlevel 1 exit /b 1

echo === 3/3 Copy outputs to 成品 ===
if not exist "成品" mkdir "成品"
if not exist dist\CCTRCloudExportDesktop.exe exit /b 1
copy /Y dist\CCTRCloudExportDesktop.exe "成品\CCTRCloudExportDesktop.exe" >nul
if errorlevel 1 exit /b 1
copy /Y dist\CCTRCloudExportDesktop.exe "成品\知卷AI备考工坊_v6.0.0_绿色免安装版.exe" >nul
if errorlevel 1 echo WARN: target portable exe may be locked in use; dist\CCTRCloudExportDesktop.exe is updated.
echo Build done: dist\CCTRCloudExportDesktop.exe