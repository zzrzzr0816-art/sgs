@echo off
chcp 65001 >nul
setlocal
echo ============================================
echo  自博弈多机训练 - 笔记本节点
echo ============================================
echo 提示：节点号必须和其他机器不同；共享目录可留空，之后再手动拷数据。
echo.
set /p NODE=本机节点号（1-99）: 
if "%NODE%"=="" set NODE=1
set /p SYNC=主机共享目录（可留空，例如 \\192.168.1.10\sgs_share）: 
set ARGS=-NodeId %NODE%
if not "%SYNC%"=="" set ARGS=%ARGS% -SyncTo "%SYNC%"
echo.
echo 启动：训练节点.ps1 %ARGS%
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0训练节点.ps1" %ARGS%
echo.
echo 节点已退出。按任意键关闭窗口。
pause >nul
