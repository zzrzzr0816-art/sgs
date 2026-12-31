# 自博弈多机训练 · 节点执行器（在笔记本 / 第二台机器上运行）
#
# 原理：每局自博弈只依赖“seed + 本地规则数据”，局与局之间没有任何共享状态，
# 所以多台机器可以各跑一段互不重叠的 seed 段，最后把 JSONL 合并即可。
# 笔记本只负责生成数据，不训练网络，不需要 torch/numpy。
#
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\训练节点.ps1 -NodeId 1
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\训练节点.ps1 -NodeId 1 -Workers 6 -Games 30
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\训练节点.ps1 -NodeId 1 -SyncTo \\192.168.1.10\sgs_share
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\训练节点.ps1 -NodeId 1 -Games 2 -Once   # 冒烟测试
#
# 停止：双击 停止节点训练.cmd，或在 输出报告\自博弈 下新建 停止自博弈.flag。
param(
    [int]$NodeId = 0,
    [int]$Workers = 0,
    [int]$Games = 30,
    [double]$Explore = 0.15,
    [string]$Pool = '标',
    [string]$Python = 'python',
    [string]$SyncTo = '',
    [switch]$LowPriority,
    [switch]$Once,
    [int]$MaxBatches = 0,
    [int]$KeepFiles = 800,
    [switch]$SkipVersionCheck
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '公共函数.ps1')

$root = Get-SgsRootFromScript -ScriptDir $PSScriptRoot
$trainer = Join-Path $root '自博弈\GameWorld训练.py'
if (-not (Test-Path -LiteralPath $trainer)) {
    throw "找不到训练器：$trainer`n请确认脚本位于节点包的 脚本\训练\分布式 目录内。"
}

# ---- 节点号：必须与其他机器不同，seed 段按节点号隔离 ----
if ($NodeId -le 0) {
    $name = (($env:COMPUTERNAME + '|' + $env:USERNAME)).ToLowerInvariant()
    $h = 0
    foreach ($ch in $name.ToCharArray()) { $h = ($h * 131 + [int]$ch) % 89 }
    $NodeId = 10 + $h
    Write-Host ("未指定 -NodeId，按机器名自动取节点号 {0}；如果和其他机器撞号，请手动 -NodeId。" -f $NodeId)
}
if ($NodeId -lt 1 -or $NodeId -gt 99) {
    throw 'NodeId 必须是 1~99，且每台机器唯一。'
}
if ($Workers -le 0) {
    $Workers = [Math]::Max(2, ([Environment]::ProcessorCount - 2))
}

$pythonInfo = Resolve-SgsPython -Spec $Python
$dataVersion = Get-SgsDataVersion -Root $root

# ---- 版本闸门：节点包与主机规则不一致时，默认拒绝跑 ----
$stampPath = Join-Path $root '数据版本.json'
if (Test-Path -LiteralPath $stampPath) {
    $stamp = Get-Content -LiteralPath $stampPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($stamp.version -ne $dataVersion.version) {
        $msg = ("本机规则/资源与节点包不一致：包内 {0}，当前 {1}。" -f $stamp.version.Substring(0, 12), $dataVersion.version.Substring(0, 12))
        if ($SkipVersionCheck) {
            Write-Warning ($msg + ' 已按 -SkipVersionCheck 继续；这批数据可能无法与其他节点混用。')
        } else {
            throw ($msg + ' 请向主机要最新的节点包重新解压；确认要跑就加 -SkipVersionCheck。')
        }
    }
    if ($stamp.python -and $stamp.python -ne $pythonInfo.Version) {
        Write-Warning ("Python 版本与节点包不同：包内 {0}，本机 {1}。规则合法性与数据格式不受影响，但同一 seed 的对局可能不同。" -f $stamp.python, $pythonInfo.Version)
    }
} else {
    Write-Warning '未找到 数据版本.json：这不是标准节点包，版本一致性无法校验。'
}

$outDir = Join-Path $root '输出报告\自博弈'
$logDir = Join-Path $outDir '节点日志'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$stopFlag = Join-Path $outDir '停止自博弈.flag'
$statePath = Join-Path $outDir '节点状态.json'
$logFile = Join-Path $logDir ("节点{0}_{1}.log" -f $NodeId, (Get-Date -Format 'yyyyMMdd_HHmmss'))

function Write-Log {
    param([string]$Message)
    $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $Message
    Write-Host $line
    Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
}

