# 停止本机自博弈节点：置停止标记，并结束本机正在跑的对局进程。
. (Join-Path $PSScriptRoot '公共函数.ps1')
$root = Get-SgsRootFromScript -ScriptDir $PSScriptRoot
$outDir = Join-Path $root '输出报告\自博弈'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
New-Item -ItemType File -Force -Path (Join-Path $outDir '停止自博弈.flag') | Out-Null

$killed = 0
Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -match 'GameWorld训练' } |
    ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        $killed++
    }

Write-Host ("已置停止标记；结束本机 worker {0} 个。" -f $killed)
Write-Host '正在跑的半局文件不会同步，下一批会重新开始。'
