@echo off
setlocal
cd /d "%~dp0"
title Tableau Migration Accelerator - Dashboard

if not exist "app\results_app.py" (
  echo ERROR: Dashboard entry point app\results_app.py not found.
  goto :error
)
where python >nul 2>&1
if errorlevel 1 (
  echo ERROR: Python not found. Install Python and run SETUP_WINDOWS.bat.
  goto :error
)
python -c "import streamlit, pandas, openpyxl" >nul 2>&1
if errorlevel 1 (
  echo ERROR: Dashboard packages missing. Run SETUP_WINDOWS.bat first.
  goto :error
)

echo.
echo Starting Tableau Migration Accelerator...
echo Browser address: http://localhost:8501
echo Keep this window open while using the dashboard.
echo Stop the application with Ctrl+C.
echo.
python -m streamlit run app/results_app.py --server.address 127.0.0.1 --server.port 8501
if errorlevel 1 goto :error
exit /b 0

:error
echo.
echo Launch failed. Check the messages above.
pause
exit /b 1
