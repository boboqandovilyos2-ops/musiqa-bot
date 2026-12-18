@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo   Musicbot - kutubxonalarni o'rnatish
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo Python topilmadi. https://python.org dan o'rnating.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Virtual muhit yaratilmoqda...
  python -m venv .venv
  if errorlevel 1 goto error
)

set "PY=.venv\Scripts\python.exe"
"%PY%" -m pip install --upgrade pip
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto error

echo.
echo Tayyor! Endi start.bat faylini ishga tushiring.
pause
exit /b 0

:error
echo.
echo XATO: kutubxonalarni o'rnatib bo'lmadi.
pause
exit /b 1
