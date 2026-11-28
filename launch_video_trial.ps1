$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$url = 'http://127.0.0.1:8788'
$ready = $false
try {
    $health = Invoke-RestMethod "$url/api/health" -TimeoutSec 2
    $ready = $health.app -eq 'sgs-video-trial'
} catch {}
if (-not $ready) {
    $python = (Get-Command python -ErrorAction Stop).Source
    $logs = Join-Path $PSScriptRoot '对局记录\录像试用'
    New-Item -ItemType Directory -Force -Path $logs | Out-Null
    Start-Process -FilePath $python -ArgumentList '-X','utf8','-m','screen_bridge.trial_server','--port','8788' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logs 'server.log') -RedirectStandardError (Join-Path $logs 'server-error.log')
    for ($attempt = 0; $attempt -lt 20; $attempt++) {
        Start-Sleep -Milliseconds 500
        try {
            $health = Invoke-RestMethod "$url/api/health" -TimeoutSec 1
            if ($health.app -eq 'sgs-video-trial') { $ready = $true; break }
        } catch {}
    }
}
if (-not $ready) { throw '试用服务未能启动，请查看 对局记录\录像试用\server-error.log。' }
Start-Process "$url/timeline"
