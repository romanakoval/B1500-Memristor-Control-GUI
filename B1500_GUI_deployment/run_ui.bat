@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    echo Python environment not found. Run setup_windows.bat first.
    pause
    exit /b 1
)
.venv\Scripts\python.exe "UI_v6.15_REDUCED.py"
if errorlevel 1 (
    echo.
    echo The GUI exited with an error. Run check_setup.bat for diagnostics.
    pause
)
