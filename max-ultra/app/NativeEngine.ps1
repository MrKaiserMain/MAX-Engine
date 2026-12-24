# One-shot source-build launch. Stock runtime and saved selection are unchanged.
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Layout.ps1')
Initialize-MaxLayout
. (Join-Path $AppRoot 'OpenWorkspace.ps1')
. (Join-Path $AppRoot 'ManagedService.ps1')
$operation=$null
$out=$null
try {
    $operation=Enter-MaxOperation
    $repoRoot=Split-Path -Parent $HomeRoot
    if ((Split-Path -Leaf $HomeRoot) -ne 'max-ultra') { throw 'Use the max-ultra folder inside MAX-Engine.' }
    $python=Join-Path $repoRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Build MAX Engine including its Python environment first. See docs/NATIVE_ENGINE.md.' }
    $selection=Get-MaxJson (Join-Path $ConfigRoot 'basalt-selected.json')
    if (-not $selection -or $selection.quant -notin @('2.00','2.50')) { throw 'Install a Basalt STQ model first.' }
    foreach($port in @(8080,8090)) {
        $client=New-Object Net.Sockets.TcpClient
        try {
            $client.Connect('127.0.0.1',$port)
            if ($client.Connected) { throw "MAX port $port is occupied. Stop the active model first." }
        } catch [Net.Sockets.SocketException] {} finally { $client.Dispose() }
    }
    $out=Join-Path $ConfigRoot ('native-launch-'+[Guid]::NewGuid().ToString('N')+'.json')
    & $python (Join-Path $AppRoot 'native_runtime.py') --quant $selection.quant --out $out
    if ($LASTEXITCODE -ne 0) { throw 'Native candidate preflight failed. Stock settings are unchanged.' }
    $s=Get-MaxJson $out
    if (-not $s -or $s.runtime_identity.kind -ne 'local-max-engine') { throw 'Invalid native launch descriptor.' }
    Start-MaxManagedPair $s.python 'basalt' ([string[]]$s.engine_command) $s.engine_cwd ([string[]]$s.gateway_command) $s.runtime_identity
    Write-Host 'MAX Engine source build launched once. Use Stop before switching. Normal Start still uses your previous selection.'
} catch { Write-Host "ERROR: $_" -ForegroundColor Red; exit 1 }
finally { if($operation){$operation.Dispose()}; if($out -and (Test-Path -LiteralPath $out)){Remove-Item -LiteralPath $out -Force} }
