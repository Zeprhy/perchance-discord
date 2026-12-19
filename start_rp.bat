@echo off
title Launcher Bot Perchance RP
setlocal EnableExtensions

set "ROOT_DIR=%~dp0"
set "PY_DIR=C:\SoftwareTambahanGw\Phyton"
set "PYW_EXE=%PY_DIR%\pythonw.exe"
set "PY_EXE=%PY_DIR%\python.exe"

set "EDGE_EXE=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
if not exist "%EDGE_EXE%" set "EDGE_EXE=C:\Program Files\Microsoft\Edge\Application\msedge.exe"
set "EDGE_PROFILE=%LOCALAPPDATA%\Microsoft\Edge\Edge-Bot-Profile"
set "CDP_PORT=9222"
set "VERIFY_URL=https://text-generation.perchance.org/embed?thread=0"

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

:: --- 1b. Mode runtime Docker terakhir: lewati persiapan Edge/CDP native ---
set "RUNTIME_MODE=native"
if exist "%ROOT_DIR%history\runtime_settings.json" (
    for /f "usebackq delims=" %%M in (`powershell -NoProfile -Command "try { (Get-Content -Raw '%ROOT_DIR%history\runtime_settings.json' | ConvertFrom-Json).runtime_mode } catch { 'native' }" 2^>nul`) do set "RUNTIME_MODE=%%M"
)
if /i "%RUNTIME_MODE%"=="docker" (
    echo [INFO] Mode runtime Docker terpilih; melewati Edge CDP/Validator native.
    goto :START_MONITOR
)

:: --- 2. Validator: Tutup Edge Bot lama sampai benar-benar mati ---
if not exist "%EDGE_EXE%" (
    echo [WARN] msedge.exe tidak ditemukan, lanjut buka Bot Monitor...
    goto :START_MONITOR
)

echo Mengecek Edge Verify/Bot yang masih terbuka sebelumnya...
powershell -NoProfile -Command "$closed = $false; $targets = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq 'msedge.exe' -and ($_.CommandLine -like '*Edge-Bot-Profile*' -or $_.CommandLine -like '*--remote-debugging-port=%CDP_PORT%*') }; if ($targets) { $closed = $true; $targets | ForEach-Object { $p = Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue; if ($p -and $p.MainWindowHandle -ne 0) { $null = $p.CloseMainWindow() } }; Start-Sleep -Milliseconds 1500; Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq 'msedge.exe' -and ($_.CommandLine -like '*Edge-Bot-Profile*' -or $_.CommandLine -like '*--remote-debugging-port=%CDP_PORT%*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; for ($i=0; $i -lt 15; $i++) { $left = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.Name -eq 'msedge.exe' -and ($_.CommandLine -like '*Edge-Bot-Profile*' -or $_.CommandLine -like '*--remote-debugging-port=%CDP_PORT%*') }; if (-not $left) { break }; Start-Sleep -Milliseconds 300 } }; if ($closed) { exit 10 } else { exit 0 }" >nul 2>&1

if errorlevel 10 (
    echo [INFO] Edge Verify/Bot sebelumnya sudah ditutup.
)

:: Bersihkan penanda crash & matikan restore tab lama agar langsung buka VERIFY_URL
powershell -NoProfile -Command "$pref = '%EDGE_PROFILE%\Default\Preferences'; if (Test-Path $pref) { $txt = [System.IO.File]::ReadAllText($pref); $new = $txt -replace '\"exit_type\":\"Crashed\"', '\"exit_type\":\"Normal\"' -replace '\"exited_cleanly\":false', '\"exited_cleanly\":true' -replace '\"restore_on_startup\":\d+', '\"restore_on_startup\":5'; if ($new -ne $txt) { [System.IO.File]::WriteAllText($pref, $new) } }" >nul 2>&1

:: --- 3. Buka ulang Edge CDP langsung ke tab Verify + Validasi endpoint CDP ---
if not exist "%EDGE_PROFILE%" mkdir "%EDGE_PROFILE%"
echo Menyalakan Edge langsung ke tab Verify port %CDP_PORT%...
start "Edge-Bot-CDP" "%EDGE_EXE%" --remote-debugging-port=%CDP_PORT% --user-data-dir="%EDGE_PROFILE%" --no-first-run --no-default-browser-check --disable-sync --hide-crash-restore-bubble "%VERIFY_URL%"

set /a TRIES=0
:WAIT_CDP
set /a TRIES+=1
timeout /t 1 /nobreak >nul
powershell -NoProfile -Command "try { $r = Invoke-RestMethod -Uri 'http://127.0.0.1:%CDP_PORT%/json/version' -TimeoutSec 2; if ($r.webSocketDebuggerUrl) { exit 0 } } catch {}; exit 1" >nul 2>&1
if not errorlevel 1 (
    echo [OK] Edge CDP tervalidasi aktif di port %CDP_PORT% - percobaan ke-%TRIES%.
    goto :START_MONITOR
)
if %TRIES% LSS 20 goto :WAIT_CDP
echo [WARN] Validator CDP port %CDP_PORT% belum merespons setelah 20 detik. Melanjutkan ke Bot Monitor...

:START_MONITOR
echo Membersihkan sisa proses bot sebelumnya jika ada...
powershell -NoProfile -Command "Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { ($_.Name -eq 'python.exe' -or $_.Name -eq 'pythonw.exe') -and ($_.CommandLine -like '*bot_monitor.py*' -or $_.CommandLine -like '*perchance_chat_api.main:app*' -or $_.CommandLine -like '*-u main.py*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1

cd /d "%ROOT_DIR%"
"%PY_EXE%" -m py_compile "%ROOT_DIR%bot_monitor.py" "%ROOT_DIR%main.py" "%ROOT_DIR%tools\monitor.py"
if errorlevel 1 (
    echo [ERROR] File Python mengalami error sintaks!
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