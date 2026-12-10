using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("知卷 · AI 备考工坊 卸载程序")]
[assembly: AssemblyProduct("知卷 · AI 备考工坊")]
[assembly: AssemblyVersion("5.5.0.0")]
[assembly: AssemblyFileVersion("5.5.0.0")]

namespace CCTRCloudSetup
{
    internal static class UninstallProgram
    {
        private const string UninstallRegPath = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\CCTRCloudExport";
        private const string AppDisplayName = "知卷 · AI 备考工坊";
        private const string InstallManifestName = "install_manifest.txt";

        [STAThread]
        private static int Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            bool quiet = false;
            bool purgeData = false;
            foreach (string a in args)
            {
                if (string.Equals(a, "--quiet", StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(a, "/S", StringComparison.OrdinalIgnoreCase))
                {
                    quiet = true;
                }
                else if (string.Equals(a, "--purge-data", StringComparison.OrdinalIgnoreCase))
                {
                    purgeData = true;
                }
            }

            string installDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\', '/');
            if (quiet)
            {
                try
                {
                    PerformUninstall(installDir, purgeData, _ => { });
                    ScheduleSelfDelete(installDir);
                    return 0;
                }
                catch
                {
                    return 1;
                }
            }

            using (var form = new UninstallForm(installDir))
            {
                Application.Run(form);
            }
            return 0;
        }

        internal static void KillRunningApp(string installDir)
        {
            string normPrefix = installDir.TrimEnd('\\', '/') + "\\";
            string aiRuntimePrefix = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
                ".cctr_export",
                "ai_runtime"
            ) + "\\";
            foreach (string procName in new[] { "CCTRCloudExportDesktop", "QtWebEngineProcess", "llama-server" })
            {
                foreach (var proc in Process.GetProcessesByName(procName))
                {
                    try
                    {
                        string modPath = proc.MainModule != null ? proc.MainModule.FileName : "";
                        bool inInstall = !string.IsNullOrEmpty(modPath) && modPath.StartsWith(normPrefix, StringComparison.OrdinalIgnoreCase);
                        bool inAiRuntime = !string.IsNullOrEmpty(modPath) && modPath.StartsWith(aiRuntimePrefix, StringComparison.OrdinalIgnoreCase);
                        if (!inInstall && !inAiRuntime)
                        {
                            continue;
                        }
                        proc.Kill();
                        proc.WaitForExit(3000);
                    }
                    catch
                    {
                    }
                }
            }
        }

        internal static bool IsProtectedOrUnsafeRoot(string dir)
        {
            if (string.IsNullOrWhiteSpace(dir))
            {
                return true;
            }
            string norm;
            try
            {
                norm = Path.GetFullPath(dir.Trim()).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            }
            catch
            {
                return true;
            }
            if (string.IsNullOrEmpty(norm))
            {
                return true;
            }
            string root = Path.GetPathRoot(norm) ?? "";
            if (!string.IsNullOrEmpty(root) &&
                string.Equals(norm, root.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar), StringComparison.OrdinalIgnoreCase))
            {
                return true;
            }

            var protectedFolders = new[]
            {
                Environment.SpecialFolder.Desktop,
                Environment.SpecialFolder.DesktopDirectory,
                Environment.SpecialFolder.CommonDesktopDirectory,
                Environment.SpecialFolder.UserProfile,
                Environment.SpecialFolder.MyDocuments,
                Environment.SpecialFolder.Personal,
                Environment.SpecialFolder.CommonDocuments,
                Environment.SpecialFolder.ApplicationData,
                Environment.SpecialFolder.LocalApplicationData,
                Environment.SpecialFolder.CommonApplicationData,
                Environment.SpecialFolder.ProgramFiles,
                Environment.SpecialFolder.ProgramFilesX86,
                Environment.SpecialFolder.Windows,
                Environment.SpecialFolder.System,
                Environment.SpecialFolder.SystemX86,
                Environment.SpecialFolder.StartMenu,
                Environment.SpecialFolder.Programs,
                Environment.SpecialFolder.CommonPrograms,
                Environment.SpecialFolder.Favorites,
                Environment.SpecialFolder.MyPictures,
                Environment.SpecialFolder.MyMusic,
                Environment.SpecialFolder.MyVideos,
            };

