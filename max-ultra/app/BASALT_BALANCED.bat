@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Basalt.ps1" -Action Start -Profile balanced
if errorlevel 1 echo Operation failed. See the message above.
pause
