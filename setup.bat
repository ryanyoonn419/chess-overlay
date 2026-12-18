@echo off
setlocal
cd /d "%~dp0"
echo.
echo === Chess overlay setup ===
echo.

set PY=
where py >nul 2>nul && set PY=py -3
if "%PY%"=="" (where python >nul 2>nul && set PY=python)
if "%PY%"=="" (
  echo Python is not installed. Get Python 3.10 or newer from https://www.python.org/downloads/
  echo During install, tick "Add python.exe to PATH". Then run this file again.
  pause
  exit /b 1
)

if not exist .venv (
  echo Creating a private Python environment...
  %PY% -m venv .venv || goto :failed
)
echo Installing libraries (chess, mss, numpy, PyQt6)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :failed

if exist "bin\stockfish.exe" (
  echo Stockfish is already here.
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File install_stockfish.ps1 || goto :failed
)

echo.
echo Done. Double-click run.bat to start the overlay.
pause
exit /b 0

:failed
echo.
echo Setup failed. Read the message above.
pause
exit /b 1
