@echo off
cd /d "%~dp0"
set "PY="

rem Try each candidate by really running it (the Microsoft Store "python" stub exists but does nothing).
call :try py
if not defined PY call :try python
if not defined PY call :try python3
if not defined PY (
  for /d %%D in ("%LocalAppData%\Python\*") do if not defined PY call :try "%%D\python.exe"
)
if not defined PY (
  for %%V in (315 314 313 312 311 310 39) do (
    if not defined PY call :try "%LocalAppData%\Programs\Python\Python%%V\python.exe"
    if not defined PY call :try "C:\Program Files\Python%%V\python.exe"
    if not defined PY call :try "C:\Python%%V\python.exe"
  )
)

if not defined PY (
  echo.
  echo Python was not found on this PC.
  echo Open the Start menu, type: Python install manager , open it and install Python,
  echo then close this window and double-click run.bat again.
  pause
  exit /b 1
)

echo Python found: %PY%
%PY% --version
echo Checking for updates...
%PY% update.py
%PY% -m pip install -q -r requirements.txt
echo.
echo Starting the server. Open in your browser: http://127.0.0.1:8000
echo (Keep this black window open while you use the dashboard.)
start "" http://127.0.0.1:8000
%PY% -m uvicorn app:app
pause
exit /b 0

:try
"%~1" -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>nul
if not errorlevel 1 set PY="%~1"
goto :eof
