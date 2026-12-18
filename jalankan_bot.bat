@echo off
title Launcher Bot Perchance RP
set "PY_DIR=C:\SoftwareTambahanGw\Phyton"
set "PYW_EXE=%PY_DIR%\pythonw.exe"
set "PY_EXE=%PY_DIR%\python.exe"

if not exist "%PYW_EXE%" set "PYW_EXE=%PY_EXE%"

echo Menyalakan Bot Monitor...
start "" "%PYW_EXE%" "%~dp0bot_monitor.py"
exit