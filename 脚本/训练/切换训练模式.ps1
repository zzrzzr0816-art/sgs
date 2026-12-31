# 切换训练模式：先停旧的，再按参数启动新的
param([int]$Workers=2,[int]$Games=30,[switch]$LowPriority)
$out='D:\sgs\输出报告\自博弈'
Set-Content -Path (Join-Path $out '停止自博弈.flag') -Value 'stop' -Encoding UTF8
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'GameWorld训练' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -match '开机训练\.ps1' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 2
Remove-Item (Join-Path $out '停止自博弈.flag') -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path $out '自博弈训练.lock') -Force -ErrorAction SilentlyContinue
$args = @('-NoProfile','-ExecutionPolicy','Bypass','-WindowStyle','Hidden','-File','D:\sgs\脚本\训练\自博弈开机训练.ps1','-Workers',"$Workers",'-Games',"$Games")
if ($LowPriority) { $args += '-LowPriority' }
Start-Process -FilePath 'powershell.exe' -ArgumentList $args -WindowStyle Hidden
Write-Host "已切换：Workers=$Workers Games=$Games LowPriority=$LowPriority"
