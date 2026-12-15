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

echo Starting the PROSPECT STUDIO public demo server (published demos only)...
echo Expose ONLY this server to the internet, never the main app.
".venv\Scripts\python.exe" -m app.public_server
pause
