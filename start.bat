@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
set PY=python
where python >nul 2>nul || set PY=py
%PY% --version >nul 2>nul || goto nopython
%PY% server\server.py
echo.
echo Server stopped. Press any key to close.
pause >nul
exit /b
:nopython
echo Python 3 not found. Install it from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" during setup.
pause
