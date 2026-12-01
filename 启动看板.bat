@echo off
setlocal
chcp 65001 >nul 2>&1
title Novel Radar Dashboard

rem Keep this file PURE ASCII with CRLF line endings.
rem cmd.exe mis-parses UTF-8 text or LF-only files, which makes the
rem window flash, run garbage commands and close immediately.

rem Always run from the folder this .bat lives in (data/ is resolved from cwd).
cd /d "%~dp0"

set "PORT=%~1"
if "%PORT%"=="" set "PORT=8411"
set "URL=http://127.0.0.1:%PORT%"
set "PYTHONPATH=%~dp0src"

rem Prefer the project virtualenv, fall back to python on PATH.
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

rem Already running? Just open the browser.
curl.exe -sf --noproxy "*" -o NUL --max-time 2 "%URL%" >nul 2>&1
if not errorlevel 1 (
    echo [i] Dashboard already running: %URL%
    if not "%RADAR_NO_BROWSER%"=="1" start "" "%URL%"
    timeout /t 3 >nul
    exit /b 0
)

echo [i] Starting dashboard: %URL%
echo [i] Data dir: %~dp0data
echo [i] Stop: close this window or press Ctrl+C
echo.

rem Open the browser 3 seconds later, without blocking this window.
if not "%RADAR_NO_BROWSER%"=="1" (
    start "" /b "%PY%" -c "import time, webbrowser; time.sleep(3); webbrowser.open(r'%URL%')"
)

"%PY%" -m fanqie_index.web --data "%~dp0data" --port %PORT%

echo.
echo [i] Dashboard stopped.
if not "%RADAR_NO_PAUSE%"=="1" pause
