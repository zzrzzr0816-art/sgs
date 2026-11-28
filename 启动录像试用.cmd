@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0launch_video_trial.ps1"
if errorlevel 1 pause
