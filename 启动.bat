@echo off
cd /d "%~dp0"

echo.
echo ================================================
echo   JingYing TouShi Agent v4
echo ================================================
echo.

:: Find Python - try commands first
python --version >nul 2>&1
if %errorlevel% equ 0 (set PYTHON=python & goto :found)

python3 --version >nul 2>&1
if %errorlevel% equ 0 (set PYTHON=python3 & goto :found)

py --version >nul 2>&1
if %errorlevel% equ 0 (set PYTHON=py & goto :found)

:: Try common paths
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
    set "PYTHON=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    goto :found
)
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
    set "PYTHON=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    goto :found
)
if exist "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" (
    set "PYTHON=%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
    goto :found
)
if exist "C:\Python312\python.exe" (
    set "PYTHON=C:\Python312\python.exe"
    goto :found
)
if exist "C:\Python311\python.exe" (
    set "PYTHON=C:\Python311\python.exe"
    goto :found
)
if exist "C:\Python310\python.exe" (
    set "PYTHON=C:\Python310\python.exe"
    goto :found
)

echo [ERROR] Python 3.10+ not found.
echo Please install from: https://www.python.org/downloads/
echo.
pause
exit /b 1

:found
echo [OK] Python found.
%PYTHON% --version

echo.
echo [1/2] Installing dependencies...
%PYTHON% -m pip install -r requirements.txt -q --disable-pip-version-check 2>nul

echo [2/2] Starting server at http://127.0.0.1:8765
echo Press Ctrl+C to stop.
echo.

%PYTHON% launcher.py

pause
