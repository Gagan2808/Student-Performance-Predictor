@echo off
REM Student Platform - restart (Windows).
setlocal EnableExtensions
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  call "%~dp0start.bat"
  exit /b %errorlevel%
)
".venv\Scripts\python.exe" -m student_platform.launcher restart %*
if errorlevel 1 (
  echo [ERROR] Restart failed. Run health-check.bat.
  pause
  exit /b 1
)
timeout /t 5 >nul
exit /b 0
