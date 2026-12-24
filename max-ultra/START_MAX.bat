@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0app\SetupWizard.ps1"
if errorlevel 1 (echo Setup window failed. See START_RU.txt. & pause & call "%~dp0app\00_START_HERE.bat")
