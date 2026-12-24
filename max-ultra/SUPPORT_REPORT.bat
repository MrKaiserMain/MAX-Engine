@echo off
cd /d "%~dp0app"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0app\SupportReport.ps1"
pause
