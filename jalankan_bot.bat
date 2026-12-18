@echo off
title Launcher Bot Perchance RP
call "%~dp0start_rp.bat"
if errorlevel 1 (
    echo.
    echo [ERROR] Gagal menjalankan sistem bot. Cek pesan di atas.
    pause
    exit /b 1
)
exit /b 0