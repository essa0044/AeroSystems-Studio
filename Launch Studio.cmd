@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -3.12 -m venv .venv || goto :failed
)
".venv\Scripts\python.exe" -c "import PySide6.QtWidgets, jsbsim" 2>nul
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install --timeout 90 -r requirements.txt || goto :failed
)
".venv\Scripts\python.exe" -m aerostudio %*
if errorlevel 1 goto :failed
exit /b 0

:failed
echo.
echo Studio could not start. Check the message above and confirm Python 3.12 is installed.
pause
exit /b 1
