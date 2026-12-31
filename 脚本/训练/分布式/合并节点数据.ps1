# 自博弈多机训练 · 数据合并器（在主机上运行）
#
# 把笔记本节点同步来的 auto_*.jsonl 收进 输出报告\自博弈\多机\节点N\：
#   - 只收“summary 已生成”的完整批次（写了一半的文件默认不收）；
#   - 校验数据版本、行数、JSON 合法性和 seed 一致性；
#   - 按 seed 去重（重复同步同一批不会重复计数）；
#   - 坏文件隔离到 输出报告\多机训练\隔离，不污染训练集。
#
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\合并节点数据.ps1 -From \\192.168.1.10\sgs_share\节点1
#   powershell ... -From E:\sgs\输出报告\自博弈 -Move        # U 盘拷完即删源文件
param(
    [Parameter(Mandatory = $true)][string]$From,
    [string]$Dest = '',
    [switch]$Move,
    [switch]$AllowVersionMismatch,
    [switch]$IncludeUnfinished,
    [switch]$SkipValidation
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '公共函数.ps1')

$root = Get-SgsRootFromScript -ScriptDir $PSScriptRoot
if (-not $Dest) { $Dest = Join-Path $root '输出报告\自博弈\多机' }
if (-not (Test-Path -LiteralPath $From)) { throw "找不到来源目录：$From" }
New-Item -ItemType Directory -Force -Path $Dest | Out-Null

$localVersion = Get-SgsDataVersion -Root $root
$quarantine = Join-Path $root '输出报告\多机训练\隔离'
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'

Write-Host ('本机数据版本：{0}' -f $localVersion.version.Substring(0, 12))
Write-Host ('来源：{0}' -f $From)
Write-Host ('目标：{0}' -f $Dest)

# 已合并过的 seed（按文件名解析，够快且不依赖额外状态文件）
$knownSeeds = @{}
if (Test-Path -LiteralPath $Dest) {
    Get-ChildItem -LiteralPath $Dest -Recurse -File -Filter 'auto_*.jsonl' -ErrorAction SilentlyContinue | ForEach-Object {
        $seed = Get-SgsSeedFromName -Name $_.Name
        if ($null -ne $seed) { $knownSeeds[$seed] = $true }
    }
}

$results = New-Object 'System.Collections.Generic.List[object]'
$files = Get-ChildItem -LiteralPath $From -Recurse -File -Filter 'auto_*.jsonl' -ErrorAction SilentlyContinue |
    Sort-Object FullName

Write-Host ('发现 {0} 个候选文件。' -f $files.Count)

