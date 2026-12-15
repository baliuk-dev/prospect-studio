@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found. Run these commands first:
    echo   python -m venv .venv
    echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)

if not exist ".env" copy ".env.example" ".env" >nul

echo Applying database migrations...
".venv\Scripts\python.exe" -m alembic upgrade head
if errorlevel 1 (
    echo Migration failed.
    pause
    exit /b 1
)

echo Starting PROSPECT STUDIO...
".venv\Scripts\python.exe" -m app
pause

