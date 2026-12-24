@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0app\EngineLab.ps1"
if errorlevel 1 echo Native lab failed. Read docs\ENGINE_LAB.md and reports\engine_lab.
pause
