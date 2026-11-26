@echo off
title Push Project AutoGrade to GitHub
cd /d "%~dp0"
echo ========================================================
echo        Project AutoGrade - Push to GitHub
echo ========================================================
echo Target: https://github.com/sandeephugar564/autograde
echo.

set "PATH=%~dp0mingit\cmd;%~dp0mingit\mingw64\bin;%PATH%"

echo Checking Git status...
git status -s
echo.
echo Committing any recent changes...
git add .
git commit -m "AutoGrade working prototype with AI grading, OCR, and sample data" 2>nul
echo.
echo Pushing to GitHub (main branch)...
echo.
git push -u origin main

if %ERRORLEVEL% EQU 0 (
    echo.
    echo ========================================================
    echo [SUCCESS] Your repository was successfully pushed to:
    echo https://github.com/sandeephugar564/autograde
    echo ========================================================
) else (
    echo.
    echo ========================================================
    echo Notice: If you were prompted for credentials:
    echo 1. You can sign in with your GitHub account in the browser.
    echo 2. OR use a GitHub Personal Access Token (PAT):
    echo    - Username: sandeephugar564
    echo    - Password: [Your GitHub Personal Access Token]
    echo ========================================================
)
echo.
pause
