@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0app\EngineeringLab.ps1"
if errorlevel 1 echo Engineering Lab stopped. See docs\ENGINEERING_6.1.md and reports.
pause
