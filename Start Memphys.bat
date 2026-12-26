@echo off
title Memphys
cd /d "%~dp0"
echo Starting Memphys - push-to-talk mode.
echo Hold SPACE to talk. Close this window to stop.
echo.
".venv\Scripts\python.exe" -m memphys.main --voice
pause
