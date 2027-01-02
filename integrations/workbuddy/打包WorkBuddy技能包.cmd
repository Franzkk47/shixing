@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if exist "..\..\.venv\Scripts\python.exe" (
    "..\..\.venv\Scripts\python.exe" -B pack_workbuddy_skill.py
) else (
    python -B pack_workbuddy_skill.py
)

echo.
pause