            foreach (var sp in new[]
            {
                Environment.SpecialFolder.UserProfile,
                Environment.SpecialFolder.DesktopDirectory,
                Environment.SpecialFolder.MyDocuments,
                Environment.SpecialFolder.Windows,
            })
            {
                try
                {
                    string p = Environment.GetFolderPath(sp);
                    if (!string.IsNullOrWhiteSpace(p))
                    {
                        string guarded = Path.GetFullPath(p).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                        if (guarded.StartsWith(norm + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                        {
                            return true;
                        }
                    }
                }
                catch { }
            }

            foreach (var sf in protectedFolders)
            {
                try
                {
                    string p = Environment.GetFolderPath(sf);
                    if (string.IsNullOrWhiteSpace(p))
                    {
                        continue;
                    }
                    string np = Path.GetFullPath(p).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                    if (string.Equals(norm, np, StringComparison.OrdinalIgnoreCase))
                    {
                        return true;
                    }
                }
                catch { }
            }

            try
            {
                string userProf = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
                if (!string.IsNullOrWhiteSpace(userProf))
                {
                    foreach (string sub in new[] { "Desktop", "Documents", "Downloads", @"OneDrive\Desktop", @"OneDrive\Documents" })
                    {
                        string cand = Path.GetFullPath(Path.Combine(userProf, sub)).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                        if (string.Equals(norm, cand, StringComparison.OrdinalIgnoreCase))
                        {
                            return true;
                        }
                    }
                }
                foreach (string envName in new[] { "OneDrive", "OneDriveConsumer", "OneDriveCommercial" })
                {
                    string od = (Environment.GetEnvironmentVariable(envName) ?? "").Trim();
                    if (string.IsNullOrEmpty(od)) continue;
                    foreach (string sub in new[] { "", "Desktop", "Documents", "桌面", "文档" })
                    {
                        string cand = Path.GetFullPath(string.IsNullOrEmpty(sub) ? od : Path.Combine(od, sub))
                            .TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                        if (string.Equals(norm, cand, StringComparison.OrdinalIgnoreCase))
                        {
                            return true;
                        }
                    }
                }
                string tempDir = Path.GetFullPath(Path.GetTempPath()).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                if (string.Equals(norm, tempDir, StringComparison.OrdinalIgnoreCase))
                {
                    return true;
                }
            }
            catch { }

            return false;
        }

        private static bool IsDirectoryEmpty(string dir)
        {
            try
            {
                using (var en = Directory.EnumerateFileSystemEntries(dir).GetEnumerator())
                {
                    return !en.MoveNext();
                }
            }
            catch
            {
                return false;
            }
        }

        private static bool HasReparsePointBetween(string rootDir, string filePath)
        {
            try
            {
                string cur = Path.GetDirectoryName(filePath);
                while (!string.IsNullOrEmpty(cur) && cur.Length >= rootDir.Length)
                {
                    if ((File.GetAttributes(cur) & FileAttributes.ReparsePoint) != 0)
                    {
                        return true;
                    }
                    if (string.Equals(cur.TrimEnd('\\', '/'), rootDir.TrimEnd('\\', '/'), StringComparison.OrdinalIgnoreCase))
                    {
                        break;
                    }
                    cur = Path.GetDirectoryName(cur);
                }
            }
            catch
            {
                return true;
            }
            return false;
        }

        internal static void PerformUninstall(string installDir, bool purgeUserData, Action<string> log)
        {
            log("正在关闭运行中的桌面端进程...");
            KillRunningApp(installDir);

            string normInstallDir = Path.GetFullPath(installDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            string fullInstallRoot = normInstallDir + Path.DirectorySeparatorChar;

            // 仅当本目录与系统登记的安装位置一致（或登记缺失但当前目录确有本程序特征）时，才移除全局快捷方式与卸载注册表项
            bool shouldRemoveGlobalEntries = false;
            try
            {
                using (RegistryKey rk = Registry.CurrentUser.OpenSubKey(UninstallRegPath))
                {
                    string regLoc = rk != null ? ((rk.GetValue("InstallLocation") as string) ?? "").Trim() : "";
                    if (string.IsNullOrEmpty(regLoc))
                    {
                        shouldRemoveGlobalEntries = File.Exists(Path.Combine(normInstallDir, "CCTRCloudExportDesktop.exe"))
                            || File.Exists(Path.Combine(normInstallDir, InstallManifestName));
                    }
                    else
                    {
                        string normReg = Path.GetFullPath(regLoc).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                        shouldRemoveGlobalEntries = string.Equals(normInstallDir, normReg, StringComparison.OrdinalIgnoreCase);
                    }
                }
            }
            catch
            {
                shouldRemoveGlobalEntries = true;
            }

            if (shouldRemoveGlobalEntries)
            {
                string desktopShortcut = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
                    AppDisplayName + ".lnk"
                );
                TryDeleteFile(desktopShortcut, log);

                string startMenuDir = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.Programs),
                    AppDisplayName
                );
                TryDeleteDir(startMenuDir, log);

                try
                {
                    Registry.CurrentUser.DeleteSubKeyTree(UninstallRegPath, false);
                    log("已移除 Windows 系统卸载注册表项");
                }
                catch (Exception ex)
                {
                    log("清理注册表提示: " + ex.Message);
                }
            }
            else
            {
                log("检测到当前目录非主安装目录，保留主安装目录的快捷方式与系统卸载注册表项。");
            }

