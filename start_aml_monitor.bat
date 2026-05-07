@echo off
title AML Transaction Monitoring System

echo ============================================================
echo   AML Transaction Monitoring System
echo   Demo Financial Institution
echo ============================================================
echo.

set PROJECT=C:\Users\sebggi01\OneDrive - TMF Group\Desktop\TM Project
set PYTHONPATH=%PROJECT%
cd /d "%PROJECT%"

echo Checking Python installation...
python --version
if %errorlevel% neq 0 (
    echo ERROR: Python not found.
    pause & exit /b 1
)

echo Checking Streamlit...
streamlit --version
if %errorlevel% neq 0 (
    echo ERROR: Streamlit not found. Run: pip install streamlit
    pause & exit /b 1
)

echo.
echo [1/2] Running detection pipeline...
echo.
python "%PROJECT%\run2.py"
if %errorlevel% neq 0 (
    echo.
    echo ERROR: Pipeline failed. See error above.
    pause & exit /b 1
)

echo.
echo [2/2] Launching dashboard...
echo Dashboard opening in browser. Press Ctrl+C to stop.
echo.
streamlit run "%PROJECT%\app.py"

pause
