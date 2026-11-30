@echo off
REM ==========================================================================
REM  Student Platform - one-time setup (Windows). Double-click to run.
REM  Creates .venv, installs packages, creates .env, the database and the model.
REM ==========================================================================
setlocal EnableExtensions
cd /d "%~dp0"
title Student Platform - Setup
echo.
echo  Student Platform - setup
echo  Project folder: %CD%
echo.

set "PYEXE="
where py >nul 2>&1
if not errorlevel 1 set "PYEXE=py -3"
if not defined PYEXE (
  where python >nul 2>&1
  if not errorlevel 1 set "PYEXE=python"
)
if not defined PYEXE goto :nopython
%PYEXE% -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if errorlevel 1 goto :oldpython

if exist ".venv\Scripts\python.exe" goto :haveenv
echo [1/5] Creating virtual environment in .venv ...
%PYEXE% -m venv .venv
if errorlevel 1 goto :fail
:haveenv
set "VPY=%CD%\.venv\Scripts\python.exe"

echo [2/5] Upgrading pip ...
"%VPY%" -m pip install --upgrade pip --disable-pip-version-check -q
if errorlevel 1 goto :fail

echo [3/5] Installing packages - this can take a few minutes the first time ...
"%VPY%" -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 goto :fail
"%VPY%" -m pip install -e . --no-deps --disable-pip-version-check -q
if errorlevel 1 goto :fail

echo [4/5] Preparing configuration, database and prediction model ...
"%VPY%" -m student_platform.cli init
if errorlevel 1 goto :fail

echo [5/5] Administrator account ...
"%VPY%" -m student_platform.cli ensure-admin
if errorlevel 1 goto :fail

echo.
echo  [HEALTHY] Setup complete. Double-click start.bat to open the platform.
echo.
if /i not "%~1"=="nopause" pause
exit /b 0

:nopython
echo [ERROR] Python was not found.
echo         Install Python 3.12 from https://www.python.org/downloads/
echo         and tick "Add python.exe to PATH" during installation. Then run setup.bat again.
goto :end_fail
:oldpython
echo [ERROR] Python 3.10 or newer is required. Install Python 3.12 from https://www.python.org/downloads/
goto :end_fail
:fail
echo.
echo [ERROR] Setup did not finish. Read the messages above.
echo         Common causes: no internet connection, or antivirus blocking pip.
echo         Then run health-check.bat for a full diagnosis.
:end_fail
if /i not "%~1"=="nopause" pause
exit /b 1
