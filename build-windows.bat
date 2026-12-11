@echo off
cd /d "%~dp0"
echo This build requires Python 3.12 and preinstalled PyInstaller, psutil, pypdf.
py -3 -m unittest discover -s tests -v
if errorlevel 1 exit /b 1
py -3 -m PyInstaller --noconfirm --clean --onedir --name NanoAgentEvo --collect-all pypdf --hidden-import nanoagent.gui --hidden-import nanoagent.agent --hidden-import nanoagent.resources --hidden-import nanoagent.windows --hidden-import nanoagent.archive_extra run.py
if errorlevel 1 exit /b 1
"dist\NanoAgentEvo\NanoAgentEvo.exe" --self-test
if errorlevel 1 exit /b 1
echo Build and packaged smoke test complete. Keep entire dist\NanoAgentEvo folder.
pause
