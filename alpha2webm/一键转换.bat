@echo off
setlocal
if "%~1"=="" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0convert.ps1"
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0convert.ps1" -Source "%~1"
)
echo.
pause
