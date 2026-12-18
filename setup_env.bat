@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ==================================================
echo   SETUP LINGKUNGAN PROYEK (SELF-HOSTED)
echo ==================================================
echo.

set "ALL_EXIST=1"
set "CREATED_ANY=0"

for %%D in ("behaviour" "bridge" "characters" "history") do (
    if not exist "%%~D" (
        set "ALL_EXIST=0"
        mkdir "%%~D" >nul 2>nul
        if !errorlevel! equ 0 (
            set "CREATED_ANY=1"
            echo [OK] Folder dibuat: %%~D
        ) else (
            echo [ERROR] Gagal membuat folder: %%~D
        )
    ) else (
        echo [INFO] Folder sudah dibuat / already created: %%~D
    )
)

if "%ALL_EXIST%"=="1" (
    echo.
    echo [CANCEL] Semua folder sudah dibuat sebelumnya. Setup dibatalkan.
    pause
    exit /b 0
)

if "%CREATED_ANY%"=="1" (
    echo.
    echo [INFO] Folder yang belum ada telah dibuat. Melanjutkan setup...
)

echo.
set "PY_CMD="
where python >nul 2>nul
if %errorlevel% equ 0 (
    set "PY_CMD=python"
    goto :PY_FOUND
)

if exist "%LocalAppData%\Programs\Python\Python312\python.exe" (
    set "PY_CMD=%LocalAppData%\Programs\Python\Python312\python.exe"
    goto :PY_FOUND
)

if exist "%LocalAppData%\Programs\Python\Python311\python.exe" (
    set "PY_CMD=%LocalAppData%\Programs\Python\Python311\python.exe"
    goto :PY_FOUND
)

echo [ERROR] Python tidak ditemukan di PATH maupun jalur standar.
echo Silakan instal Python 3.11/3.12 terlebih dahulu.
pause
exit /b 1

:PY_FOUND
echo [INFO] Menggunakan Python: %PY_CMD%
"%PY_CMD%" --version

echo.
echo [INFO] Menginstal dependensi Python...
"%PY_CMD%" -m pip install --upgrade pip
"%PY_CMD%" -m pip install discord.py httpx Pillow uvicorn requests

if %errorlevel% neq 0 (
    echo [WARN] Ada kendala saat menginstal salah satu package. Cek log di atas.
) else (
    echo [OK] Semua dependensi Python terpasang.
)

echo.
echo ==================================================
echo   CHECKLIST FILE MANUAL (TIDAK DI-COMMIT KE GIT)
echo ==================================================
if exist "bridge\app.py" (
    echo [OK] bridge\app.py ditemukan
) else (
    echo [PERLU] Siapkan folder / file server bridge di dalam folder "bridge\"
)

dir /b "characters\*.png" >nul 2>nul
if %errorlevel% equ 0 (
    echo [OK] File karakter (.png) ditemukan di "characters\"
) else (
    echo [PERLU] Salin file karakter (.png) ke folder "characters\"
)

dir /b "characters\*.token" >nul 2>nul
if %errorlevel% equ 0 (
    echo [OK] File token (.token) ditemukan di "characters\"
) else (
    echo [PERLU] Salin file token bot (.token) ke folder "characters\"
)

if exist ".env" (
    echo [OK] File .env ditemukan
) else (
    echo [OPSIONAL] Buat .env jika memakai konfigurasi environment tambahan
)

echo.
echo Setup selesai. Setelah file manual lengkap, jalankan "jalankan_bot.bat".
pause
exit /b 0