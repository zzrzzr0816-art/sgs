param([Parameter(Mandatory=$true)][string]$OutputDirectory)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
$helper='C:/Users/Administrator/.codex/skills/screenshot/脚本/take_screenshot.ps1'
$root=[System.IO.Path]::GetFullPath($OutputDirectory)
New-Item -ItemType Directory -Path $root -Force | Out-Null
$index=0
while($null -ne ($line=[Console]::ReadLine())) {
    try {
        $request=$line | ConvertFrom-Json
        if($request.operation -eq 'stop'){break}
        if($request.operation -ne 'capture'){throw 'unknown_capture_operation'}
        $index++
        $path=Join-Path $root ('frame-{0:d5}.png' -f $index)
        if($request.PSObject.Properties.Name -contains 'window_handle') {
            $null=& $helper -Path $path -WindowHandle ([int]$request.window_handle)
        } else {
            $null=& $helper -Path $path -ActiveWindow
        }
        $response=@{id=$request.id;ok=$true;path=$path;captured_at=(Get-Date).ToUniversalTime().ToString('o')}
    } catch {
        $response=@{id=$request.id;ok=$false;error=$_.Exception.Message}
    }
    [Console]::WriteLine((ConvertTo-Json -InputObject $response -Compress))
}
