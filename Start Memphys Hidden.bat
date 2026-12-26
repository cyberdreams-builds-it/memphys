@echo off
cd /d "%~dp0"
if not exist "data" mkdir "data"
".venv\Scripts\pythonw.exe" -u -m memphys.main --voice >> "data\memphys.log" 2>&1
