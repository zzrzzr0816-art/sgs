@echo off
chcp 936 >nul
setlocal
cd /d D:\sgs
set SEED=%1
if "%SEED%"=="" set SEED=20261205
set EFFORT=%2
if "%EFFORT%"=="" set EFFORT=low
if "%DEEPSEEK_API_KEY%"=="" for /f "usebackq delims=" %%i in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('DEEPSEEK_API_KEY','User')"`) do set DEEPSEEK_API_KEY=%%i
if "%DEEPSEEK_API_KEY%"=="" (
  echo Missing DEEPSEEK_API_KEY.
  pause
  exit /b 1
)
set SGS_AI_API_KEY=%DEEPSEEK_API_KEY%
set SGS_AI_BASE_URL=https://api.deepseek.com
set SGS_AI_MODEL=deepseek-flash
set SGS_AI_REASONING_EFFORT=%EFFORT%
set SGS_AI_REASONING_MAX_TOKENS=1024
set SGS_AI_REASONING_TIMEOUT=60
echo Running 4-LLM game: seed=%SEED% effort=%EFFORT%
python -X utf8 -m 决策引擎.match_demo --seed %SEED% --ai-player P1 --ai-player P2 --ai-player P3 --ai-player P4 --max-calls 1200 --progress --output "运行日志\LLM对局_%SEED%"
echo Log: 运行日志\LLM对局_%SEED%.md
pause
