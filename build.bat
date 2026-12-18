@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto :setup
if not exist "bin\stockfish.exe" goto :setup

".venv\Scripts\python.exe" -m pip install "pyinstaller>=6.22" || goto :failed
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --windowed --onedir --name "Chess Overlay" ^
  --icon icon.ico --add-data "default_pieces.npz;." --add-data "icon.ico;." ^
  --add-binary "bin\stockfish.exe;bin" overlay.py || goto :failed

echo.
echo Done. The app is in "dist\Chess Overlay".
pause
exit /b 0

:setup
echo Run setup.bat first.
pause
exit /b 1

:failed
echo.
echo Build failed. Read the message above.
pause
exit /b 1
