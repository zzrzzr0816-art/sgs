@echo off
REM 午夜实机测试：先停自博弈训练（释放CPU），再跑约13分钟实机自动对局
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$out='D:\sgs\输出报告\自博弈'; Set-Content -Path (Join-Path $out '停止自博弈.flag') -Value 'stop' -Encoding UTF8; Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -match 'GameWorld训练' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; Start-Sleep -Seconds 3"
C:\Python314\python.exe -X utf8 "D:\sgs\脚本\训练\午夜实机测试.py" --minutes 13
echo.
echo 测试结束。按任意键关闭窗口。
pause >nul
