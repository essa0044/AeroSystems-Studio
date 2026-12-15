@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" >nul 2>&1 || goto :directory_failed
if not exist "requirements.txt" goto :source_failed

if not exist ".venv\Scripts\pythonw.exe" goto :create_environment
".venv\Scripts\python.exe" -I -c "import struct, sys; from pathlib import Path; sys.exit(not (sys.version_info[:2] == (3, 12) and struct.calcsize('P') == 8 and Path(sys.prefix).resolve() == Path('.venv').resolve()))" >nul 2>&1
if errorlevel 1 goto :create_environment
goto :dependencies

:create_environment
py -3.12-64 -I -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))" >nul 2>&1
if errorlevel 1 goto :python_failed
if not exist ".venv" goto :create

:backup_name
set "STUDIO_VENV_BACKUP=.venv.backup-%RANDOM%-%RANDOM%"
if exist "%STUDIO_VENV_BACKUP%" goto :backup_name
ren ".venv" "%STUDIO_VENV_BACKUP%" || goto :environment_failed
echo Preserved the unusable environment as "%STUDIO_VENV_BACKUP%".

:create
py -3.12-64 -I -m venv .venv || goto :environment_failed
if not exist ".venv\Scripts\pythonw.exe" goto :environment_failed

:dependencies
".venv\Scripts\python.exe" -I -c "import PySide6.QtWidgets, jsbsim, numpy" >nul 2>&1
if not errorlevel 1 goto :launch
".venv\Scripts\python.exe" -I -m pip install --timeout 15 --retries 1 -r requirements.txt
if errorlevel 1 goto :install_failed
".venv\Scripts\python.exe" -I -c "import PySide6.QtWidgets, jsbsim, numpy"
if errorlevel 1 goto :imports_failed

:launch
".venv\Scripts\python.exe" -m aerostudio --help >nul
if errorlevel 1 goto :launch_failed
start "" ".venv\Scripts\pythonw.exe" -m aerostudio %*
if errorlevel 1 goto :launch_failed
popd
exit /b 0

:source_failed
echo Studio could not find the source folder or requirements.txt. Keep this launcher with the full checkout.
goto :failed

:directory_failed
echo Studio could not open the launcher folder. Check its location and permissions.
pause
exit /b 1

:python_failed
echo The Windows Python launcher could not start 64-bit Python 3.12. Install it with the Python launcher and try again.
goto :failed

:environment_failed
echo Studio could not create or move its local .venv. Check permissions, close programs using .venv, or try a shorter checkout path.
goto :failed

:install_failed
echo Dependency installation failed. See pip's error above and check your package index, internet connection, or proxy settings.
goto :failed

:imports_failed
echo Dependencies were installed, but one could not be imported. See the Python error above.
goto :failed

:launch_failed
echo Studio could not launch. See the startup error above or run ".venv\Scripts\python.exe" -m aerostudio from this folder.

:failed
popd
pause
exit /b 1
