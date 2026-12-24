@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Basalt.ps1" -Action Install -Quant 2.00 -Profile safe
if errorlevel 1 echo Operation failed. See the message above.
pause
