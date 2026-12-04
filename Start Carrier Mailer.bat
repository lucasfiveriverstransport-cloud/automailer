@echo off
title Carrier Mailer - keep this window open while you use it
cd /d "%~dp0"
rem Find Python: the usual install folder first, then the "py" launcher, then "python".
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
  echo then double-click "Start Carrier Mailer.bat" again.
  echo.
  pause
  exit /b 1
)
"%PY%" web_app.py
if errorlevel 1 (
  echo.
  echo Carrier Mailer could not start. Take a screenshot of this window for help.
  pause
)
