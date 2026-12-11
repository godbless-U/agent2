@echo off
cd /d "%~dp0"
where py >nul 2>&1
if %errorlevel% equ 0 (
  py -3 -m nanoagent
) else (
  python -m nanoagent
)
if errorlevel 1 pause
