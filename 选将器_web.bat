@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -X utf8 "选将器_web.py" --port 8765 --open
pause
