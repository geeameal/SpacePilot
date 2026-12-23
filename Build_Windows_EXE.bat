@echo off
cd /d "%~dp0"
py -3 -m pip install -r requirements.txt pyinstaller==6.11.1
if errorlevel 1 goto fail
py -3 -m unittest discover -s tests -v
if errorlevel 1 goto fail
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed --name SpacePilot spacepilot.py
if errorlevel 1 goto fail
echo Built: dist\SpacePilot.exe
pause
exit /b 0
:fail
echo Build failed. Review the errors above.
pause
exit /b 1