foreach ($file in $files) {
    $name = $file.Name
    $seed = Get-SgsSeedFromName -Name $name
    $node = Get-SgsNodeFromName -Name $name
    $summaryPath = Get-SgsSummaryOf -JsonlPath $file.FullName
    $metaPath = Get-SgsMetaOf -JsonlPath $file.FullName
    $result = [ordered]@{
        file = $name; seed = $seed; node = $node; games = 0; status = 'skipped'; reason = ''
    }

    if ($null -eq $seed) {
        $result.reason = '文件名里没有 seed，无法去重'
        $results.Add([pscustomobject]$result); continue
    }
    if (-not $IncludeUnfinished -and -not (Test-Path -LiteralPath $summaryPath)) {
        $result.reason = '没有 summary（批次未完成）'
        $results.Add([pscustomobject]$result); continue
    }

    # ---- 版本判定：优先 meta，其次同目录/上一层目录的 节点清单.json ----
    $fileVersion = $null
    if (Test-Path -LiteralPath $metaPath) {
        try {
            $meta = Get-Content -LiteralPath $metaPath -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($meta.data_version) { $fileVersion = [string]$meta.data_version }
            if ($meta.node) { $node = [int]$meta.node; $result.node = $node }
        } catch { }
    }
    if (-not $fileVersion) {
        foreach ($dir in @($file.DirectoryName, (Split-Path -Parent $file.DirectoryName))) {
            $manifest = Join-Path $dir '节点清单.json'
            if (Test-Path -LiteralPath $manifest) {
                try {
                    $data = Get-Content -LiteralPath $manifest -Raw -Encoding UTF8 | ConvertFrom-Json
                    if ($data.data_version) { $fileVersion = [string]$data.data_version }
                } catch { }
                break
            }
        }
    }
    if (-not $AllowVersionMismatch) {
        if (-not $fileVersion) {
            $result.reason = '无法确定数据版本（缺 meta / 节点清单）'
            $results.Add([pscustomobject]$result); continue
        }
        if ($fileVersion -ne $localVersion.version) {
            $result.reason = ('数据版本不一致：{0} vs 本机 {1}' -f $fileVersion.Substring(0, 12), $localVersion.version.Substring(0, 12))
            $results.Add([pscustomobject]$result); continue
        }
    }

    if ($knownSeeds.ContainsKey($seed)) {
        $result.reason = 'seed 已合并过'
        $results.Add([pscustomobject]$result); continue
    }

    # ---- 完整性校验：行数对得上 summary，首行能解析且 seed 一致 ----
    $lineCount = 0
    $firstLine = $null
    if (-not $SkipValidation) {
        try {
            foreach ($line in [System.IO.File]::ReadLines($file.FullName)) {
                if ($line.Trim().Length -eq 0) { continue }
                $lineCount++
                if ($null -eq $firstLine) { $firstLine = $line }
            }
        } catch {
            $result.reason = '读取失败：' + $_.Exception.Message
            $results.Add([pscustomobject]$result); continue
        }
        if ($lineCount -eq 0) {
            $result.reason = '空文件'
            $results.Add([pscustomobject]$result); continue
        }
        try {
            $row = $firstLine | ConvertFrom-Json
            if ($null -eq $row.PSObject.Properties['seed']) { throw '缺少 seed 字段' }
            if ([long]$row.seed -ne $seed) { throw ('首行 seed {0} 与文件名 {1} 不一致' -f $row.seed, $seed) }
            if ($null -eq $row.PSObject.Properties['winner_team']) { throw '缺少 winner_team 字段' }
        } catch {
            $result.reason = 'JSON 校验失败：' + $_.Exception.Message
            if ($Move) {
                Move-SgsFileSafe -Source $file.FullName -Destination (Join-Path $quarantine $name) | Out-Null
            } else {
                Copy-SgsFileAtomic -Source $file.FullName -Destination (Join-Path $quarantine $name) | Out-Null
            }
            $results.Add([pscustomobject]$result); continue
        }
        if (Test-Path -LiteralPath $summaryPath) {
            try {
                $summary = Get-Content -LiteralPath $summaryPath -Raw -Encoding UTF8 | ConvertFrom-Json
                if ($null -ne $summary.games -and [int]$summary.games -ne $lineCount) {
                    $result.reason = ('行数 {0} 与 summary.games {1} 不一致（可能写到一半）' -f $lineCount, $summary.games)
                    $results.Add([pscustomobject]$result); continue
                }
            } catch { }
        }
    } else {
        $lineCount = ([System.IO.File]::ReadLines($file.FullName) | Measure-Object).Count
    }
    $result.games = $lineCount

    # ---- 复制到 节点N 子目录；同名文件内容相同视为重复同步 ----
    $nodeDir = Join-Path $Dest ("节点{0}" -f $node)
    New-Item -ItemType Directory -Force -Path $nodeDir | Out-Null
    $target = Join-Path $nodeDir $name
    $same = $false
    if (Test-Path -LiteralPath $target) {
        $same = ((Get-FileHash -LiteralPath $target).Hash -eq (Get-FileHash -LiteralPath $file.FullName).Hash)
        if (-not $same) {
            $target = Join-Path $nodeDir ($name -replace '(\.jsonl)$', ('_dup' + (Get-Date -Format 'HHmmss') + '$1'))
        }
    }
    if ($same) {
        $result.reason = '目标已有同名同内容文件'
        $results.Add([pscustomobject]$result); continue
    }

    Copy-SgsFileAtomic -Source $file.FullName -Destination $target | Out-Null
    if (Test-Path -LiteralPath $summaryPath) {
        Copy-SgsFileAtomic -Source $summaryPath -Destination (Join-Path $nodeDir (Split-Path -Leaf $summaryPath)) | Out-Null
    }
    if (Test-Path -LiteralPath $metaPath) {
        Copy-SgsFileAtomic -Source $metaPath -Destination (Join-Path $nodeDir (Split-Path -Leaf $metaPath)) | Out-Null
    }
    if ($Move) {
        Remove-Item -LiteralPath $file.FullName -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $summaryPath -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $metaPath -Force -ErrorAction SilentlyContinue
    }
    $knownSeeds[$seed] = $true
    $result.status = 'merged'
    $result.reason = ''
    $results.Add([pscustomobject]$result)
}

