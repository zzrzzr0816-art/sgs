# 自博弈多机训练 · 节点包打包器（在主机上运行）
#
# 只打包“跑一局自博弈所需”的最小文件集（约 25 MB，压缩后约 8 MB）：
#   世界模型 / 决策引擎 / 规则资产 / 卡牌数据 / 武将建模 / 自博弈 / 脚本\训练\分布式 / 说明文档
# 并写入 数据版本.json；笔记本上的 训练节点.ps1 会校验这个版本，防止规则不一致的数据混进来。
#
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\打包训练节点.ps1
#   powershell ... -OutDir D:\sgs\输出报告\多机训练 -KeepStage
param(
    [string]$Root = '',
    [string]$OutDir = '',
    [string]$Python = 'python',
    [switch]$KeepStage
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '公共函数.ps1')

if (-not $Root) { $Root = Get-SgsRootFromScript -ScriptDir $PSScriptRoot }
$Root = (Resolve-Path -LiteralPath $Root).Path
if (-not $OutDir) { $OutDir = Join-Path $Root '输出报告\多机训练' }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$stageRoot = Join-Path $OutDir ("stage_{0}" -f $stamp)
$stage = Join-Path $stageRoot 'sgs'
New-Item -ItemType Directory -Force -Path $stage | Out-Null

function Copy-Tree {
    param([string]$From, [string]$To)
    $robocopyArgs = @($From, $To, '/E', '/XD', '__pycache__', '/XF', '*.pyc', '/NFL', '/NDL', '/NJH', '/NJS', '/NP')
    & robocopy @robocopyArgs | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy 失败：$From -> $To（exit $LASTEXITCODE）" }
}

$dirs = @('世界模型', '决策引擎', '规则资产', '卡牌数据', '武将建模', '自博弈', '脚本\训练\分布式')
foreach ($dir in $dirs) {
    $from = Join-Path $Root $dir
    if (-not (Test-Path -LiteralPath $from)) { throw "缺少目录：$from" }
    Copy-Tree -From $from -To (Join-Path $stage $dir)
}
Write-Host '已复制训练所需目录。'

# 只保留生成数据真正需要的脚本，避免把训练/对抗脚本的依赖带进包里
$keep = @('GameWorld训练.py', '评分.py', '标将_id映射.json')
Get-ChildItem -LiteralPath (Join-Path $stage '自博弈') -File | Where-Object {
    $_.Name -notin $keep
} | Remove-Item -Force -ErrorAction SilentlyContinue

# 说明文档
$doc = Join-Path $Root '文档资料\自博弈多机训练.md'
if (Test-Path -LiteralPath $doc) {
    Copy-Item -LiteralPath $doc -Destination (Join-Path $stage '自博弈多机训练.md') -Force
}

$pythonInfo = Resolve-SgsPython -Spec $Python
$version = Get-SgsDataVersion -Root $Root
$manifest = [ordered]@{
    version = $version.version
    files = $version.files
    python = $pythonInfo.Version
    created = (Get-Date -Format 's')
    source = $Root
    dirs = $dirs
    note = '数据版本 = 上述目录内容哈希；两台机器版本不一致时不要混用数据。'
}
Write-SgsJson -Path (Join-Path $stage '数据版本.json') -Data $manifest

$stageFiles = Get-ChildItem -LiteralPath $stage -Recurse -File
$stageSize = ($stageFiles | Measure-Object Length -Sum).Sum
$count = $stageFiles.Count

$short = $version.version.Substring(0, 12)
$zip = Join-Path $OutDir ("训练节点包_{0}_{1}.zip" -f $stamp, $short)
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }

# 用 Python 的 zipfile 打包：会给非 ASCII 文件名写 UTF-8 标志位，
# Windows 资源管理器 / 7-Zip / tar 解压都不会出现中文乱码。
$zipScript = Join-Path $OutDir ("_zip_{0}.py" -f $stamp)
$zipCode = @'
import os
import sys
import zipfile

src, dst = sys.argv[1], sys.argv[2]
base = os.path.dirname(src)
with zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
    for root, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d != '__pycache__')
        for name in sorted(files):
            full = os.path.join(root, name)
            rel = os.path.relpath(full, base).replace('\\', '/')
            archive.write(full, rel)
print('zipped', dst)
'@
[System.IO.File]::WriteAllText($zipScript, $zipCode, (New-Object System.Text.UTF8Encoding($false)))
try {
    $zipProc = Start-Process -FilePath $pythonInfo.Exe `
        -ArgumentList (@($pythonInfo.Prefix) + @('-X', 'utf8', ('"{0}"' -f $zipScript), ('"{0}"' -f $stage), ('"{0}"' -f $zip))) `
        -NoNewWindow -Wait -PassThru
    if ($zipProc.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $zip)) { throw "Python 打包失败（exit $($zipProc.ExitCode)）" }
} finally {
    Remove-Item -LiteralPath $zipScript -Force -ErrorAction SilentlyContinue
}

$size = (Get-Item -LiteralPath $zip).Length
if (-not $KeepStage) { Remove-Item -LiteralPath $stageRoot -Recurse -Force -ErrorAction SilentlyContinue }

Write-Host ''
Write-Host ('节点包：{0}' -f $zip)
Write-Host ('大小：{0:N1} MB（解压后约 {1:N1} MB，{2} 个文件）' -f ($size / 1MB), ($stageSize / 1MB), $count)
Write-Host ('数据版本：{0}（{1} 个受控文件）  Python：{2}' -f $short, $version.files, $pythonInfo.Version)
Write-Host ''
Write-Host '下一步：'
Write-Host '  1) 把 zip 拷到笔记本，解压到例如 D:\（得到 D:\sgs）；'
Write-Host '  2) 笔记本装 Python 3.10+，双击 脚本\训练\分布式\启动节点.cmd 或按文档运行 训练节点.ps1；'
Write-Host '  3) 主机用 合并节点数据.ps1 收数据，训练脚本会自动读取 输出报告\自博弈\多机。'
