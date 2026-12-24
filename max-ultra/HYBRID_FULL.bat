@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0app\InstallTask.ps1" -Action TuneHybridFull
if errorlevel 1 pause
