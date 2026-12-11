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

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo XATO: kutubxonalarni o'rnatib bo'lmadi.
  pause
  exit /b 1
)

echo.
echo Tayyor! Endi start.bat faylini ishga tushiring.
pause
