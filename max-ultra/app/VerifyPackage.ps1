$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Layout.ps1')
$root=[IO.Path]::GetFullPath($HomeRoot).TrimEnd('\')+'\'
try {
    $manifest=Get-Content -LiteralPath (Join-Path $root 'PACKAGE_MANIFEST.json') -Raw | ConvertFrom-Json
    $bad=@();$total=0
    foreach($entry in $manifest.files.PSObject.Properties){
        $total++
        $path=[IO.Path]::GetFullPath((Join-Path $root $entry.Name))
        if(-not $path.StartsWith($root,[StringComparison]::OrdinalIgnoreCase) -or -not (Test-Path -LiteralPath $path -PathType Leaf)){$bad+=$entry.Name;continue}
        if((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry.Value){$bad+=$entry.Name}
    }
    if($total -lt 1 -or $bad.Count){Write-Host ('FAILED: '+($bad -join ', ')) -ForegroundColor Red;exit 1}
    Write-Host "PASS: $total package files match the local manifest. User data and models are not checked." -ForegroundColor Green
    Write-Host 'This detects corruption; authenticate the ZIP SHA-256 separately if needed.'
}catch{Write-Host "ERROR: $_" -ForegroundColor Red;exit 1}
