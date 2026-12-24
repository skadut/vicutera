@echo off
cd /d "%~dp0"
if not exist .venv\ready.txt (
  echo First start: installing. This needs internet once.
  where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
  if errorlevel 1 (
    echo Python was not found. Install Python 3.12 from python.org, then run this again.
    pause
    exit /b 1
  )
  .venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt
  if errorlevel 1 (
    echo Installation failed. Read the message above.
    pause
    exit /b 1
  )
  echo ok> .venv\ready.txt
)
.venv\Scripts\python.exe app.py %*
if errorlevel 1 pause
