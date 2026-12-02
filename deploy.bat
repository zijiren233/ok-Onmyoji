@echo off
chcp 65001 >nul
setlocal

rem PY 的值有两种形态：带引号的完整解释器路径（安装目录可能含空格，赋值时就内嵌引号）
rem 或带参数的命令（py -3）。call 会把两种形态都按原样重新展开执行，两种都兼容。
set "PY="
if exist "%~dp0..\python\python.exe" set "PY="%~dp0..\python\python.exe""
if not defined PY (
    where python >nul 2>&1 && set "PY=python"
)
if not defined PY (
    where py >nul 2>&1 && set "PY=py -3"
)
if not defined PY (
    echo [ERROR] 未找到 Python 3.12 解释器，请先安装 Python 3.12 或通过 Release 安装包运行。
    pause
    exit /b 1
)

call %PY% -X utf8 "%~dp0deploy.py" %*
if errorlevel 1 (
    pause
    exit /b %errorlevel%
)
if "%~1"=="" pause
