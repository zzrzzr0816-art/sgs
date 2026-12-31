@echo off
REM 开机自启：默认低负载模式（2 worker + 低优先级），避免风扇噪音
powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "D:\sgs\脚本\训练\自博弈开机训练.ps1" -Workers 2 -Games 30 -LowPriority
