@echo off
title Project AutoGrade - Local Server
cd /d "%~dp0"
echo ===================================================
echo           Project AutoGrade - Local Server
echo ===================================================
echo.
echo Starting AutoGrade application...
echo Open your web browser at: http://127.0.0.1:8000
echo.
echo (Press CTRL+C in this window anytime to stop the server)
echo ===================================================
echo.
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
pause
