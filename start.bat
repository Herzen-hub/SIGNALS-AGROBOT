@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title AgroBotics Mango Sorter

echo ============================================================
echo   AgroBotics Mango Sorter — Starting Up
echo ============================================================
echo.

REM 1. Ensure virtual environment and dependencies exist
if not exist ".venv\Scripts\python.exe" (
    echo [Setup] First-time setup: checking for Python 3...
    set "PY_CMD="
    where python >nul 2>&1 && set "PY_CMD=python"
    if not defined PY_CMD (
        where py >nul 2>&1 && set "PY_CMD=py -3"
    )
    if not defined PY_CMD (
        echo.
        echo [ERROR] Python 3.11+ was not found on this PC.
        echo   1. Download Python from: https://www.python.org/downloads/
        echo   2. Check "Add python.exe to PATH" on the first screen of the installer.
        echo   3. Double-click start.bat again.
        echo.
        pause
        exit /b 1
    )

    echo [Setup] Creating private Python environment ^(.venv^)...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Could not create .venv virtual environment.
        pause
        exit /b 1
    )

    echo [Setup] Installing AgroBotics packages ^(this takes 1-2 minutes once^)...
    ".venv\Scripts\python.exe" -m pip install --only-binary :all: fastapi "uvicorn[standard]" numpy opencv-python-headless python-dotenv websockets pytest httpx
    if errorlevel 1 (
        echo [Setup] Retrying package install without binary-only restriction...
        ".venv\Scripts\python.exe" -m pip install fastapi "uvicorn[standard]" numpy opencv-python-headless python-dotenv websockets pytest httpx
        if errorlevel 1 (
            echo [ERROR] Package installation failed. Check your internet connection and try again.
            pause
            exit /b 1
        )
    )
    echo [Setup] Dependencies installed!
    echo.
)

REM 2. Ensure .env exists and has a real secret key & operator password
if not exist ".env" (
    echo [Setup] Creating your personal .env settings file...
    copy /Y ".env.example" ".env" >nul
    ".venv\Scripts\python.exe" -c "import secrets; from pathlib import Path; p=Path('.env'); t=p.read_text(encoding='utf-8').replace('replace-with-random-32-byte-hex', secrets.token_hex(32)); p.write_text(t, encoding='utf-8')"
    echo.
    echo ============================================================
    echo   ONE-TIME LOGIN SETUP
    echo   Notepad will now open your .env file.
    echo   1. Find AGROBOT_ADMIN_PASSWORD=replace-with-strong-password
    echo   2. Replace "replace-with-strong-password" with your own password
    echo   3. Press Ctrl+S to save, then close Notepad to continue
    echo ============================================================
    echo.
    notepad ".env"
)

findstr /C:"AGROBOT_ADMIN_PASSWORD=replace-with-strong-password" ".env" >nul 2>&1
if not errorlevel 1 (
    echo [Notice] Your .env file still has the placeholder password.
    echo          Edit AGROBOT_ADMIN_PASSWORD in .env and restart start.bat if login fails.
    echo.
)

REM 3. Open the web app in the default browser once the server is listening
start "" /B cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:8000"

REM 4. Start the AgroBotics FastAPI server
".venv\Scripts\python.exe" -m backend.app
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo [ERROR] AgroBotics server stopped unexpectedly ^(code %EXIT_CODE%^).
    pause
)
endlocal
