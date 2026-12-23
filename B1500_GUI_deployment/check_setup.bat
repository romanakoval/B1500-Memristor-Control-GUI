@echo off
setlocal
cd /d "%~dp0"
if exist .venv\Scripts\python.exe (
    .venv\Scripts\python.exe check_setup.py
) else (
    python check_setup.py
)
pause
