@echo off
setlocal
cd /d "%~dp0" || goto failed
set "TAG_PYTHON=.venv\Scripts\python.exe"

if not exist "%TAG_PYTHON%" goto setup_environment
"%TAG_PYTHON%" -m pip --version >nul 2>&1
if errorlevel 1 goto setup_environment
goto install_dependencies

:setup_environment
if not exist ".venv" goto create_environment
echo The existing Python environment is incomplete. Moving it aside and creating a fresh one.

:choose_backup_name
set "TAG_VENV_BACKUP=.venv-broken-%RANDOM%-%RANDOM%"
if exist "%TAG_VENV_BACKUP%" goto choose_backup_name
ren ".venv" "%TAG_VENV_BACKUP%" || goto failed

:create_environment
where py >nul 2>&1
if errorlevel 1 (
    python -m venv .venv || goto failed
) else (
    py -3 -m venv .venv || goto failed
)
"%TAG_PYTHON%" -m pip --version >nul 2>&1 || goto failed

:install_dependencies
"%TAG_PYTHON%" -c "import streamlit, requests, dotenv, psycopg, sqlglot" >nul 2>&1
if errorlevel 1 (
    "%TAG_PYTHON%" -m pip install -r requirements.txt || goto failed
)
"%TAG_PYTHON%" launch.py %*
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo Startup failed. Check the message above and see README.md.
pause
exit /b 1
