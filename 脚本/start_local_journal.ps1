$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
try {
    $running=Invoke-RestMethod -Uri 'http://127.0.0.1:8765/state' -TimeoutSec 1
    if($running.status.read_only -eq $true) {
        Start-Process 'http://127.0.0.1:8765/'
        return
    }
} catch {}
$pythonCommand=Get-Command python -ErrorAction Stop
$sessionPath=Join-Path $projectRoot ('对局记录/本地日志采集_'+(Get-Date -Format 'yyyyMMdd_HHmmss'))
New-Item -ItemType Directory -Force -Path $sessionPath | Out-Null
$arguments=@('-m','屏幕桥接.journal_server','--session',('"'+$sessionPath+'"'),'--open')
Start-Process -FilePath $pythonCommand.Source -ArgumentList $arguments -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $sessionPath '程序输出.log') -RedirectStandardError (Join-Path $sessionPath '程序错误.log')
