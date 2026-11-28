$ErrorActionPreference = 'Stop'
$consoleRoot = $PSScriptRoot
$url = 'http://127.0.0.1:8795/'
$ready = $false
try { $ready = (Invoke-RestMethod ($url+'api/health') -TimeoutSec 2).app -eq 'sgs-grok-user-console' } catch {}
if (-not $ready) {
    Start-Process -FilePath 'C:\Python314\python.exe' -ArgumentList '-X','utf8',(Join-Path $consoleRoot 'server.py') -WorkingDirectory (Split-Path $consoleRoot) -WindowStyle Hidden -RedirectStandardOutput (Join-Path $consoleRoot 'server.log') -RedirectStandardError (Join-Path $consoleRoot 'server-error.log')
    for ($attempt=0;$attempt -lt 20;$attempt++) {
        Start-Sleep -Milliseconds 300
        try { if ((Invoke-RestMethod ($url+'api/health') -TimeoutSec 1).app -eq 'sgs-grok-user-console') { $ready=$true;break } } catch {}
    }
}
if (-not $ready) { throw 'Grok对话服务启动失败，请查看 server-error.log' }
Start-Process $url
