@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Basalt.ps1" -Action StartVariant -Variant cacheoff
pause
