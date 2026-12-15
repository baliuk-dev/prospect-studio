@echo off
rem Start PROSPECT STUDIO in the background (for the Windows Startup folder).
rem Same steps as run.bat, but no pause and all output goes to a log file.
cd /d "%~dp0"

rem Python writes the log in UTF-8 (Ukrainian text, emoji in business names).
set PYTHONIOENCODING=utf-8
set LOG=storage\logs\background.log
if not exist "storage\logs" mkdir "storage\logs"

rem The log is started over at every launch so it does not grow forever.
echo %date% %time% Starting PROSPECT STUDIO in the background > "%LOG%"

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found. See run.bat. >> "%LOG%"
    exit /b 1
)

if not exist ".env" copy ".env.example" ".env" >nul

echo Applying database migrations... >> "%LOG%"
".venv\Scripts\python.exe" -m alembic upgrade head >> "%LOG%" 2>&1
if errorlevel 1 (
    echo Migration failed. >> "%LOG%"
    exit /b 1
)

".venv\Scripts\python.exe" -m app >> "%LOG%" 2>&1
echo %date% %time% PROSPECT STUDIO stopped, exit code %errorlevel% >> "%LOG%"
