@echo off
REM Food Menu Extractor — Windows launcher
REM Double-click this file to start the dashboard.

cd /d "%~dp0"

REM Try python, then python3
where python >nul 2>&1
if %ERRORLEVEL%==0 (
    python app.py
    goto :end
)
where python3 >nul 2>&1
if %ERRORLEVEL%==0 (
    python3 app.py
    goto :end
)

echo ERROR: Python not found. Install from https://www.python.org/downloads/
echo Make sure to check "Add Python to PATH" during installation.
pause
:end
