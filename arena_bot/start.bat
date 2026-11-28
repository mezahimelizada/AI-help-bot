@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo ERROR: Python virtual environment was not found.
    echo Create it with: python -m venv .venv
    echo Then install packages with: .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)

if not exist ".env" (
    echo ERROR: .env file was not found.
    echo Copy .env.example to .env and add your Telegram and Gemini API keys.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" main.py
if errorlevel 1 (
    echo.
    echo The bot stopped with an error. Check the message above.
    pause
)

endlocal
