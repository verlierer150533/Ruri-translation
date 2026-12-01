@echo off
python -X utf8 "%~dp0tools\luna_profile.py" --start
if errorlevel 1 pause
