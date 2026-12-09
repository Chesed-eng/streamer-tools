@echo off
setlocal
set "ROOT=%~dp0"
set "PIDF=%ROOT%run\monitor.pid"
set "STOPF=%ROOT%run\monitor.stop"

if exist "%PIDF%" (
  echo.
  echo   [ MONITORING ]  Double-click again to STOP.
  echo.
  echo   Stopping...
  echo stop > "%STOPF%"
  ping -n 3 127.0.0.1 >nul
  del /q "%PIDF%" 2>nul
  echo   Stopped. Report data is in: %ROOT%logs
  echo.
  ping -n 3 127.0.0.1 >nul
  exit /b
)

if not exist "%ROOT%run" mkdir "%ROOT%run"
if exist "%STOPF%" del /q "%STOPF%"

echo.
echo   [ START MONITOR ]  Double-click again to stop.
echo.
start "" /min powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%ROOT%monitor.ps1"
ping -n 3 127.0.0.1 >nul
if exist "%PIDF%" (
  echo   [OK] Monitoring started in background.
  echo        Logs: %ROOT%logs
) else (
  echo   [FAIL] Start failed. Check that monitor.ps1 exists.
)
echo.
ping -n 4 127.0.0.1 >nul
exit /b
