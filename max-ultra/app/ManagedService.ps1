# Dot-source after Layout.ps1. The supervisor owns only the two children it starts.
function Start-MaxManagedPair([string]$Python,[string]$Engine,[string[]]$EngineCommand,[string]$EngineCwd,[string[]]$GatewayCommand,$RuntimeIdentity=$null) {
    $id=[Guid]::NewGuid().ToString('N')
    $spec=Join-Path $ConfigRoot ('launch-'+$id+'.json')
    $descriptor=@{id=$id;engine=$Engine;engine_command=@($EngineCommand);engine_cwd=$EngineCwd;gateway_command=@($GatewayCommand);gateway_cwd=$AppRoot;backend_port=8080;gateway_port=8090}
    if($null -ne $RuntimeIdentity){$descriptor.runtime_identity=$RuntimeIdentity}
    Write-MaxJson $spec $descriptor
    $manager=Join-Path $AppRoot 'service_manager.py'
    $logdir=Join-Path $LogsRoot $id
    $argsLine='"{0}" run --spec "{1}"' -f $manager,$spec
    $proc=Start-Process -FilePath $Python -ArgumentList $argsLine -WorkingDirectory $AppRoot -WindowStyle Hidden -PassThru
    for($i=0;$i -lt 100;$i++){
        $status=Get-MaxJson (Join-Path $logdir 'status.json')
        if($status -and $status.state -in @('failed','stopped')){throw "Server start failed: $($status.error). Logs: $logdir"}
        if($proc.HasExited){throw "Server supervisor exited (code $($proc.ExitCode)). Logs: $logdir"}
        if($status -and $status.state -in @('loading','ready','degraded')){
            # The gateway may need a little more time to bind; confirm its unique run ID.
            try{
                $health=Invoke-RestMethod -Uri 'http://127.0.0.1:8090/health' -TimeoutSec 5 -ErrorAction Stop
                if($health.instance_id -eq $id -and $health.engine -eq $Engine){
                    Write-Host "Service launched. Logs: $logdir"
                    try { Open-MaxWorkspace } catch { Write-Warning 'Cannot open browser. Open http://127.0.0.1:8090/ manually.' }
                    return
                }
            }catch{}
        }
        Start-Sleep -Milliseconds 250
    }
    # Request a controlled shutdown; do not kill a process based on port or PID.
    if(Test-Path -LiteralPath $logdir -PathType Container){Write-MaxJson (Join-Path $logdir 'stop.json') @{id=$id}}
    throw "Gateway did not become reachable. Shutdown requested; inspect $logdir."
}
