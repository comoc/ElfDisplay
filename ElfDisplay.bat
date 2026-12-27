@echo off
cd /d "%~dp0"
uv run elfdisplay.py
if errorlevel 1 pause
