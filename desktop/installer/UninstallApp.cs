using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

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
                PerformUninstall(installDir, purgeData, _ => { });
                ScheduleSelfDelete(installDir);
                return 0;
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
                    string downloads = Path.GetFullPath(Path.Combine(userProf, "Downloads")).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                    if (string.Equals(norm, downloads, StringComparison.OrdinalIgnoreCase))
                    {
                        return true;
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

        internal static void PerformUninstall(string installDir, bool purgeUserData, Action<string> log)
        {
            log("正在关闭运行中的桌面端进程...");
            KillRunningApp(installDir);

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

            string normInstallDir = Path.GetFullPath(installDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            string fullInstallRoot = normInstallDir + Path.DirectorySeparatorChar;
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

                    if (File.Exists(targetPath))
                    {
                        TryDeleteFile(targetPath, _ => { });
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
                    if (Directory.Exists(subDir) && IsDirectoryEmpty(subDir))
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

                var sb = new StringBuilder();
                sb.AppendFormat(
                    "/c ping 127.0.0.1 -n 2 >nul & del /f /q \"{0}\" >nul 2>&1 & del /f /q \"{1}\" >nul 2>&1",
                    selfExe,
                    manifestPath
                );
                // 仅在目录本身非受保护目录时尝试非递归 rmdir（目录非空时 Windows 会自动拒绝删除）
                if (!IsProtectedOrUnsafeRoot(normInstallDir))
                {
                    sb.AppendFormat(" & rmdir \"{0}\" >nul 2>&1", normInstallDir);
                }

                Process.Start(new ProcessStartInfo("cmd.exe", sb.ToString())
                {
                    CreateNoWindow = true,
                    UseShellExecute = false,
                    WindowStyle = ProcessWindowStyle.Hidden,
                    WorkingDirectory = Path.GetTempPath(),
                });
            }
            catch
            {
            }
        }

        private static void TryDeleteFile(string path, Action<string> log)
        {
            try
            {
                if (File.Exists(path))
                {
                    File.Delete(path);
                    log("已删除: " + path);
                }
            }
            catch (Exception ex)
            {
                log("删除跳过 " + path + ": " + ex.Message);
            }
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

            public UninstallForm(string installDir)
            {
                _installDir = installDir;
                Text = "卸载 - 知卷 · AI 备考工坊";
                try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
                Size = new Size(520, 350);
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
                    Size = new Size(455, 36),
                };
                _chkPurge = new CheckBox
                {
                    Text = "同时清理本地登录缓存、日志与配置目录 (%USERPROFILE%\\.cctr_export)",
                    Location = new Point(24, 92),
                    Size = new Size(460, 24),
                    ForeColor = Color.FromArgb(60, 60, 56),
                };
                _logBox = new TextBox
                {
                    Location = new Point(24, 126),
                    Size = new Size(456, 122),
                    Multiline = true,
                    ReadOnly = true,
                    ScrollBars = ScrollBars.Vertical,
                    BackColor = Color.White,
                    Text = "点击下方「确认卸载」将删除程序文件、快捷方式及系统卸载条目（默认保留已导出的 PDF/ZIP 文档）。",
                };
                _btnUninstall = new Button
                {
                    Text = "确认卸载",
                    Location = new Point(282, 262),
                    Size = new Size(98, 34),
                    BackColor = Color.FromArgb(185, 28, 28),
                    ForeColor = Color.White,
                    FlatStyle = FlatStyle.Flat,
                };
                _btnUninstall.FlatAppearance.BorderSize = 0;
                _btnCancel = new Button
                {
                    Text = "取消",
                    Location = new Point(390, 262),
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
                    ScheduleSelfDelete(_installDir);
                    Close();
                    return;
                }
                _btnUninstall.Enabled = false;
                _btnCancel.Enabled = false;
                _chkPurge.Enabled = false;
                _logBox.Clear();
                bool purge = _chkPurge.Checked;
                await Task.Run(() =>
                {
                    PerformUninstall(_installDir, purge, line =>
                    {
                        if (!IsDisposed)
                        {
                            BeginInvoke((Action)(() => _logBox.AppendText(line + Environment.NewLine)));
                        }
                    });
                });
                _finished = true;
                _btnUninstall.Text = "完成";
                _btnUninstall.BackColor = Color.FromArgb(20, 20, 19);
                _btnUninstall.Enabled = true;
                _logBox.AppendText(Environment.NewLine + "已成功卸载！点击「完成」即可自动清理残留目录。" + Environment.NewLine);
            }

            protected override void OnFormClosed(FormClosedEventArgs e)
            {
                if (_finished)
                {
                    ScheduleSelfDelete(_installDir);
                }
                base.OnFormClosed(e);
            }
        }
    }
}
