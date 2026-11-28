@echo off
powershell.exe -NoProfile -File "%~dp0grok_user_console\launch.ps1"
if errorlevel 1 pause
