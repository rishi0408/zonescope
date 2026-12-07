@echo off
rem ZoneScope for Windows: double-click to start. Close this window (or press Ctrl+C) to stop.
cd /d "%~dp0"

set "PY=python"
where py >nul 2>nul
if %errorlevel%==0 set "PY=py -3"
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto nopython

if exist ".venv\Scripts\python.exe" goto run
echo First run: installing the packages ZoneScope needs. This takes about a minute.
%PY% -m venv .venv
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install -q --upgrade pip
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt
if errorlevel 1 goto failed

:run
start "" "http://127.0.0.1:8010"
".venv\Scripts\python.exe" -m app
goto end

:nopython
echo ZoneScope needs Python 3.10 or newer.
echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH",
echo then double-click start.bat again.
pause
goto end

:failed
rmdir /s /q .venv 2>nul
echo Setup failed. Check your internet connection and try again.
pause

:end
