@echo off
chcp 65001 >nul
cd /d "%~dp0"

where pythonw >nul 2>nul
if errorlevel 1 (
  echo Python topilmadi.
  pause
  exit /b 1
)

start "" pythonw "%~dp0control.pyw"
