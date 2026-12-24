$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Layout.ps1')
Initialize-MaxLayout
try {
    $py=Get-MaxPython
    if(-not $py){
        . (Join-Path $AppRoot 'Bootstrap.ps1')
        Assert-MaxPlatform
        $operation=Enter-MaxOperation
        try {
            $py=Get-MaxPython
            if(-not $py){$py=Ensure-MaxPythonVenv (Join-Path $RuntimeRoot 'max-python')}
        } finally {$operation.Dispose()}
    }
    & $py (Join-Path $HomeRoot 'engine_lab\native_lab.py')
    exit $LASTEXITCODE
} catch {Write-Host "ERROR: $_" -ForegroundColor Red;exit 1}
