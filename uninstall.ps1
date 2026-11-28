#Requires -Version 5.1
<#
  super-qoder 卸载脚本
  注销计划任务、删除开始菜单与开机自启快捷方式、退出托盘。
  默认保留脚本与数据；加 -All 额外清理数据目录。
#>
[CmdletBinding()]
param([switch]$All)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$taskName = "super-qoder 每日领取"

function Ok($msg) { Write-Host "  ✓ $msg" -ForegroundColor Green }
function Info($msg) { Write-Host "  $msg" -ForegroundColor Gray }
function Fail($msg) { Write-Host "  ✗ $msg" -ForegroundColor Red }

Write-Host "`nsuper-qoder 卸载`n" -ForegroundColor Cyan

# ------------------------------------------------------------ 退出托盘
$dataDir = if ($env:SUPER_QODER_HOME) { $env:SUPER_QODER_HOME } else { Join-Path $env:LOCALAPPDATA "super-qoder" }
$panelFile = Join-Path $dataDir "panel.json"
if (Test-Path $panelFile) {
  try {
    $p = Get-Content $panelFile -Raw | ConvertFrom-Json
    $headers = @{ "X-SQ-Token" = $p.token }
    Invoke-RestMethod -Uri "http://127.0.0.1:$($p.port)/api/quit" -Method Post `
      -Headers $headers -ContentType "application/json" -Body "{}" -TimeoutSec 3 | Out-Null
    Ok "已通知正在运行的面板 / 托盘退出"
    Start-Sleep -Milliseconds 600
  } catch {
    Info "没有正在运行的托盘（或已退出）"
  }
}

# ------------------------------------------------------------ 计划任务
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($task) {
  try {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Ok "已注销计划任务「$taskName」"
  } catch {
    Fail "注销失败：$($_.Exception.Message)"
    Info "手动执行：Unregister-ScheduledTask -TaskName `"$taskName`" -Confirm:`$false"
  }
} else {
  Info "计划任务不存在，跳过"
}

# ------------------------------------------------------------ 快捷方式
$links = @(
  (Join-Path ([Environment]::GetFolderPath("Programs")) "super-qoder.lnk"),
  (Join-Path ([Environment]::GetFolderPath("Startup")) "super-qoder.lnk")
)
foreach ($link in $links) {
  if (Test-Path $link) {
    try {
      Remove-Item $link -Force
      Ok "已删除 $link"
    } catch {
      Fail "删除失败：$link（$($_.Exception.Message)）"
    }
  }
}

# ---------------------------------------------------------------- 数据
if ($All) {
  if (Test-Path $dataDir) {
    try {
      Remove-Item $dataDir -Recurse -Force
      Ok "已删除数据目录 $dataDir"
    } catch {
      Fail "删除数据目录失败：$($_.Exception.Message)"
    }
  }
} else {
  Info "保留数据目录：$dataDir（含设置与领取记录，加 -All 可一并删除）"
}

Write-Host "`n 完成。脚本文件仍在：$root`n" -ForegroundColor Green
