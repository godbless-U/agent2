@echo off
cd /d "%~dp0"
echo This command downloads optional packages from PyPI. Only run when connected and authorized.
choice /M "Continue"
if errorlevel 2 exit /b 0
py -3 -m pip install -r requirements-optional.txt
pause
