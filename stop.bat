@echo off
REM Student Platform - stop (Windows).
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Student Platform is not installed yet - nothing to stop.
  timeout /t 5 >nul
  exit /b 0
)
".venv\Scripts\python.exe" -m student_platform.launcher stop
if errorlevel 1 (pause & exit /b 1)
timeout /t 3 >nul
exit /b 0
