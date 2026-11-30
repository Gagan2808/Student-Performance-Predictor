@echo off
REM Student Platform - start (Windows). Double-click to run.
setlocal EnableExtensions
cd /d "%~dp0"
title Student Platform
if not exist ".venv\Scripts\python.exe" (
  echo First run: running setup first ...
  call "%~dp0setup.bat" nopause
  if errorlevel 1 goto :fail
)
".venv\Scripts\python.exe" -m student_platform.launcher start %*
if errorlevel 1 goto :fail
echo.
echo The platform keeps running in the background. Close this window any time.
timeout /t 8 >nul
exit /b 0
:fail
echo.
echo [ERROR] Could not start. Run health-check.bat to find and fix the problem.
pause
exit /b 1
