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

:: --- 2. Validator: Tutup Brave Verify/Bot lama secara halus ---
if not exist "%BRAVE_EXE%" (
    echo [WARN] brave.exe tidak ditemukan, lanjut buka Bot Monitor...
    goto :START_MONITOR
)

echo Mengecek Brave Verify/Bot yang masih terbuka sebelumnya...
powershell -NoProfile -Command "$closed = $false; $targets = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq 'brave.exe' -and ($_.CommandLine -like '*Brave-Bot-Profile*' -or $_.CommandLine -like '*--remote-debugging-port=%CDP_PORT%*') }; if ($targets) { $closed = $true; $targets | ForEach-Object { $p = Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue; if ($p -and $p.MainWindowHandle -ne 0) { $null = $p.CloseMainWindow() } }; Start-Sleep -Milliseconds 1800; $targets | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } }; $c = Get-NetTCPConnection -LocalPort %CDP_PORT% -State Listen -ErrorAction SilentlyContinue; if ($c) { $closed = $true; $c | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue } }; if ($closed) { exit 10 } else { exit 0 }" >nul 2>&1

if errorlevel 10 (
    echo [INFO] Brave Verify/Bot sebelumnya sudah ditutup.
    timeout /t 1 /nobreak >nul
)

:: Bersihkan penanda crash di Preferences agar tidak muncul popup Restore pages
powershell -NoProfile -Command "$pref = '%BRAVE_PROFILE%\Default\Preferences'; if (Test-Path $pref) { $txt = [System.IO.File]::ReadAllText($pref); if ($txt -match '\"exit_type\":\"Crashed\"|\"exited_cleanly\":false') { $txt = $txt -replace '\"exit_type\":\"Crashed\"', '\"exit_type\":\"Normal\"' -replace '\"exited_cleanly\":false', '\"exited_cleanly\":true'; [System.IO.File]::WriteAllText($pref, $txt) } }" >nul 2>&1

:: --- 3. Buka ulang Brave CDP yang fresh + Validasi endpoint CDP ---
if not exist "%BRAVE_PROFILE%" mkdir "%BRAVE_PROFILE%"
echo Menyalakan Brave dengan remote debugging port %CDP_PORT%...
start "Brave-Bot-CDP" "%BRAVE_EXE%" --remote-debugging-port=%CDP_PORT% --user-data-dir="%BRAVE_PROFILE%" --no-first-run --hide-crash-restore-bubble

set /a TRIES=0
:WAIT_CDP
set /a TRIES+=1
timeout /t 1 /nobreak >nul
powershell -NoProfile -Command "try { $r = Invoke-RestMethod -Uri 'http://127.0.0.1:%CDP_PORT%/json/version' -TimeoutSec 2; if ($r.webSocketDebuggerUrl) { exit 0 } } catch {}; exit 1" >nul 2>&1
if not errorlevel 1 (
    echo [OK] Brave CDP tervalidasi aktif di port %CDP_PORT% - percobaan ke-%TRIES%.
    goto :START_MONITOR
)
if %TRIES% LSS 20 goto :WAIT_CDP
echo [WARN] Validator CDP port %CDP_PORT% belum merespons setelah 20 detik. Melanjutkan ke Bot Monitor...

:START_MONITOR
cd /d "%ROOT_DIR%"
"%PY_EXE%" -m py_compile "%ROOT_DIR%bot_monitor.py"
if errorlevel 1 (
    echo [ERROR] bot_monitor.py mengalami error sintaks!
    "%PY_EXE%" "%ROOT_DIR%bot_monitor.py"
    exit /b 1
)

echo Menyalakan GUI Bot Monitor...
start "" "%PYW_EXE%" "%ROOT_DIR%bot_monitor.py"
if errorlevel 1 (
    echo [ERROR] Gagal menjalankan bot_monitor.py.
    exit /b 1
)

exit /b 0