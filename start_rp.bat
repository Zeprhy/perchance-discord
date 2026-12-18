@echo off
title Launcher Bot Perchance RP
setlocal EnableExtensions

set "ROOT_DIR=%~dp0"
set "PY_DIR=C:\SoftwareTambahanGw\Phyton"
set "PYW_EXE=%PY_DIR%\pythonw.exe"
set "PY_EXE=%PY_DIR%\python.exe"

set "BRAVE_EXE=C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"
set "BRAVE_PROFILE=%LOCALAPPDATA%\BraveSoftware\Brave-Bot-Profile"
set "CDP_PORT=9222"

:: --- 1. Cek Python ---
if not exist "%PY_EXE%" (
    for /f "delims=" %%P in ('where python 2^>nul') do (
        set "PY_EXE=%%P"
        goto :CHECK_PYW
    )
    echo [ERROR] python.exe tidak ditemukan di "%PY_DIR%" maupun PATH.
    exit /b 1
)

:CHECK_PYW
for %%I in ("%PY_EXE%") do (
    if not exist "%PYW_EXE%" set "PYW_EXE=%%~dpIpythonw.exe"
)
if not exist "%PYW_EXE%" set "PYW_EXE=%PY_EXE%"

if not exist "%ROOT_DIR%bot_monitor.py" (
    echo [ERROR] File bot_monitor.py tidak ditemukan di "%ROOT_DIR%".
    exit /b 1
)

set "BOT_PYTHON_EXE=%PY_EXE%"

:: --- 2. Cek & Nyalakan Brave CDP ---
echo Mengecek CDP Brave di port %CDP_PORT%...
powershell -NoProfile -Command "$c = Get-NetTCPConnection -LocalPort %CDP_PORT% -State Listen -ErrorAction SilentlyContinue; if ($c) { exit 0 } else { exit 1 }" >nul 2>&1
if not errorlevel 1 (
    echo Brave CDP sudah aktif di port %CDP_PORT%.
    goto :START_MONITOR
)

if not exist "%BRAVE_EXE%" (
    echo [WARN] brave.exe tidak ditemukan, lanjut buka Bot Monitor...
    goto :START_MONITOR
)

if not exist "%BRAVE_PROFILE%" mkdir "%BRAVE_PROFILE%"
echo Menyalakan Brave dengan remote debugging port %CDP_PORT%...
start "Brave-Bot-CDP" "%BRAVE_EXE%" --remote-debugging-port=%CDP_PORT% --user-data-dir="%BRAVE_PROFILE%" --no-first-run

set /a TRIES=0
:WAIT_CDP
set /a TRIES+=1
timeout /t 1 /nobreak >nul
powershell -NoProfile -Command "$c = Get-NetTCPConnection -LocalPort %CDP_PORT% -State Listen -ErrorAction SilentlyContinue; if ($c) { exit 0 } else { exit 1 }" >nul 2>&1
if not errorlevel 1 (
    echo Brave CDP aktif pada percobaan ke-%TRIES%.
    goto :START_MONITOR
)
if %TRIES% LSS 20 goto :WAIT_CDP
echo [WARN] Port %CDP_PORT% belum terdeteksi setelah 20 detik. Melanjutkan ke Bot Monitor...

:START_MONITOR
echo Menyalakan GUI Bot Monitor...
start "Bot Monitor" /D "%ROOT_DIR%" "%PYW_EXE%" "%ROOT_DIR%bot_monitor.py"
if errorlevel 1 (
    echo [ERROR] Gagal menjalankan bot_monitor.py.
    exit /b 1
)

exit /b 0