@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0app\CacheLab.ps1"
if errorlevel 1 echo Cache Lab stopped. See docs\CACHE_LAB.md and reports.
pause
