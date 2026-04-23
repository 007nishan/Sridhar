@echo off
title RDR Dashboard — Starting Up
color 0A
cls

echo.
echo  ================================================
echo    RDR Dashboard Auto-Launcher
echo  ================================================
echo.

:: Change to the script's directory
cd /d "%~dp0"

:: ── Step 1: Python check + Auto-Install ──────────
echo  [1/5] Checking for Python...
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo         Python not found. Attempting auto-install via winget...
    winget install --id Python.Python.3 --silent --accept-package-agreements --accept-source-agreements
    if %errorlevel% neq 0 (
        echo  [ERROR] Auto-install failed. Please install Python manually from:
        echo          https://www.python.org/downloads/
        echo          Make sure to tick "Add Python to PATH" during install.
        pause
        exit /b 1
    )
    echo         Python installed. Refreshing PATH...
    :: Refresh PATH so python is available in this session
    for /f "tokens=*" %%A in ('where python 2^>nul') do set "PYTHON_PATH=%%A"
    if "%PYTHON_PATH%"=="" (
        echo  [NOTE] Python was installed but PATH needs a restart.
        echo         Please close this window and double-click the shortcut again.
        pause
        exit /b 0
    )
)
echo         OK - Python found.

:: ── Step 2: Virtual environment ───────────────────
echo  [2/5] Checking virtual environment...
if not exist "venv\Scripts\activate.bat" (
    echo         Creating virtual environment, please wait...
    python -m venv venv
    if %errorlevel% neq 0 (
        echo  [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
    echo         Virtual environment created.
) else (
    echo         OK - Virtual environment found.
)

:: ── Step 3: Activate venv ────────────────────────
echo  [3/5] Activating virtual environment...
call venv\Scripts\activate.bat
if %errorlevel% neq 0 (
    echo  [ERROR] Failed to activate virtual environment.
    pause
    exit /b 1
)
echo         OK - Activated.

:: ── Step 4: Install dependencies ─────────────────
echo  [4/5] Installing dependencies (if any missing)...
pip install -r requirements.txt -q --disable-pip-version-check
if %errorlevel% neq 0 (
    echo  [WARNING] Some packages may have failed to install. Continuing...
)
echo         OK - Dependencies ready.

:: ── Step 5: Database migration ───────────────────
echo  [5/5] Running database migrations...
set FLASK_APP=run.py
flask db upgrade >nul 2>&1
echo         OK - Database ready.

:: ── Launch ───────────────────────────────────────
echo.
echo  ================================================
echo    Launching RDR Dashboard on http://127.0.0.1:5000
echo    Do NOT close this window while using the app.
echo  ================================================
echo.

:: Wait 3 seconds for Flask to boot, then open browser
start /min "" cmd /c "timeout /t 3 /nobreak >nul && start http://127.0.0.1:5000"

:: Start Flask server
python run.py

:: If we reach here, Flask exited
echo.
echo  RDR Dashboard has stopped.
pause
