@echo off
rem Step 1: download. The first run also installs what is needed.
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONDONTWRITEBYTECODE=1
set "VIRTUAL_ENV="
cd /d "%~dp0"
set "VENV=%LOCALAPPDATA%\judgment-scraper\venv"
set "PY=%VENV%\Scripts\python.exe"
if not exist config.yaml copy config.example.yaml config.yaml >nul

rem install on the first run, and again when an update changes requirements.txt
fc /b requirements.txt "%VENV%\requirements.txt" >nul 2>nul
if not errorlevel 1 if exist "%PY%" goto run

set "BASE="
for %%C in ("py -3.12" "py -3.13" "py -3.11" "py -3" "python") do call :try %%C
if not defined BASE goto nopython
echo Installing packages into %VENV% (a few minutes the first time)
if not exist "%PY%" %BASE% -m venv "%VENV%"
if not exist "%PY%" goto failed
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto failed
copy /y requirements.txt "%VENV%\requirements.txt" >nul

:run
"%PY%" -m judgment_scraper download
goto end

:try
if defined BASE exit /b
%~1 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if not errorlevel 1 set "BASE=%~1"
exit /b

:nopython
echo Python 3.10 or newer is required: https://www.python.org/downloads/
goto end

:failed
echo Installation failed.

:end
pause