            string manifestPath = Path.Combine(normInstallDir, InstallManifestName);

            if (File.Exists(manifestPath))
            {
                log("正在按安装清单精确清理程序文件（绝不触碰用户个人文件）...");
                var candidateDirs = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                string[] lines = File.ReadAllLines(manifestPath, Encoding.UTF8);
                int removedCount = 0;
                foreach (string rawLine in lines)
                {
                    string rel = (rawLine ?? "").Trim()
                        .Replace('/', Path.DirectorySeparatorChar)
                        .TrimStart(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                    if (string.IsNullOrEmpty(rel))
                    {
                        continue;
                    }
                    if (string.Equals(rel, "Uninstall.exe", StringComparison.OrdinalIgnoreCase) ||
                        string.Equals(rel, InstallManifestName, StringComparison.OrdinalIgnoreCase))
                    {
                        continue;
                    }

                    string targetPath;
                    try
                    {
                        targetPath = Path.GetFullPath(Path.Combine(normInstallDir, rel));
                    }
                    catch
                    {
                        continue;
                    }
                    if (!targetPath.StartsWith(fullInstallRoot, StringComparison.OrdinalIgnoreCase))
                    {
                        continue;
                    }
                    if (HasReparsePointBetween(normInstallDir, targetPath))
                    {
                        continue;
                    }

                    if (File.Exists(targetPath) && TryDeleteFile(targetPath, _ => { }))
                    {
                        removedCount++;
                    }

                    string parent = Path.GetDirectoryName(targetPath);
                    while (!string.IsNullOrEmpty(parent) &&
                           parent.StartsWith(fullInstallRoot, StringComparison.OrdinalIgnoreCase))
                    {
                        candidateDirs.Add(parent);
                        parent = Path.GetDirectoryName(parent);
                    }
                }
                log("已精确移除 " + removedCount + " 个程序清单文件");

                var sortedDirs = new List<string>(candidateDirs);
                sortedDirs.Sort((a, b) => b.Length.CompareTo(a.Length));
                foreach (string subDir in sortedDirs)
                {
                    if (Directory.Exists(subDir) && !HasReparsePointBetween(normInstallDir, Path.Combine(subDir, "x")) && IsDirectoryEmpty(subDir))
                    {
                        try
                        {
                            Directory.Delete(subDir, false);
                        }
                        catch { }
                    }
                }

                TryDeleteFile(manifestPath, log);
            }
            else
            {
                log("未检测到安装清单，已启用白名单安全清理模式（仅清理本软件核心程序文件）...");
                string desktopExe = Path.Combine(normInstallDir, "CCTRCloudExportDesktop.exe");
                TryDeleteFile(desktopExe, log);
                string internalDir = Path.Combine(normInstallDir, "_internal");
                if (Directory.Exists(internalDir) && File.Exists(Path.Combine(internalDir, "base_library.zip")))
                {
                    TryDeleteDir(internalDir, log);
                }
                else if (Directory.Exists(internalDir))
                {
                    log("安全跳过非本软件标准特征的 _internal 目录：" + internalDir);
                }
            }

            if (purgeUserData)
            {
                string userData = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
                    ".cctr_export"
                );
                TryDeleteDir(userData, log);
            }

