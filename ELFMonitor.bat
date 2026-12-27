@echo off
cd /d "%~dp0"
uv run elfmonitor.py
if errorlevel 1 pause
