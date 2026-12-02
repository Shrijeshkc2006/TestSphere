
@echo off
title TestSphere Launcher

echo.
echo =====================================
echo       TESTSPHERE - STARTING
echo =====================================
echo.

set "ROOT=%~dp0"

if not exist "%ROOT%backend\venv\Scripts\activate.bat" (
    echo ERROR: Backend virtual environment not found!
    pause
    exit /b 1
)

if not exist "%ROOT%frontend\package.json" (
    echo ERROR: Frontend folder not found!
    pause
    exit /b 1
)

echo Starting Backend...
start "TestSphere Backend" cmd /k "cd /d ""%ROOT%backend"" && call venv\Scripts\activate.bat && python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"

echo Starting Frontend...
start "TestSphere Frontend" cmd /k "cd /d ""%ROOT%frontend"" && npm run dev"

echo.
echo Both startup commands have been launched!
echo.
echo Backend: http://127.0.0.1:8000
echo API Docs: http://127.0.0.1:8000/api/docs
echo Frontend: Check the frontend terminal for its URL.
echo.
pause
