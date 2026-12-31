# 自博弈训练开机自启脚本（Windows 登录后运行）
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File D:\sgs\脚本\训练\自博弈开机训练.ps1
# 参数（可选，便于测试）：
#   -Workers 4 -Games 40 -Explore 0.2 -Pool 标
#   -Once   只跑一批就退出
param(
    [int]$Workers = 6,
    [int]$Games = 30,
    [double]$Explore = 0.15,
    [string]$Pool = '标',
    [switch]$LowPriority,
    [switch]$Once
)
$ErrorActionPreference = 'Continue'
$root = 'D:\sgs'
$py = 'C:\Python314\python.exe'
$trainer = Join-Path $root '自博弈\GameWorld训练.py'
$outDir = Join-Path $root '输出报告\自博弈'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

$stopFlag = Join-Path $outDir '停止自博弈.flag'
$lockFile = Join-Path $outDir '自博弈训练.lock'

if (Test-Path $stopFlag) {
    Write-Host '检测到 停止自博弈.flag，不启动。'
    exit 0
}
# 防止重复启动：锁文件里记录监控进程 PID
if (Test-Path $lockFile) {
    $old = (Get-Content $lockFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if ($old -and (Get-Process -Id ([int]$old) -ErrorAction SilentlyContinue)) {
        Write-Host "已有训练进程在运行 (PID=$old)，本次不启动。"
        exit 0
    }
}
Set-Content -Path $lockFile -Value $PID -Encoding UTF8

$launchers = @()
try {
    # 登录后稍等，避免和其他启动项抢资源
    Start-Sleep -Seconds 20
    $batch = 0
    while ($true) {
        if (Test-Path $stopFlag) { Write-Host '检测到停止标记，退出。'; break }
        $batch++
        $stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
        $baseSeed = [int]([DateTimeOffset]::UtcNow.ToUnixTimeSeconds())
        $launchers = @()
        for ($i = 0; $i -lt $Workers; $i++) {
            $seed = $baseSeed + $i * 100000
            $out = Join-Path $outDir ("auto_{0}_标将_{1}_{2}.jsonl" -f $stamp, $i, $seed)
            $log = Join-Path $outDir ("auto_{0}_{1}.log" -f $stamp, $i)
            $args = @(
                '-X', 'utf8', $trainer,
                '--games', "$Games",
                '--seed0', "$seed",
                '--pool', $Pool,
                '--explore', "$Explore",
                '--decisions',
                '--out', $out
            )
            $p = Start-Process -FilePath $py -ArgumentList $args `
                -WorkingDirectory $root -WindowStyle Hidden `
                -RedirectStandardOutput $log -RedirectStandardError ($log + '.err') -PassThru
            if ($LowPriority) {
                try { $p.PriorityClass = 'BelowNormal' } catch { }
            }
            $launchers += $p
            Write-Host ("批次 {0} 启动 worker{1} seed={2} pid={3}" -f $batch, $i, $seed, $p.Id)
        }
        foreach ($p in $launchers) {
            $p.WaitForExit()
        }
        $failed = 0
        foreach ($p in $launchers) {
            $p.Refresh()
            if ($p.HasExited -and $null -ne $p.ExitCode -and $p.ExitCode -ne 0) { $failed++ }
        }
        Write-Host ("批次 {0} 完成，失败 {1}/{2}" -f $batch, $failed, $Workers)
        # 只保留最近 600 个数据文件，避免占满磁盘
        $files = Get-ChildItem $outDir -Filter 'auto_*.jsonl' -File | Sort-Object LastWriteTime -Descending
        if ($files.Count -gt 600) {
            $files | Select-Object -Skip 600 | Remove-Item -Force -ErrorAction SilentlyContinue
        }
        if ($Once) { break }
        if ($failed -eq $Workers) { Start-Sleep -Seconds 300 }
    }
} finally {
    Remove-Item $lockFile -Force -ErrorAction SilentlyContinue
}
