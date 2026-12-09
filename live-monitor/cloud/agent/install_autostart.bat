@echo off
REM Install LiveMonitorAgent.exe to Windows startup (current user).
set "EXE=%~dp0dist\LiveMonitorAgent.exe"
if not exist "%EXE%" (
  echo [ERROR] %EXE% not found. Run build_exe.bat first.
  pause
  exit /b 1
)
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v LiveMonitorAgent /t REG_SZ /d "\"%EXE%\"" /f
echo Done. LiveMonitorAgent registered to run at logon.