if (Test-Path -LiteralPath $stopFlag) {
    Remove-Item -LiteralPath $stopFlag -Force -ErrorAction SilentlyContinue
    Write-Log '已清理上次遗留的 停止自博弈.flag（如果刚才是有意停止，请忽略本行并关闭窗口）。'
}

$totalGames = 0
$batch = 0
Write-Log ("节点 {0} 启动 | root={1} | workers={2} | games/批={3} | pool={4} | python={5} | 数据版本={6}" -f `
        $NodeId, $root, $Workers, $Games, $Pool, $pythonInfo.Version, $dataVersion.version.Substring(0, 12))
if ($SyncTo) { Write-Log ("同步目录：{0}\节点{1}" -f $SyncTo, $NodeId) }
Write-Log ("本机 seed 段：{0:N0} ~ {1:N0}（每批右移，与其他节点不重叠）" -f ($NodeId * 1000000000), (($NodeId + 1) * 1000000000))

try {
    while ($true) {
        if (Test-Path -LiteralPath $stopFlag) {
            Write-Log '检测到 停止自博弈.flag，退出。'
            break
        }
        $batch++
        $stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
        $baseSeed = [long][DateTimeOffset]::UtcNow.ToUnixTimeSeconds() + ([long]$NodeId * 1000000000)
        $startedAt = Get-Date
        $workersNow = @()
        for ($i = 0; $i -lt $Workers; $i++) {
            $seed = $baseSeed + ([long]$i * 100000)
            $baseName = "auto_{0}_标将_n{1}_{2}_{3}" -f $stamp, $NodeId, $i, $seed
            $outFile = Join-Path $outDir ($baseName + '.jsonl')
            $stdout = Join-Path $logDir ($baseName + '.out.log')
            $stderr = Join-Path $logDir ($baseName + '.err.log')
            $arguments = @(
                '-X', 'utf8', ('"{0}"' -f $trainer),
                '--games', "$Games",
                '--seed0', "$seed",
                '--pool', $Pool,
                '--explore', "$Explore",
                '--decisions',
                '--out', ('"{0}"' -f $outFile)
            )
            $process = Start-Process -FilePath $pythonInfo.Exe `
                -ArgumentList (@($pythonInfo.Prefix) + $arguments) `
                -WorkingDirectory $root -WindowStyle Hidden `
                -RedirectStandardOutput $stdout `
                -RedirectStandardError $stderr -PassThru
            if ($LowPriority) {
                try { $process.PriorityClass = 'BelowNormal' } catch { }
            }
            $workersNow += [pscustomobject]@{
                Index = $i; Process = $process; Seed = $seed; Out = $outFile; Base = $baseName
            }
            Write-Log ("批次 {0} worker{1} seed={2} pid={3}" -f $batch, $i, $seed, $process.Id)
        }

        foreach ($worker in $workersNow) { $worker.Process.WaitForExit() }

        $finished = @()
        $failed = 0
        $batchGames = 0
        foreach ($worker in $workersNow) {
            $worker.Process.Refresh()
            # PowerShell 5.1 在重定向输出时 Start-Process 的 ExitCode 可能为空，
            # 所以用“summary 是否生成”作为批次成功的主判据（训练器正常结束才写 summary）。
            $code = $worker.Process.ExitCode
            $summaryPath = Get-SgsSummaryOf -JsonlPath $worker.Out
            $metaPath = Get-SgsMetaOf -JsonlPath $worker.Out
            $summaryGames = 0
            $summaryExists = Test-Path -LiteralPath $summaryPath
            if (-not $summaryExists) { $failed++ }
            if ($summaryExists) {
                try {
                    $summary = Get-Content -LiteralPath $summaryPath -Raw -Encoding UTF8 | ConvertFrom-Json
                    $summaryGames = [int]$summary.games
                } catch { }
            }
            $batchGames += $summaryGames
            $meta = [ordered]@{
                node = $NodeId
                computer = $env:COMPUTERNAME
                batch = $batch
                worker = $worker.Index
                seed0 = $worker.Seed
                games = $Games
                pool = $Pool
                explore = $Explore
                data_version = $dataVersion.version
                python = $pythonInfo.Version
                started = $startedAt.ToString('s')
                finished = (Get-Date -Format 's')
                exit_code = $code
                summary_exists = $summaryExists
                summary_games = $summaryGames
                file = (Split-Path -Leaf $worker.Out)
            }
            Write-SgsJson -Path $metaPath -Data $meta
            $finished += [pscustomobject]@{
                Out = $worker.Out; Summary = $summaryPath; Meta = $metaPath; ExitCode = $code; Games = $summaryGames; SummaryExists = $summaryExists
            }
        }
        $totalGames += $batchGames
        $elapsed = ((Get-Date) - $startedAt).TotalSeconds
        Write-Log ("批次 {0} 完成：{1} 局，失败 {2}/{3}，耗时 {4:N0}s" -f $batch, $batchGames, $failed, $Workers, $elapsed)

        # ---- 同步：只推“summary 已生成”的完成文件，避免把写了一半的 JSONL 传到主机 ----
        if ($SyncTo) {
            try {
                $destDir = Join-Path $SyncTo ("节点{0}" -f $NodeId)
                if (-not (Test-Path -LiteralPath $destDir)) {
                    New-Item -ItemType Directory -Force -Path $destDir | Out-Null
                }
                $copied = 0
                foreach ($item in $finished) {
                    if (-not (Test-Path -LiteralPath $item.Summary)) { continue }
                    Copy-SgsFileAtomic -Source $item.Out -Destination (Join-Path $destDir (Split-Path -Leaf $item.Out))
                    Copy-SgsFileAtomic -Source $item.Summary -Destination (Join-Path $destDir (Split-Path -Leaf $item.Summary))
                    if (Test-Path -LiteralPath $item.Meta) {
                        Copy-SgsFileAtomic -Source $item.Meta -Destination (Join-Path $destDir (Split-Path -Leaf $item.Meta))
                    }
                    $copied++
                }
                Write-SgsJson -Path (Join-Path $destDir '节点清单.json') -Data ([ordered]@{
                    node = $NodeId
                    computer = $env:COMPUTERNAME
                    data_version = $dataVersion.version
                    python = $pythonInfo.Version
                    workers = $Workers
                    games_per_batch = $Games
                    pool = $Pool
                    updated = (Get-Date -Format 's')
                    note = '文件名格式 auto_<时间>_标将_n<节点>_<worker>_<seed>.jsonl'
                })
                Write-Log ("已同步 {0} 个完成文件 -> {1}" -f $copied, $destDir)
            } catch {
                Write-Log ("同步失败：{0}；文件保留在本地，下一批继续尝试。" -f $_.Exception.Message)
            }
        }

        Write-SgsJson -Path $statePath -Data ([ordered]@{
            node = $NodeId
            computer = $env:COMPUTERNAME
            data_version = $dataVersion.version
            python = $pythonInfo.Version
            workers = $Workers
            batches = $batch
            total_games = $totalGames
            last_batch_seconds = [Math]::Round($elapsed, 1)
            updated = (Get-Date -Format 's')
        })

        # ---- 本地滚动清理：只删已同步过的旧文件，保留最近 KeepFiles 个 ----
        $files = Get-ChildItem -LiteralPath $outDir -Filter 'auto_*.jsonl' -File | Sort-Object LastWriteTime -Descending
        if ($files.Count -gt $KeepFiles) {
            $removed = 0
            foreach ($file in ($files | Select-Object -Skip $KeepFiles)) {
                Remove-Item -LiteralPath $file.FullName -Force -ErrorAction SilentlyContinue
                Remove-Item -LiteralPath (Get-SgsSummaryOf -JsonlPath $file.FullName) -Force -ErrorAction SilentlyContinue
                Remove-Item -LiteralPath (Get-SgsMetaOf -JsonlPath $file.FullName) -Force -ErrorAction SilentlyContinue
                $removed++
            }
            if ($removed -gt 0) { Write-Log ("本地清理 {0} 个旧批次文件（保留最近 {1} 个）" -f $removed, $KeepFiles) }
        }

        if ($Once) { Write-Log '-Once：本批结束退出。'; break }
        if ($MaxBatches -gt 0 -and $batch -ge $MaxBatches) { Write-Log ("达到 -MaxBatches {0}，退出。" -f $MaxBatches); break }
        if ($failed -eq $Workers) {
            Write-Log '本批全部 worker 失败，等 5 分钟后重试。'
            Start-Sleep -Seconds 300
        }
    }
} finally {
    Remove-Item -LiteralPath $stopFlag -Force -ErrorAction SilentlyContinue
    Write-Log ("节点 {0} 停止：共 {1} 批 / {2} 局。" -f $NodeId, $batch, $totalGames)
}
