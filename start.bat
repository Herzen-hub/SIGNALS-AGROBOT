@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title AgroBotics Mango Sorter

echo ============================================================
echo   AgroBotics Mango Sorter - Starting Up
echo ============================================================
echo.

if exist ".venv\Scripts\python.exe" goto :check_packages

echo [Setup] First-time setup: checking for Python 3.10+...
set "PY_EXE="
set "PY_ARGS="

call :try_py_launcher
if defined PY_EXE goto :create_venv

call :try_python_exe "python"
if defined PY_EXE goto :create_venv

for /d %%D in ("%LocalAppData%\Programs\Python\Python3*") do (
    if not defined PY_EXE if exist "%%~D\python.exe" call :try_python_exe "%%~D\python.exe"
)
if defined PY_EXE goto :create_venv

for /d %%D in ("%ProgramFiles%\Python3*" "C:\Python3*") do (
    if not defined PY_EXE if exist "%%~D\python.exe" call :try_python_exe "%%~D\python.exe"
)
if defined PY_EXE goto :create_venv

echo.
echo [ERROR] Python 3.10+ was not found on this PC.
echo   1. Download Python from: https://www.python.org/downloads/
echo   2. Check "Add python.exe to PATH" on the first screen of the installer.
echo   3. Double-click start.bat again.
echo.
if /i not "%~1"=="--setup-only" pause
exit /b 1

:create_venv
echo [Setup] Found Python: "%PY_EXE%" %PY_ARGS%
echo [Setup] Creating private Python environment (.venv)...
"%PY_EXE%" %PY_ARGS% -m venv .venv
if errorlevel 1 (
    echo [ERROR] Could not create .venv virtual environment.
    if /i not "%~1"=="--setup-only" pause
    exit /b 1
)

:check_packages
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, numpy, cv2, dotenv, websockets" >nul 2>&1
if not errorlevel 1 goto :check_env

echo [Setup] Installing AgroBotics packages (this takes 1-2 minutes once)...
".venv\Scripts\python.exe" -m pip install --only-binary :all: fastapi "uvicorn[standard]" numpy opencv-python-headless python-dotenv websockets pytest httpx
if not errorlevel 1 goto :packages_ok

echo [Setup] Retrying package install without binary-only restriction...
".venv\Scripts\python.exe" -m pip install fastapi "uvicorn[standard]" numpy opencv-python-headless python-dotenv websockets pytest httpx
if errorlevel 1 (
    echo [ERROR] Package installation failed. Check your internet connection and try again.
    if /i not "%~1"=="--setup-only" pause
    exit /b 1
)

:packages_ok
echo [Setup] Dependencies installed!
echo.

:check_env
if exist ".env" goto :check_placeholder

echo [Setup] Creating your personal .env settings file...
if not exist ".env.example" (
    echo [ERROR] Missing .env.example template in this folder.
    if /i not "%~1"=="--setup-only" pause
    exit /b 1
)
copy /Y ".env.example" ".env" >nul
".venv\Scripts\python.exe" -c "import secrets; from pathlib import Path; p=Path('.env'); t=p.read_text(encoding='utf-8').replace('replace-with-random-32-byte-hex', secrets.token_hex(32)); p.write_text(t, encoding='utf-8')"
if /i "%~1"=="--setup-only" goto :setup_done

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

:check_placeholder
if /i "%~1"=="--setup-only" goto :setup_done
findstr /C:"AGROBOT_ADMIN_PASSWORD=replace-with-strong-password" ".env" >nul 2>&1
if not errorlevel 1 (
    echo [Notice] Your .env file still has the placeholder password.
    echo          Edit AGROBOT_ADMIN_PASSWORD in .env and restart start.bat if login fails.
    echo.
)

REM Open the web app in the default browser once the server is listening
start "" /B cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:8000"

REM Start the AgroBotics FastAPI server
".venv\Scripts\python.exe" -m backend.app
set "EXIT_CODE=%ERRORLEVEL%"
if "%EXIT_CODE%"=="0" exit /b 0
echo.
echo [ERROR] AgroBotics server stopped unexpectedly (code %EXIT_CODE%).
pause
exit /b %EXIT_CODE%

:setup_done
echo [Setup] Setup check complete.
exit /b 0

:try_py_launcher
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if errorlevel 1 exit /b 1
set "PY_EXE=py"
set "PY_ARGS=-3"
exit /b 0

:try_python_exe
"%~1" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if errorlevel 1 exit /b 1
set "PY_EXE=%~1"
set "PY_ARGS="
exit /b 0
