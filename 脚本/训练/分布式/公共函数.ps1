# 自博弈多机训练 · 公共函数（Windows PowerShell 5.1 兼容）
# 数据版本 = 世界模型/决策引擎/规则资产/卡牌数据/武将建模 + 自博弈生成脚本的内容哈希。
# 两个节点版本不一致时禁止混用数据，避免训练分布被悄悄改掉。

function Get-SgsRootFromScript {
    param([string]$ScriptDir)
    $root = $ScriptDir
    for ($i = 0; $i -lt 3; $i++) { $root = Split-Path -Parent $root }
    return $root
}

function Get-SgsDataVersion {
    param([string]$Root)

    $dirs = @('世界模型', '决策引擎', '规则资产', '卡牌数据', '武将建模')
    $singleFiles = @('自博弈\GameWorld训练.py', '自博弈\评分.py', '自博弈\标将_id映射.json')

    $paths = New-Object 'System.Collections.Generic.Dictionary[string,string]' ([StringComparer]::Ordinal)
    foreach ($dir in $dirs) {
        $base = Join-Path $Root $dir
        if (-not (Test-Path -LiteralPath $base)) { continue }
        $files = Get-ChildItem -LiteralPath $base -Recurse -File -Force -ErrorAction SilentlyContinue
        foreach ($file in $files) {
            if ($file.FullName -match '\\__pycache__\\') { continue }
            if ($file.Extension -notin @('.py', '.json', '.npz', '.txt')) { continue }
            $rel = $file.FullName.Substring($Root.Length).TrimStart('\')
            $paths[$rel] = $file.FullName
        }
    }
    foreach ($rel in $singleFiles) {
        $full = Join-Path $Root $rel
        if (Test-Path -LiteralPath $full) { $paths[$rel] = $full }
    }

    $keys = New-Object 'System.Collections.Generic.List[string]'
    foreach ($key in $paths.Keys) { $keys.Add($key) }
    $keys.Sort([StringComparer]::Ordinal)

    $builder = New-Object System.Text.StringBuilder
    foreach ($rel in $keys) {
        $full = $paths[$rel]
        $length = (Get-Item -LiteralPath $full).Length
        $hash = (Get-FileHash -LiteralPath $full -Algorithm SHA256).Hash
        [void]$builder.Append($rel.Replace('\', '/')).Append('|').Append($length).Append('|').Append($hash).Append("`n")
    }
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $digest = $sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($builder.ToString()))
    } finally {
        $sha.Dispose()
    }
    $version = -join ($digest | ForEach-Object { $_.ToString('x2') })
    return [pscustomobject]@{ version = $version; files = $keys.Count }
}

function Resolve-SgsPython {
    param([string]$Spec = 'python')

    $candidates = New-Object 'System.Collections.Generic.List[object]'
    if ($Spec) {
        if (Test-Path -LiteralPath $Spec) {
            $candidates.Add([pscustomobject]@{ Exe = (Resolve-Path -LiteralPath $Spec).Path; Prefix = @() })
        } else {
            $candidates.Add([pscustomobject]@{ Exe = $Spec; Prefix = @() })
        }
    }
    $candidates.Add([pscustomobject]@{ Exe = 'python'; Prefix = @() })
    $candidates.Add([pscustomobject]@{ Exe = 'py'; Prefix = @('-3') })

    foreach ($candidate in $candidates) {
        try {
            $probe = & $candidate.Exe @($candidate.Prefix + @('-c', "import sys;print('%d.%d' % sys.version_info[:2])")) 2>$null
            if ($LASTEXITCODE -eq 0 -and $probe) {
                return [pscustomobject]@{
                    Exe = $candidate.Exe
                    Prefix = $candidate.Prefix
                    Version = [string]($probe | Select-Object -Last 1)
                }
            }
        } catch {
        }
    }
    throw '找不到可用的 Python。请安装 Python 3.10 以上（https://www.python.org/downloads/），安装时勾选 Add python.exe to PATH；或用 -Python 指定 python.exe 的完整路径。'
}

function Copy-SgsFileAtomic {
    param(
        [string]$Source,
        [string]$Destination,
        [int]$Retries = 3
    )
    $dir = Split-Path -Parent $Destination
    if (-not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }
    $part = $Destination + '.part'
    for ($attempt = 1; $attempt -le $Retries; $attempt++) {
        try {
            Copy-Item -LiteralPath $Source -Destination $part -Force
            Move-Item -LiteralPath $part -Destination $Destination -Force
            return $true
        } catch {
            Start-Sleep -Milliseconds (300 * $attempt)
        }
    }
    Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
    throw "复制失败：$Source -> $Destination"
}

function Move-SgsFileSafe {
    param([string]$Source, [string]$Destination)
    $dir = Split-Path -Parent $Destination
    if (-not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }
    if (Test-Path -LiteralPath $Destination) {
        $Destination = $Destination -replace '(\.jsonl)$', ('_dup' + (Get-Date -Format 'HHmmss') + '$1')
    }
    Move-Item -LiteralPath $Source -Destination $Destination -Force
    return $Destination
}

function Write-SgsJson {
    param([string]$Path, $Data)
    $json = $Data | ConvertTo-Json -Depth 10
    $dir = Split-Path -Parent $Path
    if (-not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
    }
    [System.IO.File]::WriteAllText($Path, $json, (New-Object System.Text.UTF8Encoding($false)))
}

function Get-SgsSeedFromName {
    param([string]$Name)
    if ($Name -match '_(\d+)\.jsonl$') { return [long]$Matches[1] }
    return $null
}

function Get-SgsNodeFromName {
    param([string]$Name)
    if ($Name -match '_n(\d+)_') { return [int]$Matches[1] }
    return 0
}

function Get-SgsSummaryOf {
    param([string]$JsonlPath)
    return [System.IO.Path]::ChangeExtension($JsonlPath, '.summary.json')
}

function Get-SgsMetaOf {
    param([string]$JsonlPath)
    return [System.IO.Path]::ChangeExtension($JsonlPath, '.meta.json')
}
