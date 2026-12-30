@echo off
rem Step 2: build the tables from the files already downloaded.
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONDONTWRITEBYTECODE=1
set "VIRTUAL_ENV="
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\judgment-scraper\venv\Scripts\python.exe"
if not exist "%PY%" goto notinstalled
"%PY%" -m judgment_scraper structure
goto end

:notinstalled
echo Run run_scraper.bat first.

:end
pause
