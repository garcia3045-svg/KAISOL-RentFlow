@echo off
setlocal
rem Use UTF-8 for Japanese diagnostic messages on Windows (including CI).
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"
where python >nul 2>nul
if not errorlevel 1 goto python
where py >nul 2>nul
if not errorlevel 1 goto launcher
echo Python 3.12 or newer is required. See docs\WINDOWS.md.
goto failed

:python
python scripts\sales_demo.py %*
goto result

:launcher
py -3 scripts\sales_demo.py %*

:result
if errorlevel 1 goto failed
exit /b 0

:failed
if not defined CI pause
exit /b 1
