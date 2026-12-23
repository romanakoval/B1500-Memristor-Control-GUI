@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ============================================================
echo B1500 GUI - Python environment setup
echo ============================================================
echo.

set "PY_CMD="

rem Prefer an already installed CPython. The program does NOT require exactly 3.11/3.12.
rem Try the Windows Python launcher first, then ordinary PATH commands.
where py >nul 2>&1
if not errorlevel 1 (
    for %%V in (3.13 3.12 3.11 3.10 3.9) do (
        if not defined PY_CMD (
            py -%%V -c "import sys,struct; assert sys.version_info >= (3,9); assert struct.calcsize('P')*8 == 64" >nul 2>&1
            if not errorlevel 1 set "PY_CMD=py -%%V"
        )
    )
    if not defined PY_CMD (
        py -c "import sys,struct; assert sys.version_info >= (3,9); assert struct.calcsize('P')*8 == 64" >nul 2>&1
        if not errorlevel 1 set "PY_CMD=py"
    )
)

if not defined PY_CMD (
    where python >nul 2>&1
    if not errorlevel 1 (
        python -c "import sys,struct; assert sys.version_info >= (3,9); assert struct.calcsize('P')*8 == 64" >nul 2>&1
        if not errorlevel 1 set "PY_CMD=python"
    )
)

if not defined PY_CMD (
    where python3 >nul 2>&1
    if not errorlevel 1 (
        python3 -c "import sys,struct; assert sys.version_info >= (3,9); assert struct.calcsize('P')*8 == 64" >nul 2>&1
        if not errorlevel 1 set "PY_CMD=python3"
    )
)

if not defined PY_CMD (
    echo ERROR: No usable 64-bit Python 3.9+ interpreter was found from this Command Prompt.
    echo.
    echo This does NOT prove that Python is absent from the PC. The program may previously
    echo have been run from Anaconda, Spyder, VS Code, a private virtual environment, or a
    echo Python installation that is not on PATH.
    echo.
    echo Try these commands in Command Prompt to see what Windows can find:
    echo     py --list
    echo     where python
    echo     python --version
    echo     where conda
    echo.
    echo If you already know the Python executable used previously, create the environment
    echo manually with:
    echo     "C:\path\to\python.exe" -m venv .venv
    echo     .venv\Scripts\python.exe -m pip install -r requirements.txt
    echo.
    echo Otherwise install 64-bit CPython 3.11, 3.12, or 3.13 from python.org.
    pause
    exit /b 1
)

echo Using Python interpreter:
%PY_CMD% -c "import sys,struct; print('  executable :', sys.executable); print('  version    :', sys.version.split()[0]); print('  architecture:', struct.calcsize('P')*8, 'bit')"
echo.

if not exist .venv\Scripts\python.exe (
    echo Creating virtual environment in .venv ...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo.
        echo ERROR: The selected Python could not create the virtual environment.
        echo Ensure its standard library venv component is installed.
        pause
        exit /b 1
    )
) else (
    echo Existing .venv found; reusing it.
)

echo.
echo Installing/updating Python packages...
.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto :pipfail
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto :pipfail

echo.
echo Python packages installed.
echo Running environment check...
.venv\Scripts\python.exe check_setup.py
set "CHECK_RESULT=%ERRORLEVEL%"

echo.
echo IMPORTANT: Keysight IO Libraries Suite and the Keysight B1530A WGFMU
echo Instrument Library are separate Windows/Keysight installations and are
echo NOT installed or modified by this batch file.
echo.
if not "%CHECK_RESULT%"=="0" (
    echo Setup completed, but check_setup.py reported one or more problems.
    echo Read the individual [FAIL] lines above; an existing instrument PC may have
    echo vendor software installed in a location that needs separate DLL-path handling.
) else (
    echo Setup and software checks completed successfully.
)
pause
exit /b %CHECK_RESULT%

:pipfail
echo.
echo ERROR: Python package installation failed.
echo See the pip error above for the package that failed.
pause
exit /b 1
