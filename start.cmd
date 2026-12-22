@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if not exist ".venv\Scripts\python.exe" (
  where uv >nul 2>&1
  if errorlevel 1 (
    python -m venv .venv
    if errorlevel 1 goto fail
  ) else (
    uv venv --python 3.12 .venv
    if errorlevel 1 goto fail
  )
)
".venv\Scripts\python.exe" -c "import uvicorn,fastapi,pydantic,pytest,httpx" >nul 2>&1
if errorlevel 1 (
  where uv >nul 2>&1
  if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r requirements-dev.txt
  ) else (
    uv pip install --python .venv\Scripts\python.exe -r requirements-dev.txt
  )
  if errorlevel 1 goto fail
)
if /I "%~1"=="test" (
  ".venv\Scripts\python.exe" -m pytest -q
  if errorlevel 1 goto fail
  ".venv\Scripts\python.exe" eval\acceptance_http.py
  if errorlevel 1 goto fail
  exit /b 0
)
set "APP=retail.api:app"
if /I "%~1"=="local" set "APP=retail.local:app"
echo Open http://127.0.0.1:8011/ after startup. Press Ctrl+C to stop.
".venv\Scripts\python.exe" -m uvicorn %APP% --host 127.0.0.1 --port 8011 --no-access-log
exit /b %errorlevel%
:fail
echo Setup or test failed. See README.md for details.
exit /b 1
