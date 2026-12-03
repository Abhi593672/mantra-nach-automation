@echo off
title Mantra Collection Automation
cd /d "%~dp0"

REM ---- find Python
set PY=
where py >nul 2>nul && set PY=py -3
if "%PY%"=="" where python >nul 2>nul && set PY=python
if "%PY%"=="" (
  echo.
  echo  Python is not installed on this PC.
  echo  Install Python 3.11 or 3.12 from https://www.python.org/downloads/
  echo  and TICK "Add python.exe to PATH" during installation. Then run this file again.
  echo.
  pause
  exit /b 1
)

REM ---- first run: create the environment and install the libraries (needs internet, 2-5 minutes)
if not exist ".venv\Scripts\python.exe" (
  echo Setting up for the first time, please wait...
  %PY% -m venv .venv || goto :err
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || goto :err

REM ---- open the browser after the server starts, then run the app
start "" cmd /c "timeout /t 6 >nul & start http://localhost:8501"
echo.
echo  The app is running at http://localhost:8501  (keep this window open)
echo.
".venv\Scripts\python.exe" -m streamlit run app.py --server.port 8501 --server.headless true
goto :end

:err
echo.
echo  Setup failed. Take a screenshot of this window and send it to Sigmoid Frogs.
echo.
:end
pause
