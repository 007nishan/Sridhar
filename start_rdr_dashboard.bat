@echo off
title RDR Dashboard - Starting Up
color 0A
cls

echo.
echo  ================================================
echo    RDR Dashboard Auto-Launcher
echo  ================================================
echo.

:: Change to the script's directory
cd /d "%~dp0"

:: ── Step 1: Python check ──────────────────────────
echo  [1/5] Checking for Python...
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo  [ERROR] Python not found. Please install Python from:
    echo          https://www.python.org/downloads/
    echo          Make sure to tick "Add Python to PATH" during install.
    pause
    exit /b 1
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

:: ── ngrok: expose Flask for Power Automate testing ──
echo.
echo  [ngrok] Starting ngrok tunnel...
set "NGROK_EXE=%LOCALAPPDATA%\ngrok\ngrok.exe"
start "ngrok tunnel" "%NGROK_EXE%" http --domain=banister-untwist-earache.ngrok-free.dev 5000
timeout /t 4 /nobreak >nul
echo.
echo  ================================================
echo    ngrok tunnel started (permanent domain):
echo    https://banister-untwist-earache.ngrok-free.dev
echo.
echo    Power Automate endpoint:
echo    https://banister-untwist-earache.ngrok-free.dev/api/bot/ingest-upload
echo  ================================================
echo.
echo https://banister-untwist-earache.ngrok-free.dev > ngrok_url.txt
echo  [ngrok] URL saved to ngrok_url.txt

:: ── Launch Flask ──────────────────────────────────
echo.
echo  ================================================
echo    Launching RDR Dashboard on http://127.0.0.1:5000
echo    Do NOT close this window while using the app.
echo  ================================================
echo.

start /min "" cmd /c "timeout /t 3 /nobreak >nul && start http://127.0.0.1:5000"

python run.py

echo.
echo  RDR Dashboard has stopped.
taskkill /f /im ngrok.exe >nul 2>&1
pause
