#Requires -Version 5.1
<#
  super-qoder 安装脚本
  1) 注册每日自动领取任务
  2) 创建开始菜单快捷方式（托盘面板）
  3) 创建开机自启项（托盘常驻）
  用法：powershell -ExecutionPolicy Bypass -File .\install.ps1 [-DryRun] [-NoAutostart]
  退出码：0 全部成功；1 有项目失败（其余项仍会继续安装）
#>
[CmdletBinding()]
param(
  [string]$Python = "",
  [switch]$DryRun,
  [switch]$NoAutostart
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$entry = Join-Path $root "super_qoder.py"
$taskName = "super-qoder 每日领取"
$times = @("10:05", "10:35", "13:05", "17:05", "21:05", "23:55")
$failures = 0

function Info($msg) { Write-Host "  $msg" -ForegroundColor Gray }
function Ok($msg) { Write-Host "  ✓ $msg" -ForegroundColor Green }
function Fail($msg) { Write-Host "  ✗ $msg" -ForegroundColor Red }

if (-not (Test-Path $entry)) {
  Fail "找不到 $entry，请在 super-qoder 目录里运行本脚本"
  exit 1
}

Write-Host "`nsuper-qoder 安装$(if ($DryRun) { '（演练，不改系统）' })`n" -ForegroundColor Cyan
Info "目录：$root"

# ---------------------------------------------------------------- Python
if (-not $Python) {
  $cmd = Get-Command python.exe -ErrorAction SilentlyContinue
  if ($cmd) { $Python = $cmd.Source }
}
if (-not $Python -or -not (Test-Path $Python)) {
  Fail "没找到 python.exe，请先安装 Python 3.8+ 或用 -Python 指定路径"
  exit 1
}
$pythonw = Join-Path (Split-Path $Python) "pythonw.exe"
if (-not (Test-Path $pythonw)) { $pythonw = $Python }
Ok "Python：$Python"

# 自检：登录态能不能读
& $Python $entry status 2>&1 | ForEach-Object { Info $_ }

$iconPath = Join-Path $root "super-qoder.ico"
if (-not (Test-Path $iconPath)) {
  Push-Location $root
  try { & $Python -m skq.icons . | Out-Null } catch { }
  Pop-Location
}
$icon = if (Test-Path $iconPath) { $iconPath } else { "$env:SystemRoot\System32\shell32.dll,13" }

$startMenu = Join-Path ([Environment]::GetFolderPath("Programs")) "super-qoder.lnk"
$desktopLink = Join-Path ([Environment]::GetFolderPath("Desktop")) "super-qoder.lnk"
$startup = Join-Path ([Environment]::GetFolderPath("Startup")) "super-qoder.lnk"

if ($DryRun) {
  Info "[dry-run] 将注册计划任务「$taskName」：$pythonw `"$entry`" claim --quiet"
  Info "[dry-run] 触发时间：$($times -join ' / ')"
  Info "[dry-run] 将创建快捷方式：$startMenu（tray --open）"
  if (-not $NoAutostart) {
    Info "[dry-run] 将创建开机自启：$startup（tray）"
  }
  Write-Host "`n 演练结束，没有改动系统。去掉 -DryRun 才会真正安装。`n" -ForegroundColor Green
  exit 0
}

# ------------------------------------------------------------ 计划任务
try {
  $triggers = @()
  foreach ($t in $times) { $triggers += New-ScheduledTaskTrigger -Daily -At $t }

  $action = New-ScheduledTaskAction -Execute $pythonw `
    -Argument "`"$entry`" claim --quiet" `
    -WorkingDirectory $root

  $settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 5) `
    -MultipleInstances IgnoreNew

  Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $triggers `
    -Settings $settings `
    -Description "super-qoder：自动领取 Qoder CN / Qoder 每日 Credits" `
    -Force | Out-Null

  $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
  if (-not $task) { throw "任务注册后读不到" }
  Ok "计划任务「$taskName」已注册（$($times -join ' / ')）"
} catch {
  Fail "注册计划任务失败：$($_.Exception.Message)"
  Info "多为权限问题：用登录 Qoder 的同一个 Windows 账户，以管理员身份重跑本脚本"
  Info "自动领取会缺失，但面板 / 托盘仍可用"
  $failures++
}

# ------------------------------------------------------------ 快捷方式
function New-Shortcut($path, $arguments, $description) {
  $shell = New-Object -ComObject WScript.Shell
  $shortcut = $shell.CreateShortcut($path)
  $shortcut.TargetPath = $pythonw
  $shortcut.Arguments = $arguments
  $shortcut.WorkingDirectory = $root
  $shortcut.IconLocation = $icon
  $shortcut.Description = $description
  $shortcut.Save()
}

try {
  New-Shortcut $startMenu "`"$entry`" tray --open" "super-qoder 托盘 / 面板"
  Ok "开始菜单快捷方式：$startMenu"
  New-Shortcut $desktopLink "`"$entry`" tray --open" "super-qoder 托盘 / 面板"
  Ok "桌面快捷方式：$desktopLink"
} catch {
  Fail "创建快捷方式失败：$($_.Exception.Message)"
  $failures++
}

if ($NoAutostart) {
  Info "已跳过开机自启（-NoAutostart）"
} else {
  try {
    New-Shortcut $startup "`"$entry`" tray" "super-qoder 开机常驻托盘"
    Ok "开机自启：$startup"
  } catch {
    Fail "创建开机自启失败：$($_.Exception.Message)"
    Info "可以稍后手动把 run_tray.cmd 的快捷方式放进启动目录"
    $failures++
  }
}

# -------------------------------------------------------------- 收尾
Write-Host ""
if ($failures -eq 0) {
  Write-Host " 安装完成" -ForegroundColor Green
} else {
  Write-Host " 安装完成，但有 $failures 项失败（见上面 ✗）" -ForegroundColor Yellow
}
$taskInfo = Get-ScheduledTaskInfo -TaskName $taskName -ErrorAction SilentlyContinue
if ($taskInfo) { Info "下次自动领取：$($taskInfo.NextRunTime)" }
Info "托盘：开始菜单里点 super-qoder（右下角会多一个图标）"
Info "自检托盘：python super_qoder.py tray --test"
Info "卸载：powershell -ExecutionPolicy Bypass -File `"$(Join-Path $root 'uninstall.ps1')`""
Write-Host ""
exit $failures
