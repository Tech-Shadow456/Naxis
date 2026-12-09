@echo off
cd /d "%~dp0"
where python >nul 2>nul
if %errorlevel%==0 (
  python naxis_desktop.py
) else (
  where py >nul 2>nul
  if %errorlevel%==0 (
    py -3 naxis_desktop.py
  ) else (
    echo Python 3 is not installed. Get it free from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  )
)
pause
