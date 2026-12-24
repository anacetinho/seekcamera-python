@echo off
setlocal
cd /d "%~dp0"

set "PYW="
if exist ".venv\Scripts\pythonw.exe" set "PYW=.venv\Scripts\pythonw.exe"
if not defined PYW (
  for /f "delims=" %%I in ('where pythonw.exe 2^>nul') do (
    if not defined PYW set "PYW=%%I"
  )
)

if not defined PYW (
  echo Python 3.10 or newer with Tkinter is required.
  echo Install Python for Windows from https://www.python.org/downloads/windows/
  echo Then run:  python -m pip install -r requirements-app.txt
  pause
  exit /b 1
)

start "" "%PYW%" -m seekthermal_app %*
endlocal
