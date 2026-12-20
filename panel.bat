@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PYW=%~dp0.venv\Scripts\pythonw.exe"
if exist "%PYW%" (
  start "" "%PYW%" "%~dp0control_panel.py"
  exit /b 0
)

where pythonw >nul 2>nul
if errorlevel 1 (
  echo Python topilmadi. Avval setup.bat ni ishga tushiring.
  pause
  exit /b 1
)

start "" pythonw "%~dp0control_panel.py"
