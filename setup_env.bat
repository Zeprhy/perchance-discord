@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ==================================================
echo   SETUP LINGKUNGAN PROYEK (SELF-HOSTED)
echo ==================================================
echo.

for %%D in ("behaviour" "characters" "history" "logs") do (
    if not exist "%%~D" (
        mkdir "%%~D" >nul 2>nul
        if errorlevel 1 (
            echo [ERROR] Gagal membuat folder: %%~D
        ) else (
            echo [OK] Folder dibuat: %%~D
        )
    ) else (
        echo [INFO] Folder sudah ada: %%~D
    )
)

echo.
set "PY_CMD="
if defined BOT_PYTHON_EXE if exist "%BOT_PYTHON_EXE%" set "PY_CMD=%BOT_PYTHON_EXE%"

if not defined PY_CMD (
    for /f "delims=" %%P in ('where python 2^>nul') do (
        if not defined PY_CMD set "PY_CMD=%%P"
    )
)

if not defined PY_CMD if exist "C:\SoftwareTambahanGw\Phyton\python.exe" set "PY_CMD=C:\SoftwareTambahanGw\Phyton\python.exe"
if not defined PY_CMD if exist "%LocalAppData%\Programs\Python\Python313\python.exe" set "PY_CMD=%LocalAppData%\Programs\Python\Python313\python.exe"
if not defined PY_CMD if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PY_CMD=%LocalAppData%\Programs\Python\Python312\python.exe"
if not defined PY_CMD if exist "%LocalAppData%\Programs\Python\Python311\python.exe" set "PY_CMD=%LocalAppData%\Programs\Python\Python311\python.exe"

if not defined PY_CMD (
    echo [ERROR] Python tidak ditemukan di PATH maupun jalur standar.
    echo Silakan instal Python 3.11+ atau set BOT_PYTHON_EXE.
    pause
    exit /b 1
)

echo [INFO] Menggunakan Python: %PY_CMD%
"%PY_CMD%" --version

echo.
echo [INFO] Menginstal dependensi Python dari requirements.txt...
"%PY_CMD%" -m pip install --upgrade pip
"%PY_CMD%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Instalasi dependensi gagal. Cek pesan di atas.
    pause
    exit /b 1
)
echo [OK] Semua dependensi Python terpasang.

echo.
echo ==================================================
echo   CHECKLIST FILE MANUAL (TIDAK DI-COMMIT KE GIT)
echo ==================================================
if exist "bridge\perchance_chat_api\main.py" (
    echo [OK] Server bridge ditemukan di "bridge\"
) else (
    echo [PERLU] Siapkan server bridge perchance-chat-api di folder "bridge\"
)

dir /b "characters\*.png" >nul 2>nul
if not errorlevel 1 (
    echo [OK] File karakter ^(.png^) ditemukan di "characters\"
) else (
    echo [PERLU] Salin file karakter ^(.png^) ke folder "characters\"
)

dir /b "characters\*.token" >nul 2>nul
if not errorlevel 1 (
    echo [OK] File token ^(.token^) ditemukan di "characters\"
) else (
    echo [PERLU] Salin file token bot ^(.token^) ke folder "characters\"
)

if exist "behaviour\UserPersona.txt" (
    echo [OK] Persona user ditemukan di "behaviour\UserPersona.txt"
) else (
    echo [OPSIONAL] Buat "behaviour\UserPersona.txt" atau atur DEFAULT_USER_NAME / DEFAULT_USER_PERSONA
)

if exist ".env" (
    echo [OK] File .env ditemukan
) else (
    echo [OPSIONAL] Salin ".env.example" menjadi ".env" jika perlu konfigurasi URL/token
)

echo.
echo Setup selesai. Setelah file manual lengkap, jalankan "start_rp.bat" atau "jalankan_bot.bat".
echo Untuk menjalankan unit test: pip install -r requirements-dev.txt ^&^& pytest
pause
exit /b 0
