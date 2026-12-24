# Reuse installed Edge, no Electron or new browser dependency. Fall back to the default browser.
function Open-MaxWorkspace {
    param([string]$Url='http://127.0.0.1:8090/')
    if($Url -ne 'http://127.0.0.1:8090/'){throw 'Only the local workspace URL is allowed'}
    $edge = @()
    if(${env:ProgramFiles(x86)}){$edge+=Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'}
    if($env:ProgramFiles){$edge+=Join-Path $env:ProgramFiles 'Microsoft\Edge\Application\msedge.exe'}
    $profile=Join-Path $HomeRoot 'data\browser-profile'
    foreach($exe in $edge){if(Test-Path -LiteralPath $exe){try{Start-Process -FilePath $exe -ArgumentList ('--app={0} --user-data-dir="{1}" --no-first-run' -f $Url,$profile);return}catch{}}}
    Start-Process $Url
}
