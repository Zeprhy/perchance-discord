@echo off
title Launcher Bot Perchance RP
set "PY_EXE=C:\SoftwareTambahanGw\Phyton\python.exe"

echo [1/3] Menyalakan Server perchance-chat-api di port 8000...
start "Server Perchance API" cmd /k "cd /d %~dp0bridge && %PY_EXE% -m uvicorn perchance_chat_api.main:app --host 127.0.0.1 --port 8000"

echo [2/3] Menunggu 5 detik agar server API siap...
timeout /t 5 /nobreak > nul

echo [3/3] Menyalakan Semua Bot Karakter Discord...
start "Bot Discord Karakter" cmd /k "cd /d %~dp0 && %PY_EXE% main.py"

echo Selesai! Server API dan Bot Discord berjalan di jendela terpisah.
pause