            log("程序文件安全清理完成（已启用白名单与清单保护，绝不删除您的个人文件）。");
        }

        internal static void ScheduleSelfDelete(string installDir)
        {
            try
            {
                string normInstallDir = Path.GetFullPath(installDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                string selfExe = Process.GetCurrentProcess().MainModule != null
                    ? Process.GetCurrentProcess().MainModule.FileName
                    : Path.Combine(normInstallDir, "Uninstall.exe");
                string manifestPath = Path.Combine(normInstallDir, InstallManifestName);
                string cmdExe = Path.Combine(Environment.SystemDirectory, "cmd.exe");

                // 通过环境变量 + 延迟变量展开 (!CCTR_*!) 传递路径，彻底杜绝 %VAR% 展开与引号破壳注入
                string script = "/d /v:on /c \"ping 127.0.0.1 -n 2 >nul & for /L %i in (1,1,10) do @(if exist \"!CCTR_SELF!\" (del /f /q \"!CCTR_SELF!\" >nul 2>&1 & if exist \"!CCTR_SELF!\" ping 127.0.0.1 -n 2 >nul)) & del /f /q \"!CCTR_MANIFEST!\" >nul 2>&1";
                if (!IsProtectedOrUnsafeRoot(normInstallDir))
                {
                    script += " & rmdir \"!CCTR_DIR!\" >nul 2>&1";
                }
                script += "\"";

                var psi = new ProcessStartInfo(cmdExe, script)
                {
                    CreateNoWindow = true,
                    UseShellExecute = false,
                    WindowStyle = ProcessWindowStyle.Hidden,
                    WorkingDirectory = Path.GetTempPath(),
                };
                psi.EnvironmentVariables["CCTR_SELF"] = selfExe;
                psi.EnvironmentVariables["CCTR_MANIFEST"] = manifestPath;
                psi.EnvironmentVariables["CCTR_DIR"] = normInstallDir;
                Process.Start(psi);
            }
            catch
            {
            }
        }

        private static bool TryDeleteFile(string path, Action<string> log)
        {
            try
            {
                if (File.Exists(path))
                {
                    try
                    {
                        var attrs = File.GetAttributes(path);
                        if ((attrs & FileAttributes.ReadOnly) != 0)
                        {
                            File.SetAttributes(path, attrs & ~FileAttributes.ReadOnly);
                        }
                    }
                    catch { }
                    File.Delete(path);
                    log("已删除: " + path);
                    return true;
                }
            }
            catch (Exception ex)
            {
                log("删除跳过 " + path + ": " + ex.Message);
            }
            return false;
        }

        private static void TryDeleteDir(string path, Action<string> log)
        {
            try
            {
                if (Directory.Exists(path))
                {
                    Directory.Delete(path, true);
                    log("已移除目录: " + path);
                }
            }
            catch (Exception ex)
            {
                log("清理目录跳过 " + path + ": " + ex.Message);
            }
        }

        private sealed class UninstallForm : Form
        {
            private readonly string _installDir;
            private readonly CheckBox _chkPurge;
            private readonly TextBox _logBox;
            private readonly Button _btnUninstall;
            private readonly Button _btnCancel;
            private bool _finished;
            private bool _selfDeleteScheduled;

            private static string FormatDataSizeLabel()
            {
                string dataDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".cctr_export");
                if (!Directory.Exists(dataDir))
                {
                    return "同时清理缓存、离线 AI 模型与配置目录（当前未占用额外空间）";
                }
                long bytes = 0;
                try
                {
                    foreach (string f in Directory.EnumerateFiles(dataDir, "*", SearchOption.AllDirectories))
                    {
                        try { bytes += new FileInfo(f).Length; } catch { }
                    }
                }
                catch { }
                string sizeStr = bytes >= 1024L * 1024 * 1024
                    ? string.Format("{0:F1} GB", bytes / (1024.0 * 1024.0 * 1024.0))
                    : string.Format("{0:F1} MB", bytes / (1024.0 * 1024.0));
                return string.Format("同时清理缓存、本地 AI 模型与题库快照（当前占用 {0}）", sizeStr);
            }

            public UninstallForm(string installDir)
            {
                _installDir = installDir;
                Text = "卸载 - 知卷 · AI 备考工坊";
                try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
                AutoScaleMode = AutoScaleMode.Dpi;
                Size = new Size(540, 365);
                StartPosition = FormStartPosition.CenterScreen;
                FormBorderStyle = FormBorderStyle.FixedDialog;
                MaximizeBox = false;
                BackColor = Color.FromArgb(250, 249, 246);
                Font = new Font("Microsoft YaHei UI", 9.5f);

                var lblTitle = new Label
                {
                    Text = "确认卸载「知卷 · AI 备考工坊」",
                    Font = new Font("Microsoft YaHei UI", 13f, FontStyle.Bold),
                    ForeColor = Color.FromArgb(20, 20, 19),
                    Location = new Point(22, 18),
                    AutoSize = true,
                };
                var lblPath = new Label
                {
                    Text = "安装路径：" + installDir,
                    ForeColor = Color.FromArgb(90, 90, 86),
                    Location = new Point(24, 52),
                    Size = new Size(475, 36),
                };
                _chkPurge = new CheckBox
                {
                    Text = FormatDataSizeLabel(),
                    Location = new Point(24, 92),
                    Size = new Size(480, 24),
                    ForeColor = Color.FromArgb(60, 60, 56),
                };
                string docsDir = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
                string exportHint = string.IsNullOrWhiteSpace(docsDir) ? "用户文档\\CCTRExport" : Path.Combine(docsDir, "CCTRExport");
                _logBox = new TextBox
                {
                    Location = new Point(24, 126),
                    Size = new Size(476, 128),
                    Multiline = true,
                    ReadOnly = true,
                    ScrollBars = ScrollBars.Vertical,
                    BackColor = Color.White,
                    Text = "点击下方「确认卸载」将按安装清单清理程序文件与快捷方式（您导出的 PDF/Word/Excel 保留在 " + exportHint + "，绝不会删除个人文件）。",
                };
                _btnUninstall = new Button
                {
                    Text = "确认卸载",
                    Location = new Point(302, 268),
                    Size = new Size(98, 34),
                    BackColor = Color.FromArgb(185, 28, 28),
                    ForeColor = Color.White,
                    FlatStyle = FlatStyle.Flat,
                };
                _btnUninstall.FlatAppearance.BorderSize = 0;
                _btnCancel = new Button
                {
                    Text = "取消",
                    Location = new Point(410, 268),
                    Size = new Size(90, 34),
                    BackColor = Color.FromArgb(236, 234, 229),
                    FlatStyle = FlatStyle.Flat,
                };

                _btnCancel.Click += (s, e) => Close();
                _btnUninstall.Click += OnUninstallClick;

                Controls.AddRange(new Control[] { lblTitle, lblPath, _chkPurge, _logBox, _btnUninstall, _btnCancel });
            }

            private async void OnUninstallClick(object sender, EventArgs e)
            {
                if (_finished)
                {
                    if (!_selfDeleteScheduled)
                    {
                        _selfDeleteScheduled = true;
                        ScheduleSelfDelete(_installDir);
                    }
                    Close();
                    return;
                }
                bool purge = _chkPurge.Checked;
                if (purge)
                {
                    var warn = MessageBox.Show(
                        "勾选彻底清理将一并删除您已下载的离线 AI 模型（数 GB）、本地浏览器内核与登录缓存。\n（您导出的成品文档不受影响）确定要清理吗？",
                        "确认清理本地数据",
                        MessageBoxButtons.YesNo,
                        MessageBoxIcon.Warning
                    );
                    if (warn != DialogResult.Yes)
                    {
                        return;
                    }
                }
                _btnUninstall.Enabled = false;
                _btnCancel.Enabled = false;
                _chkPurge.Enabled = false;
                _logBox.Clear();
                await Task.Run(() =>
                {
                    PerformUninstall(_installDir, purge, line =>
                    {
                        if (!IsDisposed && IsHandleCreated)
                        {
                            BeginInvoke((Action)(() => _logBox.AppendText(line + Environment.NewLine)));
                        }
                    });
                });
                _finished = true;
                _btnUninstall.Text = "完成";
                _btnUninstall.BackColor = Color.FromArgb(20, 20, 19);
                _btnUninstall.Enabled = true;
                _logBox.AppendText(Environment.NewLine + "已成功卸载！点击「完成」即可自动清理卸载程序。" + Environment.NewLine);
            }

            protected override void OnFormClosed(FormClosedEventArgs e)
            {
                if (_finished && !_selfDeleteScheduled)
                {
                    _selfDeleteScheduled = true;
                    ScheduleSelfDelete(_installDir);
                }
                base.OnFormClosed(e);
            }
        }
    }
}
