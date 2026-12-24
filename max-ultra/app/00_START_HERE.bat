@echo off
setlocal
cd /d "%~dp0"
:menu
cls
echo ============================================================
echo                    QWEN MAX ULTRA 5.4
echo                RTX 5060 / Blackwell Edition
echo ============================================================
echo  1  Install Basalt STQ 2.00 (experimental, 8 GB)
echo  2  Install PolyStrata Swift (original fallback)
echo  3  Start last selected engine
echo  4  Connect OpenCode + skills + MCP
echo  5  Quick comparison benchmark
echo  6  Import a selected text file to knowledge base
echo  7  Read Russian setup instructions
echo  8  Run software self-tests
echo  9  Calibrate Basalt memory (stop engines first)
echo  A  Start calibrated Basalt
echo  D  Hardware and memory diagnostics
echo  P  Multi-turn session benchmark (running MAX required)
echo  G  Calibrate for OpenCode-style multi-turn work (stop engines)
echo  B  Quality-gated streaming benchmark
echo  S  Stop managed MAX and engine
echo  0  Exit
choice /c 123456789ADPGBS0 /n /m "Select: "
if errorlevel 16 exit /b
if errorlevel 15 (powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Launch.ps1" -Action StopManaged & pause & goto menu)
if errorlevel 14 (call "%~dp015_DEEP_BENCHMARK.bat" & goto menu)
if errorlevel 13 (call "%~dp014_CALIBRATE_AGENT.bat" & goto menu)
if errorlevel 12 (call "%~dp013_SESSION_BENCHMARK.bat" & goto menu)
if errorlevel 11 (call "%~dp012_MEMORY_DOCTOR.bat" & goto menu)
if errorlevel 10 (call "%~dp011_START_CALIBRATED.bat" & goto menu)
if errorlevel 9 (call "%~dp010_CALIBRATE_MEMORY.bat" & goto menu)
if errorlevel 8 (call "%~dp009_SELFTEST.bat" & goto menu)
if errorlevel 7 (start "" "%~dp0README_RU.md" & goto menu)
if errorlevel 6 (call "%~dp008_IMPORT_KNOWLEDGE.bat" & goto menu)
if errorlevel 5 (call "%~dp007_ULTRA_BENCHMARK.bat" & goto menu)
if errorlevel 4 (call "%~dp003_CONNECT_OPENCODE.bat" & goto menu)
if errorlevel 3 (call "%~dp002_START.bat" & goto menu)
if errorlevel 2 (call "%~dp001_INSTALL_AND_START.bat" & goto menu)
if errorlevel 1 (call "%~dp005_INSTALL_BASALT.bat" & goto menu)
goto menu
