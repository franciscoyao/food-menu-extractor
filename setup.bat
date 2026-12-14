@echo off
REM Food Menu Extractor — first-time setup (Windows)
REM Double-click this file to install everything.

cd /d "%~dp0"

echo === Food Menu Extractor Setup ===
echo.

where python >nul 2>&1
if %ERRORLEVEL%==0 ( set PY=python & goto :found )
where python3 >nul 2>&1
if %ERRORLEVEL%==0 ( set PY=python3 & goto :found )
echo ERROR: Python not found.
echo Install from https://www.python.org/downloads/
echo Make sure to check "Add Python to PATH" during installation.
pause
exit /b 1

:found
echo Python found: & %PY% --version
echo.

echo --- Installing Python dependencies ---
%PY% -m pip install --upgrade pip
%PY% -m pip install -r requirements.txt

echo.
echo --- Installing Playwright browsers ---
%PY% -m playwright install chromium

echo.
echo === Setup complete! ===
echo Run "Start Food Extractor.bat" to launch the dashboard.
pause
