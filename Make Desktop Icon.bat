@echo off
title Carrier Mailer - put the icon on the desktop
cd /d "%~dp0"
rem Find Python the same way as "Start Carrier Mailer.bat".
set "PY="
for %%V in (314 313 312 311 310) do (
  if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
)
if not defined PY (
  where py >nul 2>nul && set "PY=py"
)
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo.
  echo Python is not installed on this computer.
  echo Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^),
  echo then double-click "Make Desktop Icon.bat" again.
  echo.
  pause
  exit /b 1
)
"%PY%" desktop_app.py --make-icon
echo.
pause
