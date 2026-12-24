@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Launch.ps1" -Action ImportKnowledge
if errorlevel 1 echo Operation failed. See the message above.
pause
