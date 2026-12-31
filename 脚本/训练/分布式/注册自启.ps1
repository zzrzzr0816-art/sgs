# 把本机节点注册到“启动”文件夹，登录后自动开始跑自博弈数据（关闭窗口不影响后台）。
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\注册自启.ps1 -NodeId 1 -SyncTo \\192.168.1.10\sgs_share
# 取消：删除启动文件夹里的 SGS自博弈节点.cmd
param(
    [int]$NodeId = 1,
    [string]$SyncTo = '',
    [switch]$LowPriority
)
$ErrorActionPreference = 'Stop'
$nodeScript = Join-Path $PSScriptRoot '训练节点.ps1'
if (-not (Test-Path -LiteralPath $nodeScript)) { throw "找不到 $nodeScript" }

$startup = [Environment]::GetFolderPath('Startup')
$target = Join-Path $startup 'SGS自博弈节点.cmd'
$command = "powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$nodeScript`" -NodeId $NodeId"
if ($SyncTo) { $command += " -SyncTo `"$SyncTo`"" }
if ($LowPriority) { $command += ' -LowPriority' }

# 自启 .cmd 用系统 ANSI 代码页（中文系统 936）保存：cmd 解析批处理时按 ANSI 解码，
# 这样脚本路径里有中文也不会乱码；窗口本身是隐藏的，不需要 chcp。
$content = "@echo off`r`n$command`r`n"
$ansi = [System.Text.Encoding]::GetEncoding([System.Globalization.CultureInfo]::CurrentCulture.TextInfo.ANSICodePage)
[System.IO.File]::WriteAllText($target, $content, $ansi)
Write-Host ("已注册开机自启：{0}" -f $target)
Write-Host ("命令：{0}" -f $command)
Write-Host '取消方法：删除该文件。'
