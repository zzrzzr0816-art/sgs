# 实机测试并自动恢复训练：暂停训练 -> 实机跑 N 分钟 -> 恢复满速训练
param([double]$Minutes = 8)
$ErrorActionPreference = 'Continue'
$root = 'D:\sgs'
$out = Join-Path $root '输出报告\自博弈'
$log = Join-Path $root '输出报告\实机测试_自动恢复.log'
New-Item -ItemType Directory -Force -Path (Split-Path $log) | Out-Null

function Write-Log($text) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $text
    Write-Host $line
    Add-Content -Path $log -Value $line -Encoding UTF8
}

Write-Log "=== 实机测试开始（$Minutes 分钟）==="
# 1) 暂停自博弈训练
Set-Content -Path (Join-Path $out '停止自博弈.flag') -Value 'stop' -Encoding UTF8
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match 'GameWorld训练' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
    Where-Object { $_.CommandLine -match '开机训练\.ps1' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 3
Remove-Item (Join-Path $out '自博弈训练.lock') -Force -ErrorAction SilentlyContinue
Write-Log '训练已暂停'

# 2) 实机测试
& C:\Python314\python.exe -X utf8 (Join-Path $root '脚本\训练\午夜实机测试.py') --minutes $Minutes
Write-Log '实机测试结束'

# 3) 恢复满速训练
Remove-Item (Join-Path $out '停止自博弈.flag') -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path $out '自博弈训练.lock') -Force -ErrorAction SilentlyContinue
$args = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden',
          '-File', (Join-Path $root '脚本\训练\自博弈开机训练.ps1'),
          '-Workers', '6', '-Games', '30')
Start-Process -FilePath 'powershell.exe' -ArgumentList $args -WindowStyle Hidden
Write-Log '训练已恢复（6 worker）'
