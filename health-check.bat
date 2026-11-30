@echo off
REM Student System Doctor (Windows): checks everything, repairs safe problems,
REM asks before risky repairs, re-tests, and prints a report.
setlocal EnableExtensions
cd /d "%~dp0"
title Student System Doctor
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo [WARNING] The project is not set up yet ^(.venv missing^). Running setup.bat first ...
  call "%~dp0setup.bat" nopause
  if errorlevel 1 goto :end
)
"%PY%" -m student_platform.doctor --fix %*
:end
echo.
echo Reports are saved in the reports\doctor folder.
pause
