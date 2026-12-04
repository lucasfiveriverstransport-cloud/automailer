@echo off
title Carrier Mailer - keep this window open while you use it
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
if not exist "%PY%" set "PY=py"
"%PY%" web_app.py
if errorlevel 1 (
  echo.
  echo Carrier Mailer could not start. Take a screenshot of this window for help.
  pause
)
