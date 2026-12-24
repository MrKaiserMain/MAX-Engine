$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Layout.ps1')
Initialize-MaxLayout
$operation=$null
try {
    $operation=Enter-MaxOperation
    $py=Get-MaxPython
    if(-not $py){
        . (Join-Path $AppRoot 'Bootstrap.ps1')
        Assert-MaxPlatform
        $py=Ensure-MaxPythonVenv (Join-Path $RuntimeRoot 'max-python')
    }
    & $py (Join-Path $HomeRoot 'engine_lab\mission_console.py')
    exit $LASTEXITCODE
} catch {Write-Host "ERROR: $_" -ForegroundColor Red;exit 1} finally {if($operation){$operation.Dispose()}}
