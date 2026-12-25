param([ValidateSet('InstallBasalt','InstallBase','InstallSwift','StartSelected','StartNative','Stop','InstallOpenCode','OpenCode','Connect','Diagnostics','SelfTest','Smoke','Bench','Calibrate','TuneHybrid','TuneHybridFull','StartHybrid','StartTuned','Verify','Import','Support')][string]$Action='StartSelected')
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Layout.ps1')
Initialize-MaxLayout
$lock=$null;$transcript=$false;$status=Join-Path $ConfigRoot 'task-status.json';$log=Join-Path $LogsRoot ('task-'+(Get-Date -Format 'yyyyMMdd-HHmmss')+'-'+[Guid]::NewGuid().ToString('N').Substring(0,8)+'.log');$started=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds();$exitCode=1
function Publish($state,$message){Write-MaxJson $status @{action=$Action;state=$state;message=$message;log=$log;started=$started;updated=[DateTimeOffset]::UtcNow.ToUnixTimeSeconds()}}
function Run-Script($name,[string[]]$arguments=@()){
    & powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File (Join-Path $AppRoot $name) @arguments
    if($LASTEXITCODE -ne 0){throw "$name failed (exit $LASTEXITCODE). See task and engine logs."}
}
try {
    try{$lock=[IO.File]::Open((Join-Path $ConfigRoot 'task.lock'),[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None)}catch{throw 'Another MAX task is running.'}
    Start-Transcript -Path $log -Force | Out-Null;$transcript=$true
    Publish 'running' 'Task in progress; details in the console.'
    switch($Action){
        'InstallBasalt' {Run-Script 'Basalt.ps1' @('-Action','Install','-Quant','2.00','-Profile','safe')}
        'InstallBase' {Run-Script 'Launch.ps1' @('-Action','InstallBase')}
        'InstallSwift' {Run-Script 'Launch.ps1' @('-Action','InstallSwift')}
        'StartSelected' {
            $selection=Join-Path $ConfigRoot 'engine-selected.txt'
            if(-not (Test-Path -LiteralPath $selection)){throw 'Install a model first.'}
            $engine=(Get-Content -LiteralPath $selection -Raw).Trim()
            if($engine -eq 'basalt'){Run-Script 'Basalt.ps1' @('-Action','Start')}
            elseif($engine -eq 'polystrata'){Run-Script 'Launch.ps1' @('-Action','Start')}
            else{throw 'Unknown engine selection.'}
        }
        'StartNative' {Run-Script 'NativeEngine.ps1'}
        'Stop' {Run-Script 'Launch.ps1' @('-Action','StopManaged')}
        'InstallOpenCode' {Run-Script 'Launch.ps1' @('-Action','InstallOpenCode')}
        'OpenCode' {Run-Script 'Launch.ps1' @('-Action','OpenCodeLocal')}
        'Connect' {Run-Script 'Launch.ps1' @('-Action','Connect')}
        'Diagnostics' {Run-Script 'FirstRunCheck.ps1'}
        'Support' {Run-Script 'SupportReport.ps1'}
        'SelfTest' {Run-Script 'Launch.ps1' @('-Action','SelfTest')}
        'Smoke' {Run-Script 'Launch.ps1' @('-Action','Smoke')}
        'Bench' {Run-Script 'Launch.ps1' @('-Action','DeepBench')}
        'TuneHybrid' {Run-Script 'Basalt.ps1' @('-Action','TuneHybrid')}
        'TuneHybridFull' {Run-Script 'Basalt.ps1' @('-Action','TuneHybridFull')}
        'StartHybrid' {Run-Script 'Basalt.ps1' @('-Action','StartHybrid')}
        'Calibrate' {Run-Script 'Basalt.ps1' @('-Action','Tune')}
        'StartTuned' {Run-Script 'Basalt.ps1' @('-Action','StartTuned')}
        'Verify' {Run-Script 'VerifyPackage.ps1'}
        'Import' {Run-Script 'Launch.ps1' @('-Action','ImportKnowledge')}
    }
    Publish 'completed' 'Task completed. Model readiness is checked separately.'
    Write-Host 'Task completed. See the launcher for actual model readiness.' -ForegroundColor Green;$exitCode=0
} catch {if($lock){try{Publish 'failed' $_.Exception.Message}catch{}};Write-Host "ERROR: $_" -ForegroundColor Red}
finally {if($transcript){Stop-Transcript|Out-Null};if($lock){$lock.Dispose()}}
Write-Host "Log: $log"
if($exitCode -ne 0 -or $Action -in @('Diagnostics','SelfTest','Smoke','Bench','Calibrate','TuneHybrid','TuneHybridFull','Verify','Support')){Read-Host 'Press Enter to close'|Out-Null}
exit $exitCode
