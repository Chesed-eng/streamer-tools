@echo off
cd /d "%~dp0"
python -m PyInstaller --onefile --noconsole --name LiveMonitorAgent agent.py
if errorlevel 1 (
  echo [ERROR] build failed.
  pause
  exit /b 1
)
echo Build OK: dist\LiveMonitorAgent.exe
