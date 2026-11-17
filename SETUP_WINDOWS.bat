@echo off
setlocal
cd /d "%~dp0"
title Tableau Migration Accelerator - Setup

echo ==================================================
echo Tableau Migration Accelerator - One-Time Setup
echo ==================================================
echo This setup uses your existing Python installation.
echo It does NOT create a virtual environment.
echo.

if not exist "requirements.txt" (
  echo ERROR: requirements.txt not found. Run from the extracted project folder.
  goto :error
)
if not exist "app\results_app.py" (
  echo ERROR: app\results_app.py not found.
  goto :error
)

where python >nul 2>&1
if errorlevel 1 (
  echo ERROR: Python was not found in PATH.
  echo Install Python 3.13 or use an existing compatible Python installation.
  goto :error
)

python --version
python -m pip --version >nul 2>&1
if errorlevel 1 (
  echo ERROR: pip is not available for this Python installation.
  goto :error
)

echo.
echo Installing project and dashboard dependencies...
python -m pip install -r requirements.txt streamlit pandas openpyxl
if errorlevel 1 (
  echo ERROR: Package installation failed. Review the message above.
  goto :error
)

echo.
echo Setup successful. Double-click START_ACCELERATOR.bat to launch.
pause
exit /b 0

:error
echo.
echo Setup did not complete.
pause
exit /b 1
