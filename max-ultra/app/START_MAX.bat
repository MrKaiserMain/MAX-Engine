@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0SetupWizard.ps1"
if errorlevel 1 (echo Setup window failed. Opening the original menu. & call "%~dp000_START_HERE.bat")
