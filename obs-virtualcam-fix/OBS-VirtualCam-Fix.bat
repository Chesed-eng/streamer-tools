@echo off
title OBS Virtual Camera Fix
setlocal enabledelayedexpansion

rem ============================================
rem  OBS Virtual Camera Fix
rem  Double-click to run
rem  Auto-detects OBS, or opens a folder picker
rem  Handles nested folders (OBS\OBS\bin...)
rem ============================================

set "DLLNM=obs-virtualcam-module64.dll"
set "SUBP=data\obs-plugins\win-dshow"
set "CLSID={A3FCE0F5-3493-419F-958A-ABA1250EC20B}"
set "TARGET="

net session >nul 2>&1
if errorlevel 1 (
    echo Requesting administrator rights...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

echo.
echo ============================================
echo   OBS Virtual Camera Fix
echo ============================================
echo.
echo [OK] Administrator confirmed
echo.

rem ---------- 1. dropped onto icon ----------
if not "%~1"=="" (
    call :resolve "%~1"
    if not "!TARGET!"=="" goto got
)

rem ---------- 2. auto detect ----------
echo [1/3] Looking for OBS...
echo.

set /a N=0
for %%P in (
    "C:\Program Files\obs-studio"
    "C:\Program Files (x86)\obs-studio"
    "D:\OBS Studio"
    "D:\OBS Studio-Sachineko\OBS Studio-Sachineko"
    "E:\OBS Studio"
    "D:\Steam\steamapps\common\OBS Studio"
    "C:\Steam\steamapps\common\OBS Studio"
    "D:\SteamLibrary\steamapps\common\OBS Studio"
) do (
    if exist "%%~P\!SUBP!\!DLLNM!" (
        set /a N+=1
        set "OPT!N!=%%~P"
        echo     found !N!: %%~P
    )
)

echo.

if !N!==0 (
    echo     No OBS in common locations.
    echo     You will pick the folder in the dialog.
    echo.
) else if !N!==1 (
    set "TARGET=!OPT1!"
    echo     Auto-selected the only one found.
    echo.
    goto got
) else (
    echo     Found !N! installations. Pick one in the dialog.
    echo.
)

rem ---------- 3. folder picker ----------
echo [2/3] Opening folder picker...
echo.

set "PICKED="
for /f "usebackq delims=" %%A in (`powershell -NoProfile -Command "Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.FolderBrowserDialog; $d.Description = 'Select your OBS folder (it may be nested - just pick the outer one)'; $d.ShowNewFolderButton = $false; if ($d.ShowDialog() -eq 'OK') { Write-Output $d.SelectedPath }"`) do set "PICKED=%%A"

if "!PICKED!"=="" (
    echo.
    echo [X] No folder selected. Exiting.
    goto end
)

echo     Selected: !PICKED!
echo.

call :resolve "!PICKED!"

if "!TARGET!"=="" (
    echo [X] Could not find the virtual camera plugin there.
    echo.
    echo     Looked for: !SUBP!\!DLLNM!
    echo     Including one level of nesting.
    echo.
    echo     Make sure this is the OBS install folder.
    goto end
)

:got
echo [OK] OBS folder: !TARGET!
echo.

echo [3/3] Working...
echo.
echo     Unregistering old entry...
regsvr32 /u /s "!TARGET!\!SUBP!\!DLLNM!" >nul 2>&1

echo     Registering 64-bit...
regsvr32 /s "!TARGET!\!SUBP!\!DLLNM!"

if exist "!TARGET!\!SUBP!\obs-virtualcam-module32.dll" (
    echo     Registering 32-bit...
    regsvr32 /s "!TARGET!\!SUBP!\obs-virtualcam-module32.dll"
)
echo.

echo ============================================
echo   Result
echo ============================================
echo.

reg query "HKLM\SOFTWARE\Classes\CLSID\!CLSID!\InprocServer32" >nul 2>&1
if errorlevel 1 (
    echo [X] FAILED - not registered
    echo     - Antivirus may block regsvr32
    echo     - Reboot and run again
) else (
    echo [OK] SUCCESS
    echo.
    for /f "tokens=2,*" %%A in ('reg query "HKLM\SOFTWARE\Classes\CLSID\!CLSID!\InprocServer32" /ve 2^>nul ^| findstr "REG_SZ"') do echo     Registered file: %%B
)

echo.
echo Next steps:
echo   1. Fully quit live streaming app ^(Task Manager too^)
echo   2. Reopen it
echo   3. Camera list should show "OBS Virtual Camera"
echo.

:end
pause
exit /b 0

rem ============================================
rem  resolve path -> TARGET
rem  checks: exact / nested one level / nested two levels
rem ============================================
:resolve
set "P=%~1"
if "!P!"=="" exit /b 0

rem strip quotes
set "P=!P:"=!"

rem A. path points at the plugin folder itself
if exist "!P!\!DLLNM!" (
    for %%X in ("!P!\..\..\..") do set "TARGET=%%~fX"
    exit /b 0
)

rem B. path is already the OBS root
if exist "!P!\!SUBP!\!DLLNM!" (
    set "TARGET=!P!"
    exit /b 0
)

rem C. one level nested
for /d %%D in ("!P!\*") do (
    if exist "%%~D\!SUBP!\!DLLNM!" (
        set "TARGET=%%~D"
        exit /b 0
    )
)

rem D. two levels nested
for /d %%D in ("!P!\*") do (
    for /d %%E in ("%%~D\*") do (
        if exist "%%~E\!SUBP!\!DLLNM!" (
            set "TARGET=%%~E"
            exit /b 0
        )
    )
)

exit /b 0