# ---- 汇总 ----
$merged = @($results | Where-Object { $_.status -eq 'merged' })
$skipped = @($results | Where-Object { $_.status -ne 'merged' })
$perNode = @{}
foreach ($row in $merged) {
    $key = '节点' + $row.node
    if (-not $perNode.ContainsKey($key)) { $perNode[$key] = @{ files = 0; games = 0 } }
    $perNode[$key].files += 1
    $perNode[$key].games += $row.games
}
$totalGames = ($merged | Measure-Object -Property games -Sum).Sum

$report = [ordered]@{
    merged_at = (Get-Date -Format 's')
    from = $From
    dest = $Dest
    local_version = $localVersion.version
    files_merged = $merged.Count
    games_merged = [int]$totalGames
    files_skipped = $skipped.Count
    skipped_reasons = @($skipped | Group-Object -Property reason | ForEach-Object { @{ reason = $_.Name; count = $_.Count } })
    per_node = $perNode
    rows = $results
}
$reportJson = Join-Path $root ('输出报告\多机训练\合并_{0}.json' -f $stamp)
Write-SgsJson -Path $reportJson -Data $report

$lines = @(
    '# 自博弈多机数据合并 ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'),
    '',
    ('- 来源：`{0}`' -f $From),
    ('- 目标：`{0}`' -f $Dest),
    ('- 本机数据版本：`{0}`' -f $localVersion.version.Substring(0, 12)),
    ('- 合并：**{0}** 个文件 / **{1}** 局' -f $merged.Count, [int]$totalGames),
    ('- 跳过：{0} 个' -f $skipped.Count),
    '',
    '## 按节点',
    ''
)
foreach ($key in ($perNode.Keys | Sort-Object)) {
    $lines += ('- {0}：{1} 个文件 / {2} 局' -f $key, $perNode[$key].files, $perNode[$key].games)
}
if ($skipped.Count -gt 0) {
    $lines += @('', '## 跳过明细', '')
    foreach ($row in ($skipped | Select-Object -First 50)) {
        $lines += ('- `{0}`：{1}' -f $row.file, $row.reason)
    }
    if ($skipped.Count -gt 50) { $lines += ('- ……另有 {0} 条见 JSON 报告' -f ($skipped.Count - 50)) }
}
$reportMd = Join-Path $root ('输出报告\多机训练\合并_{0}.md' -f $stamp)
[System.IO.File]::WriteAllText($reportMd, ($lines -join "`r`n") + "`r`n", (New-Object System.Text.UTF8Encoding($true)))

Write-Host ''
Write-Host ('合并完成：{0} 个文件 / {1} 局；跳过 {2} 个。' -f $merged.Count, [int]$totalGames, $skipped.Count)
foreach ($key in ($perNode.Keys | Sort-Object)) {
    Write-Host ('  {0}：{1} 个文件 / {2} 局' -f $key, $perNode[$key].files, $perNode[$key].games)
}
Write-Host ('报告：{0}' -f $reportMd)
Write-Host ('训练数据目录：{0}（训练脚本会自动读取子目录）' -f $Dest)
return 0
