@echo off
title WALCOM — Voice PC Assistant
cd /d "%~dp0"
".venv\Scripts\python.exe" main.py
if errorlevel 1 (
    echo.
    echo WALCOM exited with an error. See above or %%APPDATA%%\WALCOM\walcom.log.
    pause
)
