# 等新会话出现后，打开两个实时滚动窗口：识别日志 / 模拟器日志
$records = "D:\sgs\对局记录"
$known = @(Get-ChildItem $records -Directory | ForEach-Object { $_.Name })
Write-Host "等待新的识屏会话（请打开三国杀窗口并开始对局）..."
$dir = $null
for ($i = 0; $i -lt 7200; $i++) {
    $latest = Get-ChildItem $records -Directory | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($latest -and ($known -notcontains $latest.Name)) { $dir = $latest; break }
    Start-Sleep -Seconds 1
}
if (-not $dir) { exit 1 }
Write-Host "新会话: $($dir.FullName)，打开日志窗口..."
$recog = Join-Path $dir.FullName "逐条日志_合并版.txt"
$raw = Join-Path $dir.FullName "逐条日志.txt"
$sim = Join-Path $dir.FullName "模拟引擎日志_叙事版.txt"
$cmd1 = "`$f='$raw'; while(-not (Test-Path `$f)){Start-Sleep -Seconds 1}; Write-Host '==== 识别日志（逐条）===='; Get-Content -Path `$f -Wait -Encoding UTF8"
$cmd2 = "`$f='$sim'; while(-not (Test-Path `$f)){Start-Sleep -Seconds 1}; Write-Host '==== 模拟引擎日志 ===='; Get-Content -Path `$f -Wait -Encoding UTF8"
Start-Process powershell -ArgumentList '-NoExit','-Command',$cmd1
Start-Sleep -Seconds 1
Start-Process powershell -ArgumentList '-NoExit','-Command',$cmd2

