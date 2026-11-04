@echo off
setlocal
cd /d "%~dp0"
py -3 -c "import PySide6" >nul 2>nul
if errorlevel 1 (
  echo PySide6 is not installed.
  echo Install the project requirements with: py -3 -m pip install -r requirements.txt
  pause
  exit /b 1
)
py -3 app\qt_main.py
if errorlevel 1 pause
