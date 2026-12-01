@echo off
setlocal
chcp 65001 >nul 2>&1
title Novel Radar - Enrich

rem Keep this file PURE ASCII with CRLF line endings (cmd.exe parsing bug
rem with UTF-8 text / LF-only files).

cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"

rem Prefer the project virtualenv, fall back to python on PATH.
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

rem Usage: this .bat [date] [platform]
rem   platform: fanqie (default) / qimao / all
rem NOTE: do not name this variable DATE - %DATE% is a cmd dynamic variable
rem and would come back as the system date when no argument is given.
set "ARG_DATE=%~1"
set "PLATFORM=%~2"
if "%PLATFORM%"=="" set "PLATFORM=fanqie"

echo [i] Enriching details/authors: platform=%PLATFORM% date=%ARG_DATE% (empty = latest)
echo.

if "%ARG_DATE%"=="" (
    "%PY%" -m fanqie_index.enrich --platform %PLATFORM% --data "%~dp0data"
) else (
    "%PY%" -m fanqie_index.enrich --platform %PLATFORM% --date "%ARG_DATE%" --data "%~dp0data"
)

echo.
if not "%RADAR_NO_PAUSE%"=="1" pause
