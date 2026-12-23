@echo off
cd /d "%~dp0"
py -3 spacepilot.py
if errorlevel 1 pause
